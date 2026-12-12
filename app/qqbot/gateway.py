"""连接 QQ 官方网关，维持心跳并恢复连接。

< Last Update @ 2026-12-01 >

CHANGELOG
    - 2026-12-01 将旧版网关接到 Web 的截图队列。
"""

import asyncio
import json
import logging
import random
from urllib.parse import urlsplit

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from .api import APIError


log = logging.getLogger("qqbot")


class Gateway:
    def __init__(self, api, enqueue, on_status):
        self.api = api
        self.enqueue = enqueue
        self.on_status = on_status
        self.seq = None
        self.session_id = None
        self.ack = True
        self.online = False

    async def heartbeat(self, ws, interval):
        while True:
            await asyncio.sleep(interval)
            if not self.ack:
                await ws.close(code=1000)
                return
            self.ack = False
            await ws.send(json.dumps({"op": 1, "d": self.seq}))

    async def connection(self):
        """连接或恢复会话，收到消息后直接放入队列。"""
        gateway = await self.api.call("GET", "/gateway/bot")
        url = gateway["url"]
        parts = urlsplit(url)
        host = parts.hostname
        if parts.scheme != "wss" or not host or not (host == "qq.com" or host.endswith(".qq.com")):
            raise ValueError("QQ 网关地址无效")
        token = "QQBot " + await self.api.token()
        async with connect(url, open_timeout=20, close_timeout=3, ping_interval=None,
                           max_size=2 * 1024 * 1024, proxy=None) as ws:
            hello = json.loads(await asyncio.wait_for(ws.recv(), 20))
            if hello.get("op") != 10:
                raise ValueError("QQ 网关 Hello 无效")
            interval = float(hello["d"]["heartbeat_interval"]) / 1000
            if not 1 <= interval <= 300:
                raise ValueError("QQ 心跳间隔无效")
            if self.session_id:
                identify = {"op": 6, "d": {"token": token, "session_id": self.session_id, "seq": self.seq}}
            else:
                identify = {"op": 2, "d": {"token": token, "intents": 1 << 25, "shard": [0, 1], "properties": {}}}
            await ws.send(json.dumps(identify))
            self.ack = True
            heartbeat = asyncio.create_task(self.heartbeat(ws, interval))
            try:
                while True:
                    message = json.loads(await asyncio.wait_for(ws.recv(), interval * 2 + 10))
                    if message.get("s") is not None:
                        self.seq = message["s"]
                    op = message.get("op")
                    if op == 11:
                        self.ack = True
                    elif op == 1:
                        await ws.send(json.dumps({"op": 1, "d": self.seq}))
                    elif op == 7:
                        return
                    elif op == 9:
                        self.session_id = self.seq = None
                        raise ValueError("QQ 网关拒绝会话")
                    elif op == 0:
                        event = message.get("t")
                        if event in ("READY", "RESUMED"):
                            if event == "READY":
                                self.session_id = message["d"]["session_id"]
                            self.online = True
                            self.on_status("online")
                            log.info("QQ Bot 已上线")
                        else:
                            self.enqueue(message)
            finally:
                heartbeat.cancel()
                await asyncio.gather(heartbeat, return_exceptions=True)

    async def run(self):
        """连接失败时退避重试，Web 继续独立运行。"""
        backoff = 2
        while True:
            self.online = False
            self.on_status("connecting")
            try:
                await self.connection()
            except Exception as error:
                if isinstance(error, ConnectionClosed):
                    code = error.rcvd.code if error.rcvd else None
                    reason = f"WebSocket close {code}"
                    if code in (4004, 4007, 4009):
                        self.session_id = self.seq = None
                else:
                    reason = str(error) if isinstance(error, APIError) else type(error).__name__
                log.warning("QQ Bot 连接失败（%s），将重试", reason)
            if self.online:
                backoff = 2
            self.on_status("disconnected")
            await asyncio.sleep(backoff + random.random())
            backoff = min(60, backoff * 2)
