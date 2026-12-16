"""验证 QQ 队列的会话归属、去重和发送边界。

< Last Update @ 2026-12-11 22:39:12 >

CHANGELOG
    - 2026-12-11 回归 QQ 识别失败时的格坐标回复。
    - 2026-12-02 从 Web 子包导入 QQ 任务和状态。
    - 2026-12-01 覆盖多图消息、重启恢复和回传 Web PNG。
"""

from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace
import asyncio
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

from PIL import Image

from app.qqbot.jobs import CAPACITY, Jobs
from app.qqbot.render import render_reply
from app.qqbot.service import try_lock_bot
from component.optimizer.rendering import chinese_font


def png(size, color):
    output = BytesIO()
    Image.new("RGB", size, color).save(output, "PNG")
    return output.getvalue()


ORIGINAL = png((40, 40), (250, 20, 10))
LAYOUT = png((25, 20), (10, 60, 110))


class BotLockTest(unittest.TestCase):
    def test_other_process_can_take_over_only_after_close(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bot.lock"
            command = [sys.executable, "-c",
                       "import sys; from app.qqbot.service import try_lock_bot; "
                       "print(try_lock_bot(open(sys.argv[1], 'a+b')))", str(path)]
            with path.open("a+b") as owner:
                self.assertTrue(try_lock_bot(owner))
                self.assertEqual(subprocess.check_output(command, timeout=10).strip(), b"False")
            self.assertEqual(subprocess.check_output(command, timeout=10).strip(), b"True")


def message(msg_id, *, group=False, count=1):
    return {
        "t": "GROUP_AT_MESSAGE_CREATE" if group else "C2C_MESSAGE_CREATE",
        "d": {"id": msg_id, "author": {"user_openid": "user"}, "group_openid": "group",
              "attachments": [{"content_type": "image/jpeg", "url": f"image/{index}"}
                              for index in range(count)]},
    }


class API:
    def __init__(self):
        self.uploads = []
        self.replies = []

    async def download(self, url):
        return ORIGINAL

    async def upload(self, scope, target, png):
        self.uploads.append((scope, target, png))
        return "file-info"

    async def reply(self, scope, target, msg_id, **payload):
        self.replies.append((scope, target, msg_id, payload))


class Processor:
    def __init__(self):
        self.original = None
        self.solves = 0

    def analyze(self, content):
        self.original = content
        item = {"instance_id": "O1", "bounds": [2, 3, 30, 33], "cells": [[1, 1]],
                "cell_geometry": [{"bounds": [2, 3, 30, 33]}], "metadata": {"name": "测试装备"},
                "equipment_id": 10, "resonance": {"catalog": 7}}
        document = {"inside": {"equipment": []}, "outside": {"equipment": [item]}, "board": {}}
        return SimpleNamespace(document=document, started=perf_counter()), (None, [])

    def solve(self, content, analysis, *, on_progress):
        assert content == self.original
        self.solves += 1
        if on_progress:
            on_progress({"revision": 1}, LAYOUT)
        result = {"mode": "quick", "objective": "resonance", "before": {"scores": {"resonance": 10}},
                  "after": {"scores": {"resonance": 12}, "unplaced": [{"instance_id": "O1"}],
                            "equipment_count": 1, "occupied_cells": 1}, "board": {"available_cells": 1}}
        return result, LAYOUT


class Events(list):
    def publish(self, event, **fields):
        self.append((event, fields))


class QQJobsTest(unittest.IsolatedAsyncioTestCase):
    async def test_commands_survive_restart_and_are_scoped_to_sender(self):
        def command(key, text, sender="user"):
            event = message(key, group=True, count=0)
            event["d"].update(content=text, author={"member_openid": sender})
            return event

        with TemporaryDirectory() as directory:
            api = API()
            with closing(Jobs(Path(directory), api, Processor())) as jobs:
                jobs.enqueue(command("expand", " <@!123> /ae "))
                jobs.enqueue(command("deep", "/br"))
            with closing(Jobs(Path(directory), api, Processor())) as jobs:
                jobs.enqueue(command("query", "/config"))
                jobs.enqueue(command("other", "/config", "another"))
                jobs.enqueue(message("image", group=True))
                jobs.enqueue(command("disable", "/noae"))
                jobs.enqueue(command("quick", "/nobr"))
                self.assertEqual(jobs.enqueue(command("expand", "/ae")), 0)
                jobs.enqueue(command("last", "/config"))
                for row in jobs.db.execute("SELECT * FROM jobs WHERE sequence=0 ORDER BY rowid").fetchall():
                    await jobs.process(row)
                replies = {key: payload["text"] for _, _, key, payload in api.replies}
                self.assertIn("快速装入，允许扩格", replies["query"])
                self.assertIn("最优共鸣", replies["query"])
                self.assertIn("不允许扩格", replies["other"])
                self.assertIn("无锁格时使用快速模式", replies["other"])
                self.assertEqual(replies["last"], replies["other"])
                self.assertNotIn("expand", replies)
                for cmd in ("/ae", "/noae", "/br", "/nobr"):
                    self.assertIn(cmd, replies["query"])
                    self.assertIn(cmd, replies["other"])
                self.assertEqual(len(api.replies), 6)
                row = jobs.db.execute("SELECT * FROM jobs WHERE msg_id='image'").fetchone()
                self.assertEqual(json.loads(row["options"]), {"allow_expansion": True, "best_resonance": True})

    async def test_command_reply_during_image_processing(self):
        with TemporaryDirectory() as directory:
            api = API()
            downloading = asyncio.Event()

            async def wait_for_download(url):
                downloading.set()
                await asyncio.Event().wait()

            api.download = wait_for_download
            with closing(Jobs(Path(directory), api, Processor())) as jobs:
                jobs.enqueue(message("photo"))
                runner = asyncio.create_task(jobs.run())
                try:
                    await asyncio.wait_for(downloading.wait(), 2)
                    event = message("switch", count=0)
                    event["d"]["content"] = "/config"
                    jobs.enqueue(event)
                    async with asyncio.timeout(2):
                        while not api.replies:
                            await asyncio.sleep(.01)
                    self.assertEqual(api.replies[0][:3], ("users", "user", "switch"))
                    self.assertEqual(api.replies[0][3]["sequence"], 1)
                finally:
                    runner.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await runner

    def test_ae_with_image_keeps_image_job_and_only_solver_options(self):
        with TemporaryDirectory() as directory, closing(Jobs(Path(directory), API(), Processor())) as jobs:
            event = message("expand-photo")
            event["d"]["content"] = "/ae"
            self.assertEqual(jobs.enqueue(event), 1)
            row, = jobs.db.execute("SELECT * FROM jobs").fetchall()
            self.assertEqual(row["sequence"], 1)
            self.assertEqual(json.loads(row["options"]), {"allow_expansion": True})

    def test_gold_markers_only_on_expanded_cells(self):
        color = (10, 60, 110)
        board = png((202, 100), color)
        document = {"inside": {"equipment": []}, "outside": {"equipment": []},
                    "board": {"board": {"bounds": [80, 300, 282, 400]}, "cells": [
                        {"row": 1, "col": 1, "bounds": [80, 300, 180, 400]},
                        {"row": 1, "col": 2, "bounds": [182, 300, 282, 400]}]}}
        result = {"mode": "pack", "objective": "resonance", "board": {"available_cells": 2},
                  "before": {"scores": {"resonance": 0}},
                  "after": {"scores": {"resonance": 2}, "equipment_count": 1, "occupied_cells": 2,
                            "unplaced": [], "expanded_cells": [[1, 2]]}}
        for font in (chinese_font(), None):
            with self.subTest(font=font), patch("app.qqbot.render.chinese_font", return_value=font):
                data = render_reply(board, ORIGINAL, document, result, 1, 2)
                with Image.open(BytesIO(data)) as image:
                    left = (image.width - 202) // 2
                    self.assertEqual(image.getpixel((left + 1, 212)), color)
                    self.assertEqual(image.getpixel((left + 103, 212)), (255, 210, 104))
                    self.assertEqual(image.getpixel((left + 152, 212)), color)

    def test_solver_preferences(self):
        from app.qqbot.processor import Processor as Solver
        solver = Solver(None, {}, None)
        analysis = SimpleNamespace(document={})
        with patch("app.qqbot.processor.BoardPreview"), patch("app.qqbot.processor.optimize") as optimize, \
                patch("app.qqbot.processor.board_cell_states") as states:
            for locked, expand, best, expected in [
                (2, True, True, "pack"), (2, False, False, "pack"),
                (0, True, True, "deep"), (0, True, False, "quick"),
            ]:
                states.return_value = dict.fromkeys(range(locked), "unavailable")
                solver.solve(b"", analysis, allow_expansion=expand, best_resonance=best)
                call = optimize.call_args
                self.assertEqual(call.args[2:5], (expected, "resonance", 60 if expected == "deep" else 10))
                self.assertEqual(call.kwargs["expansion_budget"], locked if expand else 0)
                self.assertEqual(call.kwargs["fill_first"], expected == "deep")

    async def test_private_and_group_reply_wraps_board_with_summary_and_omitted_art(self):
        with TemporaryDirectory() as directory:
            api, processor, events = API(), Processor(), Events()
            with closing(Jobs(Path(directory), api, processor, events.publish)) as jobs:
                self.assertEqual(jobs.enqueue(message("private")), 1)
                self.assertEqual(jobs.enqueue(message("group", group=True, count=2)), 2)
                self.assertEqual(jobs.enqueue(message("group", group=True, count=2)), 0)
                rows = jobs.db.execute("SELECT * FROM jobs ORDER BY rowid").fetchall()
                for row in rows:
                    await jobs.process(row)
                    self.assertIn(("begin", {"job_id": row["id"], "content": ORIGINAL, "mime": "image/png", "options": {}}), events)
                    self.assertEqual(events[-2][0], "layout")
                    self.assertEqual(events[-2][1]["png"], LAYOUT)
                    self.assertTrue(events[-2][1]["final"])
                    self.assertEqual(events[-1][1]["delivery"], "sent")
                self.assertEqual(processor.original, ORIGINAL)
                self.assertEqual(processor.solves, len(rows))
                self.assertEqual([upload[:2] for upload in api.uploads],
                                 [("users", "user"), ("groups", "group"), ("groups", "group")])
                for _, _, png_data in api.uploads:
                    with Image.open(BytesIO(png_data)) as reply, Image.open(BytesIO(LAYOUT)) as board:
                        self.assertGreater(reply.height, board.height)
                        left = (reply.width - board.width) // 2
                        self.assertEqual(reply.crop((left, 162, left + board.width, 162 + board.height)).tobytes(),
                                         board.tobytes())
                        self.assertEqual(reply.getpixel((55, 270)), (250, 20, 10))
                self.assertEqual(
                    [(*reply[:3], reply[3]["sequence"], reply[3]["file_info"]) for reply in api.replies],
                    [("users", "user", "private", 1, "file-info"),
                     ("groups", "group", "group", 1, "file-info"),
                     ("groups", "group", "group", 2, "file-info")],
                )

    async def test_capacity_and_recovery_across_restart(self):
        with TemporaryDirectory() as directory:
            api, processor, events = API(), Processor(), Events()
            with closing(Jobs(Path(directory), api, processor, events.publish)) as jobs:
                self.assertEqual(jobs.enqueue(message("multi", count=CAPACITY + 1)), CAPACITY)
                self.assertEqual(jobs.enqueue(message("multi", count=CAPACITY + 1)), 0)
                first, second, *_ = jobs.db.execute("SELECT id FROM jobs ORDER BY rowid").fetchall()
                jobs.mark(first["id"], "running")
                jobs.mark(second["id"], "sending")
            with closing(Jobs(Path(directory), api, processor, events.publish)) as jobs:
                rows = jobs.db.execute("SELECT status, url FROM jobs ORDER BY rowid").fetchall()
                self.assertEqual(tuple(rows[0]), ("pending", "image/0"))
                self.assertEqual(tuple(rows[1]), ("delivery_unknown", ""))
                self.assertEqual(tuple(rows[-1]), ("busy", ""))
                self.assertEqual(jobs.enqueue(message("multi", count=CAPACITY + 1)), 0)

    async def test_awakening_notice_replies_with_text_and_skips_optimization(self):
        """遮挡非法截图只回传状态和行列提示。

        < Last Update @ 2026-12-03 14:09:00 >

        CHANGELOG
            - 2026-12-03 让 QQ 说明可觉醒提示的真实中止原因。
        """
        class BlockedProcessor(Processor):
            def analyze(self, content):
                analysis, _ = super().analyze(content)
                analysis.document["board"]["awakening_notice"] = {"blocked_cells": [[5, 7]]}
                return analysis, ("截图被遮挡", [])

        with TemporaryDirectory() as directory:
            api, processor, events = API(), BlockedProcessor(), Events()
            with closing(Jobs(Path(directory), api, processor, events.publish)) as jobs:
                jobs.enqueue(message("awakening", group=True))
                await jobs.process(jobs.db.execute("SELECT * FROM jobs").fetchone())
                self.assertEqual(events[-2][1]["phase"], "failed")
                self.assertEqual(events[-1][1]["delivery"], "text_sent")
                self.assertEqual(processor.solves, 0)
                self.assertFalse(api.uploads)
                reply = api.replies[0][3]
                self.assertIsNone(reply["file_info"])
                self.assertIn("非法截图", reply["text"])
                self.assertIn("可觉醒", reply["text"])
                self.assertIn("第 5 行第 7 列", reply["text"])

    async def test_recognition_failure_replies_with_review_location(self):
        """盘内覆盖失败时 QQ 转发识别摘要中的定位。

        < Last Update @ 2026-12-11 22:39:12 >

        CHANGELOG
            - 2026-12-11 核对文本回复与停止求解。
        """
        reason = "识别待复核。请检查第 1 行第 5 列。"

        class ReviewProcessor(Processor):
            def analyze(self, content):
                analysis, _ = super().analyze(content)
                return analysis, (reason, [])

        with TemporaryDirectory() as directory:
            api, processor, events = API(), ReviewProcessor(), Events()
            with closing(Jobs(Path(directory), api, processor, events.publish)) as jobs:
                jobs.enqueue(message("review", group=True))
                await jobs.process(jobs.db.execute("SELECT * FROM jobs").fetchone())
                self.assertEqual(api.replies[0][3]["text"], reason)
                self.assertEqual(processor.solves, 0)
                self.assertFalse(api.uploads)

    async def test_download_failure_publishes_and_replies_without_an_image(self):
        class InvalidImageAPI(API):
            async def download(self, url):
                return b"invalid source"

        with TemporaryDirectory() as directory:
            api, processor, events = InvalidImageAPI(), Processor(), Events()
            with closing(Jobs(Path(directory), api, processor, events.publish)) as jobs:
                jobs.enqueue(message("bad"))
                row = jobs.db.execute("SELECT * FROM jobs").fetchone()
                await jobs.process(row)
                self.assertEqual(events[-2][0], "download_failed")
                self.assertEqual(events[-1][1]["delivery"], "text_sent")
                self.assertNotIn("image_url", events[-2][1])
                self.assertIsNotNone(api.replies[0][3]["text"])
                self.assertEqual(api.uploads, [])
