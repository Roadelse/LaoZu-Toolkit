"""运行 QQ 网关与任务队列，支持独立运行或嵌入工作台。

< Last Update @ 2026-12-01 >

CHANGELOG
    - 2026-12-01 网关共用 Web 生命周期，并避免旧版重复登录。
"""

import asyncio
from contextlib import closing
import errno
import logging
import os
from threading import Event, Thread

from .api import QQAPI
from .gateway import Gateway
from .jobs import Jobs


log = logging.getLogger("qqbot")


def try_lock_bot(file):
    """对已打开的锁文件非阻塞抢锁，关闭文件时释放。"""
    if os.name == "nt":
        import msvcrt
        file.seek(0)
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            if error.errno != errno.EACCES:
                raise
            return False
    else:
        import fcntl
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
    return True


class Service:
    def __init__(self, config, processor, emit=None):
        self.config = config
        self.processor = processor
        self.emit = emit
        self.stop = Event()
        self.loop = None
        self.task = None
        self.thread = Thread(target=self.run, name="qq-bot", daemon=True)

    def status(self, status):
        if self.emit is not None:
            self.emit("status", status=status)

    def start(self):
        self.status("connecting")
        self.thread.start()

    def close(self):
        """请求后台退出，给连接清理留出时间。"""
        self.stop.set()
        if self.loop is not None and not self.loop.is_closed() and self.task is not None:
            try:
                self.loop.call_soon_threadsafe(self.task.cancel)
            except RuntimeError:
                pass
        self.thread.join(timeout=4)

    def run(self):
        """持有进程锁并隔离 QQ 服务启动错误。"""
        try:
            if self.stop.is_set():
                return
            path = self.config.lock_path
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with path.open("a+b") as lock:
                if not try_lock_bot(lock):
                    self.status("disconnected")
                    log.warning("QQ Bot 进程已在运行")
                    return 1
                asyncio.run(self.run_tasks())
        except Exception as error:
            self.status("disconnected")
            log.warning("QQ Bot 后台退出（%s）", type(error).__name__)
            return 1
        return 0

    async def run_tasks(self):
        self.loop = asyncio.get_running_loop()
        self.task = asyncio.current_task()
        if self.stop.is_set():
            return
        api = QQAPI(self.config)
        try:
            with closing(Jobs(self.config.data_dir, api, self.processor, self.emit)) as jobs:
                gateway = Gateway(api, jobs.enqueue, self.status)
                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(gateway.run())
                    tasks.create_task(jobs.run())
        except asyncio.CancelledError:
            pass
        finally:
            await api.http.aclose()
