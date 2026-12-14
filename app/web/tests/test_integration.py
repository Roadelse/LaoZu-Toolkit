"""验证 QQ 计算结果在组合应用中可直接显示和再次优化。"""

from contextlib import contextmanager
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen

from app.backpack.__main__ import make_server
from app.qqbot.processor import Processor
from app.web.feed import Feed
from app.web.server import Handler
from component.optimizer.scoring import DEFAULT_CATALOG
from component.common.screenshot_archive import SCREENSHOTS, ScreenshotArchive


@contextmanager
def running_workbench(directory):
    args = SimpleNamespace(host="127.0.0.1", port=0, catalog=DEFAULT_CATALOG)
    with patch("app.backpack.server.get_archive", return_value=ScreenshotArchive(Path(directory))):
        server = make_server(args, Handler)
    with server:
        server.qq_feed = Feed(server.workspace)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server, f"http://127.0.0.1:{server.server_port}"
        finally:
            server.qq_feed.close()
            server.shutdown()
            worker.join()


class WorkbenchIntegrationTest(unittest.TestCase):
    def test_disciple_archive(self):
        original = (SCREENSHOTS / "example").glob("*.jpg")
        content = next(original).read_bytes()
        with TemporaryDirectory() as directory, running_workbench(directory) as (_, base):
            target = Path(directory) / "houtian"
            with patch("app.web.server.DISCIPLE_DIR", target):
                with urlopen(base + "/acoppo/", timeout=5) as page:
                    self.assertIn(b'data-archive="/api/acoppo/disciple"', page.read())
                for saved in (True, False):
                    request = Request(base + "/api/acoppo/disciple", data=content,
                                      headers={"Content-Type": "application/octet-stream"})
                    with urlopen(request, timeout=5) as response:
                        self.assertEqual(json.load(response)["saved"], saved)
                self.assertEqual([path.read_bytes() for path in target.iterdir()], [content])

    def test_qq_result_can_be_displayed_and_reoptimized_without_recognition(self):
        original = (SCREENSHOTS / "20260914c.jpg").read_bytes()
        job_id = "a" * 32
        with TemporaryDirectory() as directory, running_workbench(directory) as (server, base):
            workspace, feed = server.workspace, server.qq_feed
            processor = Processor(workspace.catalog, workspace.catalog_document, workspace.archive)
            with patch("app.backpack.server.analyze_screenshot", side_effect=AssertionError("重复识别")):
                feed.publish("begin", job_id=job_id, content=original, mime="image/jpeg")
                analysis, issue = processor.analyze(original)
                self.assertIsNone(issue[0])
                feed.publish("recognized", job_id=job_id, content=original, analysis=analysis, issue=issue)

                def publish(result, png):
                    feed.publish("layout", job_id=job_id, result=result, png=png, final=False)

                result, png = processor.solve(original, analysis, on_progress=publish)
                feed.publish("layout", job_id=job_id, result=result, png=png, final=True)
                feed.publish("update", job_id=job_id, delivery="sent")

                with urlopen(base + "/api/status", timeout=5) as response:
                    events = json.load(response)["external_source"]["events_url"]
                with urlopen(base + events, timeout=5) as response:
                    self.assertEqual(response.headers.get_content_type(), "text/event-stream")
                    response.readline()
                    job = json.loads(response.readline().removeprefix(b"data: "))["job"]
                self.assertEqual(job["delivery"], "sent")
                self.assertEqual(job["scene"]["id"], job_id)
                self.assertIs(workspace.get(job_id).recognition, analysis.document)
                with urlopen(base + job["image_url"], timeout=5) as response:
                    self.assertEqual(response.read(), original)
                board_url = job["result"]["files"]["board.png"]
                with urlopen(base + board_url, timeout=5) as response:
                    self.assertEqual(response.read(), png)

                for path in (events, job["image_url"], board_url):
                    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                    try:
                        connection.request("GET", path, headers={"Host": "example.test"})
                        with connection.getresponse() as response:
                            self.assertEqual(response.status, 404)
                    finally:
                        connection.close()

                hidden = job["scene"]["items"][0]["id"]
                options = {"mode": "quick", "objective": "resonance", "seconds": 1, "hidden": [hidden]}
                request = Request(base + f"/api/scenes/{job_id}/optimize", json.dumps(options).encode(),
                                  {"Content-Type": "application/json"})
                with urlopen(request, timeout=10) as response:
                    changed = json.load(response)
                self.assertNotIn(hidden, [entry["instance_id"] for entry in changed["after"]["placements"]])
