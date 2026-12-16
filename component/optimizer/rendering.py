"""从优化结果绘制最终摆放 PNG。

< Last Update @ 2026-12-02 13:46:00 >

CHANGELOG
    - 2026-11-29 使用截图的占格裁片、内部格缝及原棋盘格距。
    - 2026-11-29 按实际占格裁剪 APK 原画，突出装备外轮廓。
"""

from functools import cache
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from statistics import median
from tempfile import NamedTemporaryFile

from PIL import Image, ImageDraw, ImageFont

from ..common.geometry import pixel_box
from ..equipment_identify.explosion import source_parts
from .scoring import board_cell_states

PAPER = "#f8f6ef"
INK = "#243631"
MUTED = "#4e6259"


@cache
def chinese_font():
    """定位可用的中文界面字体，便于离线渲染。

    < Last Update @ 2026-11-29 18:46:00 >

    CHANGELOG
        - 2026-11-29 兼容仓库使用的 WSL 字体路径和常见系统字体。
    """
    candidates = (
        Path.home() / ".local/share/fonts/laozu-msyh.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        Path(os.environ.get("WINDIR", "")) / "Fonts/msyh.ttc",
    )
    return next((str(path) for path in candidates if Path(path).is_file()), None)


def load_screenshot(path, metadata):
    """读取识别 JSON 对应的原截图，验证裁切坐标使用的图像。

    < Last Update @ 2026-11-29 19:27:00 >

    CHANGELOG
        - 2026-11-29 核对原图的尺寸、方向和已有 SHA-256。
    """
    if not path.is_file():
        raise ValueError(f"找不到原截图 {path}，请用 --source-image 指定原截图")
    content = path.read_bytes()
    if metadata.get("sha256") and sha256(content).hexdigest() != metadata["sha256"]:
        raise ValueError(f"原截图与识别结果的 SHA-256 不一致 {path}")
    with Image.open(BytesIO(content)) as image:
        if image.format not in ("JPEG", "PNG") or image.getexif().get(274, 1) not in (0, 1):
            raise ValueError("原截图需要是默认方向的 JPEG 或 PNG")
        if image.size != (metadata["width"], metadata["height"]):
            raise ValueError(f"原截图与识别结果的像素尺寸不一致 {path}")
        return image.convert("RGB")


def render_board(layout, recognition, source, *, copies=None, added_art=None, empty_tile=None):
    """在目标棋盘上拼接装备本身的单元格、相邻格缝及交点。

    < Last Update @ 2026-11-30 15:39:24 >

    CHANGELOG
        - 2026-11-30 用修正的格状态选择空格裁片，并支持 APK 旋涡格作为补图。
        - 2026-11-29 按实例接收复制件的源裁片及手动新增装备的目录图像。
        - 2026-11-29 仅在整数裁切尺寸有差异时调整单块像素尺寸。
    """
    board = recognition["board"]
    indexed = {(cell["row"], cell["col"]): cell for cell in board["cells"]}
    origin_x, origin_y, right, bottom = pixel_box(board["board"]["bounds"])
    items = {item["instance_id"]: item for region in ("inside", "outside")
             for item in recognition[region]["equipment"]}
    owners = {tuple(cell): item["instance_id"] for item in recognition["inside"]["equipment"]
              for cell in item["cells"]}
    # 原图里与装备不贯通的间隙给新布局的外部格缝提供底色。
    samples = []
    for segment in board.get("gap_segments", ()):
        row, col = segment["row"], segment["col"]
        kind = segment["kind"]
        if kind == "intersection":
            continue
        neighbor = (row, col + 1) if kind == "vertical" else (row + 1, col)
        owner = owners.get((row, col))
        if owner is not None and owner == owners.get(neighbor):
            continue
        left, top, right_edge, bottom_edge = pixel_box(segment["bounds"])
        if left >= right_edge or top >= bottom_edge:
            continue
        if kind == "vertical":
            left = (left + right_edge) // 2
            right_edge = left + 1
        else:
            top = (top + bottom_edge) // 2
            bottom_edge = top + 1
        samples.append(source.crop((left, top, right_edge, bottom_edge))
                       .resize((1, 1), Image.Resampling.BOX).getpixel((0, 0)))
    seam_color = tuple(round(median(channel)) for channel in zip(*samples)) if samples else (69, 62, 47)
    picture = Image.new("RGB", (right - origin_x, bottom - origin_y), seam_color)

    def paste(source_box, target_box):
        left, top, right_edge, bottom_edge = target_box
        target_size = (right_edge - left, bottom_edge - top)
        if min(target_size) <= 0 or source_box[0] >= source_box[2] or source_box[1] >= source_box[3]:
            return  # 小于一个原图像素的格缝沿用棋盘底色。
        patch = source.crop(source_box)
        if patch.size != target_size:
            patch = patch.resize(target_size, Image.Resampling.NEAREST)
        picture.paste(patch, (left - origin_x, top - origin_y))

    original_states = board_cell_states(recognition)
    empty = next((indexed[key] for key, state in original_states.items() if state == "available_empty"), None)
    for row, states in enumerate(layout["grid"], 1):
        for col, state in enumerate(states, 1):
            cell = indexed[row, col]
            box = pixel_box(cell["bounds"])
            if state == "#" or (state == "." and original_states[row, col] == "available_empty"):
                paste(box, box)
            elif state == ".":
                if empty is not None:
                    paste(pixel_box(empty["bounds"]), box)
                elif empty_tile is not None:
                    left, top, right_edge, bottom_edge = box
                    patch = empty_tile.resize((right_edge - left, bottom_edge - top), Image.Resampling.BILINEAR)
                    picture.paste(patch, (left - origin_x, top - origin_y))
                else:
                    # 兼容只有棋盘坐标和源截图的调用方式。
                    blank = tuple(round(val * .7 + 255 * .3) for val in seam_color)
                    left, top, right_edge, bottom_edge = box
                    picture.paste(blank, (left - origin_x, top - origin_y,
                                          right_edge - origin_x, bottom_edge - origin_y))

    for placement in layout["placements"]:
        instance = placement["instance_id"]
        target_cells = sorted(map(tuple, placement["cells"]))
        targets = source_parts(target_cells, indexed)
        if added_art and instance in added_art:
            sprite, background = added_art[instance]
            parts = [part["source_pixels"] for part in targets]
            left = min(box[0] for box in parts)
            top = min(box[1] for box in parts)
            width = max(box[2] for box in parts) - left
            height = max(box[3] for box in parts) - top
            layer = Image.new("RGB", (width, height), background)
            resized = sprite.resize(layer.size, Image.Resampling.LANCZOS)
            layer.paste(resized, (0, 0), resized)
            for x, y, r, b in parts:
                if x < r and y < b:
                    picture.paste(layer.crop((x - left, y - top, r - left, b - top)),
                                  (x - origin_x, y - origin_y))
            continue
        item = items[copies.get(instance, instance) if copies else instance]
        source_cells = sorted(map(tuple, item["cells"]))
        dr = target_cells[0][0] - source_cells[0][0]
        dc = target_cells[0][1] - source_cells[0][1]
        if [(y + dr, x + dc) for y, x in source_cells] != target_cells:
            raise ValueError(f"装备占格与截图裁片不同形 {item['instance_id']}")
        source_index = {(cell["row"], cell["col"]): cell for cell in item["cell_geometry"]}
        for original, target in zip(source_parts(source_cells, source_index), targets, strict=True):
            paste(original["source_pixels"], target["source_pixels"])
    return picture


def render_layout(result, recognition, source, *, empty_tile=None):
    """在保留截图格距的棋盘外绘制优化摘要。

    < Last Update @ 2026-12-02 13:46:00 >

    CHANGELOG
        - 2026-12-02 支持快速装入状态。
        - 2026-11-30 向棋盘渲染传入 APK 旋涡空格素材。
        - 2026-11-29 觉醒、共鸣角标和装备光效随截图裁片一起保留。
    """
    layout = result["after"]
    board_image = render_board(layout, recognition, source, empty_tile=empty_tile)
    margin, board_top, footer = 36, 126, 62
    width = max(680, board_image.width + 2 * margin)
    board_left = (width - board_image.width) // 2
    board_bottom = board_top + board_image.height
    picture = Image.new("RGB", (width, board_bottom + footer), PAPER)
    picture.paste(board_image, (board_left, board_top))
    draw = ImageDraw.Draw(picture)
    font_path = chinese_font()
    title_font, text_font = (
        ImageFont.truetype(font_path, size) if font_path else ImageFont.load_default(size=size)
        for size in (33, 19)
    )
    count = layout["equipment_count"]
    omitted = len(layout["unplaced"])
    area = layout["occupied_cells"]
    capacity = result["board"]["available_cells"]
    objective = result["objective"]
    before, after = (f"{result[key]['scores'][objective]:,.2f}".rstrip("0").rstrip(".")
                     for key in ("before", "after"))
    status = result["search"]["status"]
    if font_path:
        labels = {"resonance": "共鸣评分", "health": "生命估算", "attack": "攻击估算", "defense": "防御估算"}
        modes = {"quick": "快速优化", "deep": "深度优化", "pack": "快速装入"}
        statuses = {"optimal": " · 已证明最优", "time_limit": " · 限时最好解",
                    "packing_complete": " · 已全部装入", "packing_infeasible": " · 无法放全",
                    "packing_time_limit": " · 搜索超时"}
        title = "摆放结果"
        summary = f"{labels[objective]}  {before} → {after}    {modes[result['mode']]}{statuses.get(status, '')}"
        footer_text = f"已摆放 {count} / {count + omitted} 件    占用 {area} / {capacity} 格"
        if omitted:
            footer_text += f"    未装入 {omitted} 件"
    else:
        labels = {"resonance": "Resonance", "health": "Health estimate",
                  "attack": "Attack estimate", "defense": "Defense estimate"}
        statuses = {"heuristic": "Quick search", "optimal": "Proven optimal", "time_limit": "Time limit",
                    "packing_complete": "All packed", "packing_infeasible": "Cannot fit all",
                    "packing_time_limit": "Packing time limit"}
        title = "Optimized layout"
        summary = f"{labels[objective]}  {before} to {after}    {statuses[status]}"
        footer_text = f"Placed {count}/{count + omitted} items    Occupied {area}/{capacity} cells"
        if omitted:
            footer_text += f"    Unplaced {omitted}"
    draw.text((margin, 27), title, font=title_font, fill=INK)
    draw.text((margin, 82), summary, font=text_font, fill=MUTED)
    draw.text((margin, board_bottom + 21), footer_text, font=text_font, fill=MUTED)
    return picture


def write_layout_png(path, result, recognition, source_image, *, empty_tile=None):
    """完整绘制后再替换目标文件。

    < Last Update @ 2026-11-30 15:39:24 >

    CHANGELOG
        - 2026-11-30 导出时支持 APK 旋涡空格补图。
        - 2026-11-29 原子发布最终摆放 PNG。
    """
    picture = render_layout(result, recognition, source_image, empty_tile=empty_tile)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        source = Path(temporary.name)
        try:
            picture.save(temporary, format="PNG")
            temporary.close()
            source.replace(path)
        finally:
            source.unlink(missing_ok=True)
