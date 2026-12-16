"""同源 Web API，负责识别会话、调整装备池和返回摆放预览。

< Last Update @ 2026-12-11 22:39:12 >

CHANGELOG
    - 2026-12-01 为 QQ 截图提供实时事件，并复用同一份摆放图。
    - 2026-11-29 根据隐藏和新增清单求解，保留截图实例的图像来源。
    - 2026-11-29 分开上传识别和布局优化，在同一截图上复用识别结果。
"""

from collections import OrderedDict
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from ipaddress import ip_address
import json
from pathlib import Path
from threading import Lock
from time import perf_counter
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4
import re

import cv2

from component.board_recognition.awakening_notice import blocked_message
from component.common.catalog import Catalog, GRADES, TILE
from component.common.geometry import pixel_box
from component.optimizer.scoring import EquipmentAddition, board_cell_states, equipment_copy_limit, read_json
from component.optimizer.solver import optimize
from component.workflow.diagnostics import recognition_issue
from component.optimizer.preview import BoardPreview
from component.workflow.screenshot import ScreenshotArchiveError, ScreenshotDecodeError, analyze_screenshot
from component.common import REPOSITORY
from component.common.screenshot_archive import EXAMPLE_SCREENSHOTS_DIR, get_archive


STATIC = Path(__file__).with_name("static")
EXAMPLE = REPOSITORY / "Screenshot" / EXAMPLE_SCREENSHOTS_DIR / "20260917a.jpg"
MAX_UPLOAD = 24 * 1024 * 1024
STATIC_ROUTES = {"/": ("index.html", "text/html; charset=utf-8"),
                 "/app.css": ("app.css", "text/css; charset=utf-8"),
                 "/app.js": ("app.js", "text/javascript; charset=utf-8")}
PROGRESS_MIME = "application/x-ndjson"
SOLVE_ROUTE = re.compile(r"/api/scenes/([a-f0-9]{32})/optimize")
RESULT_ROUTE = re.compile(r"/api/scenes/([a-f0-9]{32})/results/([a-f0-9]{32})/board\.png")
ART_ROUTE = re.compile(r"/api/equipment/([0-9]{1,12})\.(?:png|webp)")
PICKER_ICON_ROUTE = re.compile(r"/api/equipment/icons/(element|type|grade)/([^/]+)\.png")
RECOGNITION_STAGES = (
    ("board", "棋盘识别", {"geometry": "定位棋盘与格线", "classification": "单元格状态分类",
                        "gap_segments": "整理格缝与交点"}),
    ("inside", "棋盘内装备识别", {"preparation": "取样与格缝分组", "matching": "候选匹配与占格覆盖",
                           "recovery": "冲突修复与回查", "finalization": "装备整理与觉醒读取"}),
    ("outside", "上方待摆放装备识别", {"anchors": "检索装备角标", "projection": "格形投影与字段筛选", "matching": "候选确认与原画比对",
                              "recovery": "候选补检与去重", "finalization": "觉醒读取与残留检查"}),
)


@dataclass
class ScreenshotSession:
    """保留原图与识别结果，供重复求解和查看识别输出。"""

    content: bytes
    recognition: dict
    source: str = "web"
    results: OrderedDict = field(default_factory=OrderedDict)
    previews: OrderedDict = field(default_factory=OrderedDict)


class ApiError(Exception):
    """带 HTTP 状态的用户可纠正请求错误。"""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def recognition_summary(document, catalog, *, issue=None):
    """选取三栏界面需要的识别字段，坐标沿用原截图。

    < Last Update @ 2026-12-11 22:39:12 >

    CHANGELOG
        - 2026-12-11 附上需复核的行列及原截图坐标。
        - 2026-12-03 将可觉醒提示范围交给浏览器。
        - 2026-12-02 返回原棋盘是否留有可用空格。
        - 2026-11-30 返回已识别装备的持有上限。
    """
    board = document["board"]
    geometry = board["board"]
    states = board_cell_states(document)
    cells = [{"row": cell["row"], "col": cell["col"], "state": states[cell["row"], cell["col"]],
              "bounds": pixel_box(cell["bounds"])} for cell in board["cells"]]
    items = []
    for region in ("inside", "outside"):
        for item in document[region]["equipment"]:
            meta = item["metadata"] or {}
            items.append({"id": item["instance_id"], "equipment_id": item["equipment_id"], "source": region,
                          "name": meta.get("name", "待确认装备"), "grade": meta.get("grade"),
                          "copy_limit": equipment_copy_limit(meta),
                          "element": meta.get("element"), "types": meta.get("types", []),
                          "resonance": item["resonance"]["catalog"], "awakening": item["awakening"]["level"],
                          "stats": meta.get("stats"), "description": meta.get("description"),
                          "bounds": pixel_box(item["bounds"]),
                          "cell_count": len(item["cells"]),
                          "cells": [pixel_box(cell["bounds"]) for cell in item["cell_geometry"]]})
    reason, locations = recognition_issue(document, catalog) if issue is None else issue
    return {"status": document["status"], "board": {
        "bounds": pixel_box(geometry["bounds"]) if geometry else None,
        "cells": cells, "rows": geometry["rows"] if geometry else 0, "cols": geometry["cols"] if geometry else 0,
        "has_available_empty": "available_empty" in states.values(),
        "awakening_notice": board.get("awakening_notice"),
    }, "items": items, "can_optimize": reason is None, "reason": reason, "review_locations": locations,
        "image": document["image"]}


def recognition_confirmations(document):
    """按最终分组和字段证据统计装备确认方式。

    < Last Update @ 2026-12-01 20:59:15 >

    CHANGELOG
        - 2026-12-01 区分上方字段直认和原画确认。
        - 2026-11-30 直接确认统计纳入字段覆盖，标明例行原画校验件数。
        - 2026-11-30 统计严格格缝及原画裁决的最终装备。
    """
    inside = document["inside"]
    frozen = {tuple(map(tuple, group)) for group in inside.get("grouping", {}).get("frozen", ())}
    direct = checked = required = unconfirmed = 0
    for item in inside["equipment"]:
        identifier = item["equipment_id"]
        if identifier is None:
            unconfirmed += 1
            continue
        if item["identity_method"] == "fields_and_seams":
            direct += 1
            continue
        cells = tuple(map(tuple, item["cells"]))
        observed = item["observed"]
        complete = all(observed[label]["value"] is not None for label in ("element", "resonance")) and (
            len(cells) == 1 or observed.get("type", {}).get("value") is not None
        )
        if (cells in frozen and complete and item["compatible_ids"] == [identifier]
                and item["identity_method"] == "fields_and_art"):
            direct += 1
            checked += 1
        else:
            required += 1
    outside = document["outside"]["equipment"]
    outside_confirmed = sum(item["equipment_id"] is not None for item in outside)
    outside_direct = sum(item["identity_method"] == "outside_fields" for item in outside)
    unconfirmed += len(outside) - outside_confirmed
    return {"seam": direct, "seam_art_checked": checked, "outside_direct": outside_direct,
            "art": required + outside_confirmed - outside_direct, "outside": outside_confirmed - outside_direct,
            "unconfirmed": unconfirmed}


class Workspace:
    """保存近期截图会话，识别和计分由 component 提供。

    < Last Update @ 2026-12-04 00:23:54 >
    """

    def __init__(self, catalog_path):
        self.archive = get_archive()
        self.archive.reconcile()
        self.catalog = Catalog(catalog_path)
        self.term_definitions = {label: term["description"] for term in self.catalog.terms.values()
                                 if term["description"] for label in term["labels"]}
        self.catalog_document = read_json(catalog_path)
        board = self.catalog_document["board"]
        self.picker_icons = {
            "element": board["markers"]["element"],
            "type": board["markers"]["type"],
            "grade": {str(index): board["equipment_backgrounds"][grade]
                      for index, grade in enumerate(GRADES, 1)},
        }
        center = TILE // 2
        self.locked_rgb = self.catalog.empty["unavailable"][center, center].round().astype(int).tolist()
        self.scenes = OrderedDict()
        self.external_scene = None
        self.lock = Lock()

    def analyze(self, content):
        """识别网页上传的图片并保存会话。"""
        try:
            analysis = analyze_screenshot(content, self.catalog, self.archive)
        except ScreenshotDecodeError as error:
            raise ApiError(422, str(error)) from error
        except ScreenshotArchiveError as error:
            raise ApiError(500, str(error)) from error
        return self.register_scene(uuid4().hex, content, analysis)

    def register_scene(self, scene_id, content, analysis, *, source="web", issue=None):
        """接收已完成的识别，供页面显示和后续调整。"""
        started = perf_counter()
        result = analysis.document
        with self.lock:
            self.scenes[scene_id] = ScreenshotSession(content, result, source)
            if source == "external":
                self.external_scene = scene_id
            while len(self.scenes) > 6:
                oldest = next(key for key in self.scenes if key != self.external_scene)
                del self.scenes[oldest]
        summary = recognition_summary(result, self.catalog_document, issue=issue)
        summary["board"]["locked_rgb"] = self.locked_rgb
        finished = perf_counter()
        stages = [{"label": "截图读取、解码与归档", "ms": analysis.input_ms}]
        for key, label, sublabels in RECOGNITION_STAGES:
            stage = result[key]
            stages.append({"label": label,
                           "ms": None if stage["status"] == "not_run" else result["timing_ms"][key],
                           "children": [{"label": sublabels[subkey], "ms": ms}
                                        for subkey, ms in stage.get("profile_ms", {}).items()]})
        stages.extend((
            {"label": "结果一致性校核", "ms": result["timing_ms"]["verification"]},
            {"label": "结果整理与求解校验", "ms": round(1000 * (finished - started), 2)},
        ))
        return {"id": scene_id, **summary,
                "profile": {"total_ms": round(1000 * (finished - analysis.started), 2), "stages": stages,
                            "confirmations": recognition_confirmations(result)}}

    def get(self, scene_id):
        """获取并刷新会话最近使用顺序。"""
        with self.lock:
            if scene_id not in self.scenes:
                raise ApiError(404, "截图会话已清理，请重新选择截图。")
            self.scenes.move_to_end(scene_id)
            return self.scenes[scene_id]

    def result_image(self, scene_id, result_id):
        """读取渲染缓存，网页和 QQ 回复使用相同的 PNG。"""
        scene = self.get(scene_id)
        with self.lock:
            content = scene.results.get(result_id) or scene.previews.get(result_id)
        if content is None:
            raise ApiError(404, "该布局已清理，请重新优化。")
        return content

    def equipment_options(self):
        """从 APK 目录提供可新增的具体装备与阶级。

        < Last Update @ 2026-11-30 18:45:02 >

        CHANGELOG
            - 2026-12-02 返回新增装备对应品阶的描述。
            - 2026-11-30 为可新增装备返回持有上限。
            - 2026-11-30 返回装备族 ID，供新增界面按族选择品阶。
        """
        return [
            {"equipment_id": identifier, "family_id": family["id"], "name": family["name"], "grade": grade["grade"],
             "copy_limit": equipment_copy_limit(family),
             "element": family["element"], "types": family["types"], "resonance": grade["resonance"],
             "stats": grade["stats"], "description": grade["description"], "cell_count": len(family["cells"]),
             "art": f"/api/equipment/{identifier}{Path(grade['images']['thumbnail'].get('path', 'thumbnail.png')).suffix}"}
            for identifier, (family, grade) in self.catalog.entries.items()
        ]

    def equipment_icon_urls(self):
        """发布 APK 属性、类型角标和品阶底板的预览地址。

        < Last Update @ 2026-11-30 18:29:10 >

        CHANGELOG
            - 2026-11-30 提供图像单选的官方素材地址。
        """
        return {kind: {label: f"/api/equipment/icons/{kind}/{quote(label, safe='')}.png" for label in icons}
                for kind, icons in self.picker_icons.items()}

    def edits(self, recognition, options):
        """校验编辑记录，由服务器从原装备恢复复制件的觉醒等级。"""
        originals = {item["instance_id"]: item for region in ("inside", "outside")
                     for item in recognition[region]["equipment"]}
        hidden = options.get("hidden", [])
        additions = options.get("additions", [])
        if (not isinstance(hidden, list) or any(not isinstance(value, str) for value in hidden)
                or not isinstance(additions, list)):
            raise ApiError(400, "装备调整参数不正确。")
        seen = set(originals)
        extra = []
        copies = {}
        for row in additions:
            if not isinstance(row, dict):
                raise ApiError(400, "新增装备参数不正确。")
            instance, identifier, source = (row.get(key) for key in ("id", "equipment_id", "source_id"))
            if (not isinstance(instance, str) or not re.fullmatch(r"A[1-9][0-9]*", instance) or instance in seen
                    or type(identifier) is not int or identifier not in self.catalog.entries):
                raise ApiError(400, "新增装备的实例或配置无效。")
            seen.add(instance)
            awakening = 0
            if source is not None:
                item = originals.get(source) if isinstance(source, str) else None
                if item is None or item["equipment_id"] != identifier:
                    raise ApiError(400, "复制装备的来源与配置不一致。")
                copies[instance] = source
                awakening = item["awakening"]["level"]
            extra.append(EquipmentAddition(instance, identifier, awakening))
        if set(hidden) - seen:
            raise ApiError(400, "隐藏装备不属于当前截图。")
        return hidden, extra, copies

    def solve(self, scene_id, scene, options, *, on_progress=None):
        """用调整后的装备池求解，只缓存用于页面展示的棋盘。

        < Last Update @ 2026-12-04 00:23:54 >

        CHANGELOG
            - 2026-12-04 用手动解锁后的格状态选择求解模式和自动扩格范围。
            - 2026-12-03 转发最优模式的占格优先选项。
            - 2026-12-03 根据锁格数量选择快速装入和扩格预算。
            - 2026-12-02 将网页的扩格预算传入求解器。
            - 2026-11-30 用同一原图渲染器生成实时预览及最终摆放图。
            - 2026-11-30 转发原生优化产生的进度布局。
            - 2026-11-30 原截图没有可复用空格时，使用 APK 旋涡格补图。
        """
        if message := blocked_message(scene.recognition["board"].get("awakening_notice")):
            raise ApiError(422, message)
        mode, objective, seconds = (options.get(key) for key in ("mode", "objective", "seconds"))
        if mode not in ("quick", "deep") or not isinstance(objective, str) or type(seconds) not in (int, float):
            raise ApiError(400, "请选择优化方式、指标及搜索预算。")
        allow_expansion = options.get("allow_expansion", False)
        if type(allow_expansion) is not bool:
            raise ApiError(400, "允许扩格应为布尔值。")
        fill_first = options.get("fill_first", False)
        if type(fill_first) is not bool:
            raise ApiError(400, "优先满格应为布尔值。")
        if fill_first and mode != "deep":
            raise ApiError(422, "优先满格仅用于最优模式。")
        unlocked_cells = options.get("unlocked_cells", [])
        try:
            states = board_cell_states(scene.recognition, unlocked_cells=unlocked_cells)
        except ValueError as error:
            raise ApiError(422, str(error)) from error
        locked_count = sum(state == "unavailable" for state in states.values())
        if locked_count and mode != "quick":
            raise ApiError(422, "当前棋盘有不可用格，仅支持快速装入。")
        if allow_expansion and not locked_count:
            raise ApiError(422, "当前棋盘所有格均可用，无需扩格。")
        if locked_count:
            mode, objective = "pack", "resonance"
        hidden, additions, copies = self.edits(scene.recognition, options)
        expansion_budget = locked_count if allow_expansion else 0
        manual = {item.instance_id: item.equipment_id for item in additions if item.instance_id not in copies}
        preview = BoardPreview(scene.content, scene.recognition, self.catalog, copies=copies, manual=manual)
        previous_board = None
        result_id = None

        def with_board(result, *, final=False):
            nonlocal result_id, previous_board
            board = preview.render(result)
            if board is not previous_board:
                result_id = uuid4().hex
                previous_board = board
            return self.register_layout(scene_id, result, board, final=final, result_id=result_id)

        def publish(result):
            on_progress(with_board(result))

        try:
            result = optimize(scene.recognition, self.catalog_document, mode, objective, seconds, 1,
                              hidden=hidden, additions=additions, expansion_budget=expansion_budget,
                              fill_first=fill_first, unlocked_cells=unlocked_cells,
                              on_progress=publish if on_progress is not None else None)
        except (ValueError, OverflowError) as error:
            raise ApiError(422, str(error)) from error
        return with_board(result, final=True)

    def register_layout(self, scene_id, result, board, *, final, result_id=None):
        """关联现成的棋盘渲染和结果，供页面引用。"""
        with self.lock:
            if scene_id not in self.scenes:
                raise ApiError(404, "截图会话已清理，请重新选择截图。")
            self.scenes.move_to_end(scene_id)
            scene = self.scenes[scene_id]
            frames = scene.results if final else scene.previews
            if result_id is None:
                result_id = next((key for key, content in scene.previews.items() if content is board), None) or uuid4().hex
            if final:
                scene.previews.pop(result_id, None)
            frames[result_id] = board
            frames.move_to_end(result_id)
            while len(frames) > 3:
                frames.popitem(last=False)
        return {**result, "files": {"board.png": f"/api/scenes/{scene_id}/results/{result_id}/board.png"}}


class Handler(BaseHTTPRequestHandler):
    """接收浏览器同源请求，返回 JSON 或当前会话资源。"""

    def send_bytes(self, content, mime, status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, document, status=200):
        self.send_bytes(json.dumps(document, ensure_ascii=False).encode(), "application/json; charset=utf-8", status)

    def solve_stream(self, workspace, scene_id, scene, options):
        """逐行发送进度和最终结果，按求解器的节奏刷新。

        < Last Update @ 2026-11-30 16:34:55 >

        CHANGELOG
            - 2026-11-30 保留同步接口，同时支持 NDJSON 进度流。
        """
        started = False

        def send_event(kind, data):
            nonlocal started
            if not started:
                self.send_response(200)
                self.send_header("Content-Type", f"{PROGRESS_MIME}; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                started = True
            event = json.dumps({"type": kind, "data": data}, ensure_ascii=False)
            self.wfile.write(event.encode() + b"\n")
            self.wfile.flush()

        try:
            result = workspace.solve(scene_id, scene, options, on_progress=lambda data: send_event("progress", data))
            send_event("result", result)
        except (BrokenPipeError, ConnectionResetError):
            raise
        except ApiError as error:
            if not started:
                raise
            send_event("error", str(error))
        except (OSError, ValueError, KeyError, TypeError, cv2.error) as error:
            if not started:
                raise
            self.log_error("%s", error)
            send_event("error", "生成优化结果失败，请查看服务日志。")

    def read_body(self, maximum):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise ApiError(400, "无法读取上传长度。") from error
        if length <= 0:
            raise ApiError(400, "请求内容为空。")
        if length > maximum:
            raise ApiError(413, "文件超过允许上传的大小。")
        return self.rfile.read(length)

    def do_GET(self):
        self.handle_routes(self.get_route)

    def do_POST(self):
        self.handle_routes(self.post_route)

    def is_local_dashboard(self):
        """外部任务截图只向本机网页公开。"""
        try:
            host = urlsplit("//" + self.headers.get("Host", "")).hostname
            if host == "localhost":
                return ip_address(self.client_address[0]).is_loopback
            return ip_address(host).is_loopback and ip_address(self.client_address[0]).is_loopback
        except ValueError:
            return False

    def handle_routes(self, route):
        try:
            route(urlsplit(self.path).path)
        except (BrokenPipeError, ConnectionResetError):
            return
        except ApiError as error:
            self.send_json({"error": str(error)}, error.status)
        except (OSError, ValueError, KeyError, TypeError, cv2.error) as error:
            self.log_error("%s", error)
            self.send_json({"error": "处理失败，请检查截图或查看服务日志。"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def external_source(self):
        """可由组合应用接入的外部截图事件。"""
        return None

    def get_route(self, path):
        if path == "/img/icon-laozu-toolbox.png":
            self.send_bytes((STATIC.parents[2] / "assets/icon-laozu-toolbox.png").read_bytes(), "image/png")
        elif path == "/tool-shell.css":
            stylesheet = STATIC.parents[1] / "acoppo-static" / "tool-shell.css"
            self.send_bytes(stylesheet.read_bytes(), "text/css; charset=utf-8")
        elif path in STATIC_ROUTES:
            name, mime = STATIC_ROUTES[path]
            self.send_bytes((STATIC / name).read_bytes(), mime)
        elif path == "/api/status":
            self.send_json({"example": EXAMPLE.is_file(), "max_upload_bytes": MAX_UPLOAD,
                            "term_definitions": self.server.workspace.term_definitions,
                            "external_source": self.external_source()})
        elif path == "/api/example" and EXAMPLE.is_file():
            self.send_bytes(EXAMPLE.read_bytes(), "image/jpeg")
        elif path == "/api/equipment":
            self.send_json(self.server.workspace.equipment_options())
        elif path == "/api/equipment/icons":
            self.send_json(self.server.workspace.equipment_icon_urls())
        elif match := PICKER_ICON_ROUTE.fullmatch(path):
            workspace = self.server.workspace
            icon = workspace.picker_icons[match[1]].get(unquote(match[2]))
            if icon is None:
                raise ApiError(404, "找不到该装备标记。")
            self.send_bytes((workspace.catalog.path.parent / icon["path"]).read_bytes(), "image/png")
        elif match := ART_ROUTE.fullmatch(path):
            catalog = self.server.workspace.catalog
            entry = catalog.entries.get(int(match[1]))
            if entry is None:
                raise ApiError(404, "找不到该配置的装备。")
            image = entry[1]["images"]["thumbnail"]
            if image["status"] != "ok":
                raise ApiError(404, "找不到该配置的缩略图。")
            thumbnail = catalog.path.parent / image["path"]
            mime = "image/webp" if thumbnail.suffix == ".webp" else "image/png"
            self.send_bytes(thumbnail.read_bytes(), mime)
        elif match := RESULT_ROUTE.fullmatch(path):
            scene_id, result_id = match.groups()
            workspace = self.server.workspace
            if workspace.get(scene_id).source == "external" and not self.is_local_dashboard():
                raise ApiError(404, "找不到该地址。")
            self.send_bytes(workspace.result_image(scene_id, result_id), "image/png")
        else:
            raise ApiError(404, "找不到该地址。")

    def post_route(self, path):
        workspace = self.server.workspace
        if path == "/api/scenes":
            if self.headers.get_content_type() not in ("image/jpeg", "image/png", "application/octet-stream"):
                raise ApiError(415, "请选择 JPEG 或 PNG 截图。")
            self.send_json(workspace.analyze(self.read_body(MAX_UPLOAD)), 201)
        elif match := SOLVE_ROUTE.fullmatch(path):
            if self.headers.get_content_type() != "application/json":
                raise ApiError(415, "需要 JSON 优化参数。")
            try:
                options = json.loads(self.read_body(64 * 1024))
            except (ValueError, UnicodeDecodeError) as error:
                raise ApiError(400, "无法读取优化参数。") from error
            if not isinstance(options, dict):
                raise ApiError(400, "优化参数应为对象。")
            scene_id = match[1]
            scene = workspace.get(scene_id)
            if scene.source == "external" and not self.is_local_dashboard():
                raise ApiError(404, "找不到该地址。")
            if self.headers.get("Accept") == PROGRESS_MIME:
                self.solve_stream(workspace, scene_id, scene, options)
            else:
                self.send_json(workspace.solve(scene_id, scene, options))
        else:
            raise ApiError(404, "找不到该地址。")
