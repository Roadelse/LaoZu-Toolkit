"""组装本地背包工作台、机缘页面和 QQ 事件流。"""

from hashlib import sha256
from io import BytesIO
import json
import mimetypes
from pathlib import Path
import re
from urllib.parse import unquote

from PIL import Image

from app.acoppo_assets import ACOPPO_IMAGE, acoppo_images
from app.backpack.server import ApiError, Handler as BackpackHandler, MAX_UPLOAD, STATIC
from component.common.screenshot_archive import SCREENSHOTS

from .feed import EVENTS_URL, IMAGE_PREFIX


APP = Path(__file__).resolve().parents[1]
ACOPPO = APP / "acoppo-static"
DISCIPLE_ROUTE = "/api/acoppo/disciple"
DISCIPLE_DIR = SCREENSHOTS / "houtian"
QQ_SETUP_ROUTE = "/api/qq/config"
QQ_IMAGE_ROUTE = re.compile(re.escape(IMAGE_PREFIX) + r"([a-f0-9]{32})")
HTML = "text/html; charset=utf-8"
CSS = "text/css; charset=utf-8"
SOURCE = {
    "events_url": EVENTS_URL,
    "label": "QQ",
    "statuses": {"online": "QQ Bot 在线", "connecting": "QQ Bot 连接中", "disconnected": "QQ Bot 暂未连接"},
    "delivery": {"sent": "已回图至 QQ", "text_sent": "已回复 QQ", "sending": "正在回复 QQ",
                 "failed": "QQ 回复失败", "expired": "QQ 回复已超时"},
}


def with_navigation(path, active):
    page = path.read_text(encoding="utf-8")
    links = []
    for key, href, label in (("backpack", "/", "背包优化"), ("acoppo", "/acoppo/", "前辈机缘")):
        current = ' aria-current="page"' if key == active else ""
        links.append(f'<a href="{href}"{current}>{label}</a>')
    nav = '<nav class="tool-nav" aria-label="工具导航">' + "".join(links) + "</nav>"
    return (page.replace("<!-- site-navigation -->", nav)
            .replace("</head>", '  <link rel="stylesheet" href="/tool-nav.css">\n</head>').encode())


def archive_disciple(payload):
    try:
        with Image.open(BytesIO(payload), formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width >= image.height or image.width * image.height > 24_000_000:
                raise ValueError
            suffix = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}[image.format]
            image.load()
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise ApiError(400, "请上传有效的弟子竖屏截图。") from error
    DISCIPLE_DIR.mkdir(parents=True, exist_ok=True)
    target = DISCIPLE_DIR / (sha256(payload).hexdigest() + suffix)
    # 兼容目录中由用户自行命名的原始截图。
    for path in DISCIPLE_DIR.iterdir():
        if path.is_file() and path.stat().st_size == len(payload) and path.read_bytes() == payload:
            return False
    try:
        with target.open("xb") as stream:
            stream.write(payload)
    except FileExistsError:
        return False
    return True


class Handler(BackpackHandler):
    def external_source(self):
        if not self.is_local_dashboard():
            return None
        if self.server.qq_feed is not None:
            return SOURCE
        if getattr(self.server, "qq_setup", None) is not None:
            return {"setup_url": QQ_SETUP_ROUTE}
        return None

    def post_route(self, path):
        if path == DISCIPLE_ROUTE:
            if self.headers.get_content_type() != "application/octet-stream":
                raise ApiError(415, "需要截图文件。")
            self.send_json({"saved": archive_disciple(self.read_body(MAX_UPLOAD))})
            return
        if path != QQ_SETUP_ROUTE:
            return super().post_route(path)
        configure = getattr(self.server, "qq_setup", None)
        if not self.is_local_dashboard() or configure is None:
            raise ApiError(404, "找不到该地址。")
        if self.headers.get_content_type() != "application/json":
            raise ApiError(415, "需要 JSON 配置。")
        try:
            payload = json.loads(self.read_body(4096))
            if not isinstance(payload, dict):
                raise ValueError
            configure(payload.get("app_id"), payload.get("app_secret"))
        except (ValueError, UnicodeError) as error:
            raise ApiError(400, "请输入数字 AppID 和有效的 AppSecret。") from error
        self.send_json(self.external_source())

    def get_route(self, path):
        feed = self.server.qq_feed if self.is_local_dashboard() else None
        if path == "/":
            self.send_bytes(with_navigation(STATIC / "index.html", "backpack"), HTML)
        elif path == "/tool-nav.css":
            self.send_bytes((APP / "tool-nav.css").read_bytes(), CSS)
        elif path == "/acoppo":
            self.send_response(308)
            self.send_header("Location", "/acoppo/")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path in ("/acoppo/", "/acoppo/index.html"):
            page = with_navigation(ACOPPO / "index.html", "acoppo")
            self.send_bytes(page.replace(b'id="ancestor-video"',
                                         f'id="ancestor-video" data-archive="{DISCIPLE_ROUTE}"'.encode()), HTML)
        elif path.startswith("/acoppo/"):
            self.send_acoppo_asset(path.removeprefix("/acoppo/"))
        elif path == EVENTS_URL and feed is not None:
            self.send_events(feed)
        elif (match := QQ_IMAGE_ROUTE.fullmatch(path)) and feed is not None:
            image = feed.image(match[1])
            if image is None:
                raise ApiError(404, "QQ 截图已清理。")
            self.send_bytes(*image)
        else:
            super().get_route(path)

    def send_acoppo_asset(self, route):
        parts = unquote(route).split("/")
        if (any(not part or part.startswith(".") or "\\" in part for part in parts)
                or (len(parts) > 1 and parts[0] not in {"img", "vendor"})
                or (len(parts) == 1 and Path(parts[0]).suffix not in {".js", ".css"})):
            raise ApiError(404, "找不到该地址。")
        relative = "/".join(parts)
        if relative == "img/icon-laozu-toolbox.png" or ACOPPO_IMAGE.fullmatch(relative):
            asset = acoppo_images().get(relative)
        else:
            asset = ACOPPO.joinpath(*parts).resolve()
            if not asset.is_relative_to(ACOPPO):
                raise ApiError(404, "找不到该地址。")
        if asset is None or not asset.is_file():
            raise ApiError(404, "找不到该地址。")
        mime = {"gz": "application/gzip", "wasm": "application/wasm",
                "js": "text/javascript; charset=utf-8", "mjs": "text/javascript; charset=utf-8"}
        content_type = mime.get(asset.suffix.lstrip(".")) or mimetypes.guess_type(asset)[0] or "application/octet-stream"
        self.send_bytes(asset.read_bytes(), content_type)

    def send_events(self, feed):
        """向本机浏览器发送最近的 QQ 任务快照。"""
        self.connection.settimeout(20)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        version = None
        try:
            while True:
                closed, version, snapshot = feed.next(version)
                if closed:
                    return
                event = ": keepalive\n\n" if snapshot is None else (
                    f"id: {version}\ndata: {json.dumps(snapshot, ensure_ascii=False)}\n\n"
                )
                self.wfile.write(event.encode())
                self.wfile.flush()
        except OSError:
            return
