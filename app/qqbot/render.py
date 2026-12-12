"""在原棋盘 PNG 外加 QQ 摘要和未装入装备清单。

< Last Update @ 2026-12-02 13:46:00 >

CHANGELOG
    - 2026-12-02 显示快速装入的全装目标。
    - 2026-12-02 用识别快照、实际优化耗时和原图裁片绘制回信。
"""

from datetime import datetime
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from component.common.geometry import pixel_box
from component.optimizer.rendering import INK, MUTED, PAPER, chinese_font


def render_reply(board_png, original, document, result, scan_seconds, solve_seconds):
    """保留棋盘原像素，在上下区域分别绘制摘要和未放入装备。"""
    with Image.open(BytesIO(board_png)) as board_file, Image.open(BytesIO(original)) as source_file:
        board = board_file.convert("RGB")
        source = source_file.convert("RGB")

    layout = result["after"]
    unplaced = layout["unplaced"]
    margin, top, row_height, thumb_size = 24, 162, 90, 70
    width = max(600, board.width + 2 * margin)
    board_bottom = top + board.height
    height = board_bottom + 58 + len(unplaced) * row_height
    picture = Image.new("RGB", (width, height), PAPER)
    picture.paste(board, ((width - board.width) // 2, top))
    draw = ImageDraw.Draw(picture)
    font_path = chinese_font()
    title_font, body_font, small_font = (
        ImageFont.truetype(font_path, size) if font_path else ImageFont.load_default(size=size)
        for size in (30, 21, 18)
    )

    objective = result["objective"]
    before = result["before"]["scores"][objective]
    after = layout["scores"][objective]
    local_time = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
    total = layout["equipment_count"] + len(unplaced)
    used, capacity = layout["occupied_cells"], result["board"]["available_cells"]
    if font_path:
        labels = {"resonance": "共鸣", "health": "生命", "attack": "攻击", "defense": "防御"}
        method = "快速优化"
        if result["mode"] == "deep":
            method = "最优模式 · 已证明最优" if result["search"]["proven_optimal"] else "最优模式 · 未证明最优"
        title = "老祖背包 · 摆放结果"
        scores = ("快速装入  |  目标全部装入" if result["mode"] == "pack"
                  else f"{method}  |  {labels[objective]} {before:g} → {after:g}")
        timing = f"识别 {scan_seconds:.2f} 秒  ·  优化 {solve_seconds:.2f} 秒  ·  {local_time}"
        counts = f"已装入 {layout['equipment_count']} / {total} 件  ·  占用 {used} / {capacity} 格"
        heading = f"未装入 {len(unplaced)} 件" if unplaced else "全部装备已装入"
    else:
        method = "Quick"
        if result["mode"] == "deep":
            method = "Proven optimal" if result["search"]["proven_optimal"] else "Best found"
        title = "Backpack layout"
        scores = ("Quick packing  |  Fit all equipment" if result["mode"] == "pack"
                  else f"{method}  |  {objective.title()} {before:g} to {after:g}")
        timing = f"Scan {scan_seconds:.2f}s  |  Optimize {solve_seconds:.2f}s  |  {local_time}"
        counts = f"Placed {layout['equipment_count']}/{total}  |  Occupied {used}/{capacity} cells"
        heading = f"Unplaced equipment ({len(unplaced)})" if unplaced else "All equipment placed"

    draw.text((margin, 16), title, fill=INK, font=title_font)
    draw.text((margin, 59), scores, fill=INK, font=body_font)
    draw.text((margin, 93), counts, fill=MUTED, font=small_font)
    draw.text((margin, 122), timing, fill=MUTED, font=small_font)
    draw.text((margin, board_bottom + 17), heading, fill=INK, font=body_font)

    items = {item["instance_id"]: item for region in ("inside", "outside")
             for item in document[region]["equipment"]}
    for index, entry in enumerate(unplaced):
        item = items[entry["instance_id"]]
        y = board_bottom + 51 + index * row_height
        left, upper, right, lower = pixel_box(item["bounds"])
        thumb = Image.new("RGB", (right - left, lower - upper), PAPER)
        for cell in item["cell_geometry"]:
            x, yy, r, b = pixel_box(cell["bounds"])
            thumb.paste(source.crop((x, yy, r, b)), (x - left, yy - upper))
        thumb.thumbnail((thumb_size, thumb_size), Image.Resampling.LANCZOS)
        picture.paste(thumb, (margin + (thumb_size - thumb.width) // 2, y + (thumb_size - thumb.height) // 2))
        label = item["metadata"]["name"] if font_path else f"Equipment {item['equipment_id']}"
        draw.text((margin + thumb_size + 18, y + 11), label, fill=INK, font=body_font)
        details = (f"{len(item['cells'])} 格  ·  共鸣 {item['resonance']['catalog']}" if font_path
                   else f"{len(item['cells'])} cells  |  Resonance {item['resonance']['catalog']}")
        draw.text((margin + thumb_size + 18, y + 40), details, fill=MUTED, font=small_font)

    output = BytesIO()
    picture.save(output, "PNG")
    return output.getvalue()
