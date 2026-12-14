"""处理 QQ 图片任务，发送摆放结果和任务事件。

< Last Update @ 2026-12-02 13:16:00 >

CHANGELOG
    - 2026-12-02 将棋盘、耗时和未装入装备合成为 QQ 回图。
    - 2026-12-01 持久化短队列，将快速优化进度推到页面并回传同一张 PNG。
"""

import asyncio
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import logging
import re
import sqlite3
import time

from component.board_recognition.awakening_notice import blocked_message

from .render import render_reply


log = logging.getLogger("qqbot")
EVENTS = {"C2C_MESSAGE_CREATE": "users", "GROUP_AT_MESSAGE_CREATE": "groups"}
COMMANDS = {
    "/ae": {"allow_expansion": True}, "/noae": {"allow_expansion": False},
    "/br": {"best_resonance": True}, "/nobr": {"best_resonance": False},
    "/config": {},
}
CAPACITY = 4
TTL = 180
HISTORY = 7 * 24 * 60 * 60


class Jobs:
    def __init__(self, data_dir, api, processor, emit=None):
        self.db = sqlite3.connect(data_dir / "web-jobs.sqlite3")
        self.db.row_factory = sqlite3.Row
        with self.db:
            self.db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, scope TEXT, target TEXT, msg_id TEXT, sequence INTEGER,
                url TEXT, created REAL, status TEXT
            )""")
            columns = {row["name"] for row in self.db.execute("PRAGMA table_info(jobs)")}
            if "options" not in columns:
                self.db.execute("ALTER TABLE jobs ADD COLUMN options TEXT NOT NULL DEFAULT '{}'")
            self.db.execute("""CREATE TABLE IF NOT EXISTS preferences (
                scope TEXT, target TEXT, sender TEXT, options TEXT NOT NULL,
                PRIMARY KEY (scope, target, sender)
            )""")
            self.db.execute("UPDATE jobs SET status='pending' WHERE status='running'")
            self.db.execute("UPDATE jobs SET status='delivery_unknown' WHERE status='sending'")
            self.prune(time.time())
        self.api = api
        self.processor = processor
        self.emit = emit
        self.ready = asyncio.Event()
        self.commands_ready = asyncio.Event()

    def close(self):
        self.db.close()

    def prune(self, now):
        self.db.execute("UPDATE jobs SET status='expired', url='' WHERE status='pending' AND created<=?", (now - TTL,))
        self.db.execute("UPDATE jobs SET url='' WHERE status='delivery_unknown' AND url<>''")
        self.db.execute("DELETE FROM jobs WHERE created<? AND status NOT IN ('running','sending')", (now - HISTORY,))

    def enqueue(self, event):
        """配置和任务快照在同一事务中保存，重放消息不会覆盖后续设置。"""
        scope = EVENTS.get(event.get("t"))
        data = event.get("d") or {}
        author = data.get("author") or {}
        sender = author.get("user_openid") or author.get("member_openid") or author.get("id")
        target = data.get("group_openid") if scope == "groups" else sender
        msg_id = data.get("id")
        if not scope or author.get("bot") or not isinstance(target, str) or not target or not isinstance(msg_id, str) or not msg_id:
            return 0
        now = time.time()
        created = now
        if timestamp := data.get("timestamp"):
            try:
                parsed = datetime.fromisoformat(timestamp)
                created = (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).timestamp()
            except (TypeError, ValueError, OverflowError):
                return 0
        if not now - TTL < created <= now + 60:
            return 0
        command = re.sub(r"^<@!?[^>]+>\s*", "", str(data.get("content") or "").strip()).lower()
        changes = COMMANDS.get(command) if isinstance(sender, str) and sender else None
        identity = (scope, target, sender)
        accepted = 0
        with self.db:
            self.prune(now)
            saved = self.db.execute("SELECT options FROM preferences WHERE scope=? AND target=? AND sender=?",
                                    identity).fetchone()
            options = json.loads(saved["options"]) if saved else {}
            if changes is not None:
                options.update(changes)
            snapshot = json.dumps(options)
            count = self.db.execute(
                "SELECT COUNT(*) FROM jobs WHERE status IN ('pending','running','sending') AND sequence>0"
            ).fetchone()[0]
            # 序号 0 在队列中表示指令。带图指令用图片回复，避免占用同一条消息的回复序号。
            images = [(index, item["url"]) for index, item in enumerate(data.get("attachments") or [], 1)
                      if isinstance(item.get("url"), str) and item["url"]
                      and str(item.get("content_type", "")).startswith("image/")]
            command_only = changes is not None and not images
            job_options = json.dumps({**options, "command": command}) if command_only else snapshot
            tasks = [(0, "")] if command_only else images
            for sequence, url in tasks:
                key = hashlib.sha256(json.dumps([scope, target, msg_id, sequence]).encode()).hexdigest()[:32]
                status = "pending" if not sequence or count < CAPACITY else "busy"
                inserted = self.db.execute("""INSERT OR IGNORE INTO jobs
                    (id, scope, target, msg_id, sequence, url, created, status, options)
                    VALUES (?,?,?,?,?,?,?,?,?)""", (key, scope, target, msg_id, sequence,
                    url if status == "pending" else "", created, status, job_options)).rowcount
                if inserted and status == "pending":
                    accepted += 1
                    count += 1
                elif inserted:
                    log.info("QQ 图片队列已满，略过附件 %s", key[:8])
            if accepted and changes:
                self.db.execute("INSERT OR REPLACE INTO preferences VALUES (?,?,?,?)", (*identity, snapshot))
        if accepted:
            ready = self.commands_ready if command_only else self.ready
            ready.set()
        return accepted

    def mark(self, key, status):
        with self.db:
            self.db.execute("""UPDATE jobs SET status=?, url=CASE WHEN ?='running' THEN url ELSE '' END
                               WHERE id=?""", (status, status, key))

    def publish(self, name, **fields):
        if self.emit is not None:
            self.emit(name, **fields)

    async def process(self, row):
        """识别附件、发送结果，有订阅时同步计算进度。"""
        key = row["id"]
        self.mark(key, "running")
        options = json.loads(row["options"])
        if row["sequence"] == 0:
            if options.get("command") == "/ae":
                self.mark(key, "done")
                return
            expansion = "允许扩格" if options.get("allow_expansion") else "不允许扩格"
            mode = "最优共鸣（优先满格）" if options.get("best_resonance") else "快速模式"
            message = f"有锁格时快速装入，{expansion}。\n无锁格时使用{mode}。"
            if options.get("command") == "/config":
                message += "\n\n/ae 允许扩格 · /noae 禁止扩格\n/br 最优共鸣 · /nobr 快速模式"
            await self.deliver(row, None, message)
            return
        stage = "download"
        board = None
        notice_error = None
        scan_error = None
        try:
            content = await asyncio.wait_for(self.api.download(row["url"]), 25)
            if content.startswith(b"\x89PNG\r\n\x1a\n"):
                mime = "image/png"
            elif content.startswith(b"\xff\xd8\xff"):
                mime = "image/jpeg"
            else:
                raise ValueError("不支持的图片格式")
            self.publish("begin", job_id=key, content=content, mime=mime, options=options)
            stage = "scan"
            analysis, issue = await asyncio.to_thread(self.processor.analyze, content)
            self.publish("recognized", job_id=key, content=content, analysis=analysis, issue=issue)
            scan_error = issue[0]
            if scan_error:
                notice_error = blocked_message(analysis.document["board"].get("awakening_notice"))
                raise ValueError("截图识别需复核")
            scan_seconds = time.perf_counter() - analysis.started
            stage = "solve"
            self.publish("update", job_id=key, phase="optimizing")
            started = time.perf_counter()

            def update(result, png):
                self.publish("layout", job_id=key, result=result, png=png, final=False)

            result, board = await asyncio.to_thread(self.processor.solve, content, analysis, **options,
                                                    on_progress=update if self.emit is not None else None)
            solve_seconds = time.perf_counter() - started
            self.publish("layout", job_id=key, result=result, png=board, final=True)
        except Exception as error:
            log.warning("QQ 任务 %s 在 %s 阶段失败（%s）", key[:8], stage, type(error).__name__)
            message = {
                "download": "无法读取 QQ 截图，请重新发送 JPEG 或 PNG 原图。",
                "scan": "截图识别未通过，请发送完整的背包截图。",
                "solve": "生成优化结果失败，请稍后重试。",
            }[stage]
            if notice_error:
                message = f"非法截图。{notice_error}"
            elif scan_error:
                message = scan_error
            if stage == "download":
                self.publish("download_failed", job_id=key, message=message)
            else:
                self.publish("update", job_id=key, phase="failed", error=message, progress=None, delivery="sending")
        else:
            try:
                board = await asyncio.to_thread(render_reply, board, content, analysis.document, result, scan_seconds, solve_seconds)
                message = None
            except Exception as error:
                log.warning("QQ 任务 %s 生成回图失败（%s）", key[:8], type(error).__name__)
                board = None
                message = "摆放已完成，但无法生成回图，请稍后重试。"
        await self.deliver(row, board, message)

    async def deliver(self, row, board, message):
        """在发消息前记录发送边界，重启后跳过可能已发出的回复。"""
        key = row["id"]
        scope, target, msg_id, sequence = (row[field] for field in ("scope", "target", "msg_id", "sequence"))
        if time.time() - row["created"] >= TTL:
            self.mark(key, "expired")
            self.publish("update", job_id=key, delivery="expired")
            return
        try:
            file_info = await asyncio.wait_for(self.api.upload(scope, target, board), 45) if board else None
            if time.time() - row["created"] >= TTL:
                self.mark(key, "expired")
                self.publish("update", job_id=key, delivery="expired")
                return
            self.mark(key, "sending")
            await asyncio.wait_for(self.api.reply(scope, target, msg_id, sequence=sequence or 1,
                                                  file_info=file_info, text=message), 15)
        except Exception as error:
            self.mark(key, "delivery_failed")
            self.publish("update", job_id=key, delivery="failed")
            log.warning("QQ 任务 %s 回信失败（%s）", key[:8], type(error).__name__)
        else:
            self.mark(key, "done")
            self.publish("update", job_id=key, delivery="sent" if board else "text_sent")

    async def run(self):
        """分别串行处理指令和图片，避免最优搜索阻塞配置回复。"""
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.consume(self.ready, commands=False))
            tasks.create_task(self.consume(self.commands_ready, commands=True))

    async def consume(self, ready, *, commands):
        while True:
            with self.db, closing(self.db.execute(
                "SELECT * FROM jobs WHERE status='pending' AND (sequence=0)=? ORDER BY rowid LIMIT 1",
                (commands,)
            )) as cursor:
                row = cursor.fetchone()
            if row is not None:
                if time.time() - row["created"] >= TTL:
                    self.mark(row["id"], "expired")
                    continue
                await self.process(row)
                continue
            ready.clear()
            await ready.wait()
