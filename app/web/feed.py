"""在线页面使用的 QQ 最新任务与其截图。

< Last Update @ 2026-12-01 >

CHANGELOG
    - 2026-12-01 提供线程安全的 QQ 状态和原图供 SSE 读取。
"""

from collections import OrderedDict
import logging
from threading import Condition


IMAGE_PREFIX = "/api/qq/images/"
EVENTS_URL = "/api/qq/events"
log = logging.getLogger(__name__)


class Feed:
    def __init__(self, workspace):
        self.workspace = workspace
        self.condition = Condition()
        self.closed = False
        self.version = 0
        self.connection = "disabled"
        self.job = None
        self.images = OrderedDict()

    def publish(self, event, **fields):
        """把 QQ 事件转为可编辑的背包会话与网页快照。"""
        try:
            if event == "recognized":
                job_id = fields["job_id"]
                scene = self.workspace.register_scene(job_id, fields["content"], fields["analysis"],
                                                      source="external", issue=fields["issue"])
                self.update(job_id, scene=scene)
            elif event == "layout":
                job_id, final = fields["job_id"], fields["final"]
                result = self.workspace.register_layout(job_id, fields["result"], fields["png"], final=final)
                if final:
                    self.update(job_id, phase="result", result=result, progress=None, delivery="sending")
                else:
                    self.update(job_id, progress=result)
            else:
                handlers = {"begin": self.begin, "status": self.status,
                            "update": self.update, "download_failed": self.download_failed}
                handlers[event](**fields)
        except Exception:
            log.exception("同步 QQ 任务到背包页失败")

    def status(self, status):
        """更新机器人连接状态并唤醒 SSE 客户端。"""
        with self.condition:
            if self.connection != status:
                self.connection = status
                self.changed()

    def begin(self, job_id, content, mime, options=None):
        """保存原始截图并发布新任务。"""
        with self.condition:
            self.images[job_id] = (content, mime)
            self.images.move_to_end(job_id)
            while len(self.images) > 6:
                self.images.popitem(last=False)
            self.job = {"id": job_id, "options": options or {}, "phase": "scanning", "image_url": f"{IMAGE_PREFIX}{job_id}",
                        "filename": "QQ 截图" + (".png" if mime == "image/png" else ".jpg")}
            self.changed()

    def update(self, job_id, **fields):
        """发布完整快照。上一条任务的迟到回调不会改变新任务。"""
        with self.condition:
            if self.job is not None and self.job["id"] == job_id:
                self.job = {**self.job, **fields}
                self.changed()

    def download_failed(self, job_id, message):
        """附件无法下载时也让页面显示这一任务的结果。"""
        with self.condition:
            self.job = {"id": job_id, "phase": "failed", "filename": "QQ 截图",
                        "error": message, "delivery": "sending"}
            self.changed()

    def image(self, job_id):
        with self.condition:
            return self.images.get(job_id)

    def changed(self):
        self.version += 1
        self.condition.notify_all()

    def next(self, previous, timeout=15):
        """新连接收到最新快照，后续只发送改变与保活。"""
        with self.condition:
            self.condition.wait_for(lambda: self.closed or self.version != previous, timeout)
            if self.closed or self.version == previous:
                return self.closed, previous, None
            return False, self.version, {"connection": self.connection, "job": self.job}

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify_all()
