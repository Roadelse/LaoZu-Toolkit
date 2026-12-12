"""绘制棋盘内外装备的识别标注与原像素爆炸图。

< Last Update @ 2026-11-29 20:28:00 >

CHANGELOG
    - 2026-11-29 向 CLI 和应用共用的识别标注提供入口。
    - 2026-11-29 增加待摆放区和分隔线。
    - 2026-11-28 接入整件平移布局，说明使用本轮识别的名称、配置 ID 和共鸣。
"""
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..common.geometry import pixel_box
from ..equipment_identify.explosion import render_explosion, source_parts


def overlay(image, result):
    """标注格状态、低置信度提示和配置 ID，保留原图坐标。

    < Last Update @ 2026-11-28 18:18:00 >

    CHANGELOG
        - 2026-11-28 在低置信度格右上角加圆点。
        - 2026-11-27 以实例为单位高亮未决原因。
    """
    image = image.copy()
    colors = {"unavailable": (180, 180, 180), "available_empty": (100, 210, 80),
              "occupied": (225, 190, 85)}
    for cell in result["board"]["cells"]:
        left, top, right, bottom = pixel_box(cell["bounds"])
        cv2.rectangle(image, (left, top), (right-1, bottom-1), colors[cell["state"]], 1)
        if cell.get("state_low_confidence"):
            cv2.circle(image, (right-6, top+5), 4, (0, 165, 255), -1)
    for key in ("inside", "outside"):
        for item in result[key]["equipment"]:
            left, top, _, _ = pixel_box(item["cell_geometry"][0]["bounds"])
            text = f'{item["instance_id"]}={item["equipment_id"] or "?"}'
            color = (110, 245, 90) if item["equipment_id"] is not None else (40, 115, 255)
            label_y = min(image.shape[0] - 3, top + 23)
            cv2.putText(image, text, (left+1, label_y), cv2.FONT_HERSHEY_SIMPLEX, .49, (0, 0, 0), 3)
            cv2.putText(image, text, (left+1, label_y), cv2.FONT_HERSHEY_SIMPLEX, .49, color, 1, cv2.LINE_AA)
    return image


def render_equipment_explosion(image, result):
    """在 RGB 原图中按识别分组取像素，返回展开图和裁片布局。

    < Last Update @ 2026-11-29 01:32:00 >

    CHANGELOG
        - 2026-11-29 合成内外两区及局部待复核证据。
        - 2026-11-28 将当前识别文档适配到位置保持展开布局。
    """
    labels = {"unavailable": "不可用", "available_empty": "可用未部署"}
    font = Path.home() / ".local/share/fonts/laozu-msyh.ttc"
    config = {
        "equipment_identify": {"explosion": {
            "heading": "棋盘内装备", "initial_scale": 1.25, "scale_step": .15, "max_scale_steps": 50,
            "separation_pixels": 14, "padding": 48, "heading_height": 50,
            "legend_width": 320, "legend_line_height": 21,
            "label_width": 58, "label_height": 22, "background_rgb": [235, 238, 242],
        }},
        "labels": {"cell_state": labels}, "review": {"font_file": font},
    }
    items = []
    inside = result["inside"]
    for item in inside["equipment"]:
        metadata = item["metadata"] or {}
        evidence = item["observed"]
        element = metadata.get("element") or evidence.get("element", {}).get("value")
        category = metadata.get("type") or evidence.get("type", {}).get("value")
        resonance = item["resonance"]
        value = resonance["observed"] if resonance["catalog"] is None else resonance["catalog"]
        items.append({
            "id": item["instance_id"], "cells": item["cells"], "cell_count": len(item["cells"]),
            "element_label": element, "type_label": category,
            "quality_label": metadata.get("name", "装备待核对"),
            "quality": "red" if metadata.get("kind") == "red" else None,
            "resonance": {"observed_value": value}, "awakening_level": item["awakening"]["level"],
            "status": f'ID {item["equipment_id"]}' if metadata else "ID 待核对",
        })
    board = result["board"]
    picture, layout = render_explosion(image, {"status": inside["status"], "cells": board["cells"],
                                               "equipment": items}, config)
    return append_outside(image, picture, layout, result["outside"], config["equipment_identify"]["explosion"], font)


def append_outside(image, board_picture, layout, outside, options, font_path):
    """在分隔线下按原图从左到右展示待摆放装备及待复核位置。

    < Last Update @ 2026-11-29 01:32:00 >

    CHANGELOG
        - 2026-11-29 每件装备按独立的局部行列裁切，并给复核点保留周围原图。
    """
    pad = options["padding"]
    font = ImageFont.truetype(str(font_path), 17) if font_path.is_file() else ImageFont.load_default(size=17)
    entries = []
    for item in sorted(outside["equipment"], key=lambda i: (i["bounds"]["left"], i["bounds"]["top"])):
        indexed = {(cell["row"], cell["col"]): cell for cell in item["cell_geometry"]}
        parts = source_parts(item["cells"], indexed)
        bounds = pixel_box(item["bounds"])
        meta = item["metadata"] or {}
        title = f'{item["instance_id"]}  {meta.get("name", "装备待核对")}'
        resonance = item["resonance"]["catalog"]
        if resonance is None:
            resonance = item["resonance"]["observed"]
        subtitle = f'ID {item["equipment_id"] or "?"}  共鸣 {resonance if resonance is not None else "?"}'
        if meta.get("kind") == "red":
            level = item["awakening"]["level"]
            subtitle += f'  觉醒 {level if level is not None else "?"}'
        entries.append({"id": item["instance_id"], "region": "outside", "kind": "equipment",
                        "cells": item["cells"], "source_pixels": list(bounds), "parts": parts,
                        "title": title, "subtitle": subtitle})

    marks = [(pixel_box(a["bounds"]), "角标") for a in outside.get("unexplained_anchors", [])]
    marks += [(b["source_pixels"], "底板") for b in outside.get("unexplained_bases", [])]
    if marks:
        # 复核点的上下文单独展示，避免在已识别装备的裁片上画框。
        boxes = [box for box, _ in marks]
        x0, y0, x1, y1 = pixel_box(outside["search_bounds"])
        margin = max(pad, max(b[3]-b[1] for b in boxes) + 4)
        context = [max(x0, min(b[0] for b in boxes) - margin), max(y0, min(b[1] for b in boxes) - 2*margin),
                   min(x1, max(b[2] for b in boxes) + margin), min(y1, max(b[3] for b in boxes) + margin)]
        entries.append({"region": "outside", "kind": "review", "source_pixels": context,
                        "title": "待复核", "subtitle": "、".join(dict.fromkeys(label for _, label in marks)),
                        "marks": [{"source_pixels": list(box), "label": label} for box, label in marks]})

    board_height, board_width = board_picture.shape[:2]
    x, top = pad, board_height + 90
    bottom = board_height + 65
    for entry in entries:
        left, upper, right, lower = entry["source_pixels"]
        entry["translation"] = [x-left, top-upper]
        entry["label_pixels"] = [x, top-29, x + math.ceil(font.getlength(entry["title"])), top]
        x += max(right-left, math.ceil(font.getlength(entry["title"])),
                 math.ceil(font.getlength(entry["subtitle"]))) + pad
        bottom = max(bottom, top + lower-upper + 40)
    width = max(board_width, x)
    picture = Image.new("RGB", (width, bottom), tuple(options["background_rgb"]))
    picture.paste(Image.fromarray(board_picture), (0, 0))
    draw = ImageDraw.Draw(picture)
    draw.line((0, board_height, width-1, board_height), fill="#78838d", width=2)
    draw.text((pad, board_height+15), f'上方待摆放装备 · 已识别 {len(outside["equipment"])} 件', font=font, fill="#202020")
    source = Image.fromarray(image)
    for entry in entries:
        dx, dy = entry["translation"]
        l, t, _, b = entry["source_pixels"]
        draw.text((l+dx, t+dy-29), entry["title"], font=font, fill="#202020")
        draw.text((l+dx, b+dy+4), entry["subtitle"], font=font, fill="#555555")
        if entry["kind"] == "review":
            picture.paste(source.crop(entry["source_pixels"]), (l+dx, t+dy))
            for mark in entry["marks"]:
                left, upper, right, lower = mark["source_pixels"]
                draw.rectangle((left+dx, upper+dy, right+dx-1, lower+dy-1), outline="#ff3030", width=3)
        else:
            cells = [part["source_pixels"] for part in entry["parts"] if part["kind"] == "cell"]
            cx, cy = (sum((box[d]+box[d+2])/2 for box in cells)/len(cells) for d in (0, 1))
            entry["source_centroid"] = [cx, cy]
            entry["target_centroid"] = [cx+dx, cy+dy]
            for part in entry["parts"]:
                box = part["source_pixels"]
                picture.paste(source.crop(box), (box[0]+dx, box[1]+dy))
    for obj in layout["objects"]:
        obj["region"] = "inside"
    layout["objects"].extend(e for e in entries if e["kind"] == "equipment")
    layout.update(width=width, height=bottom, divider_y=board_height,
                  outside_review=[e for e in entries if e["kind"] == "review"])
    return np.asarray(picture), layout
