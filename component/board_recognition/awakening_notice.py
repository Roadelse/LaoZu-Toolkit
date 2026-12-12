"""识别棋盘右侧的可觉醒提示，验证受遮挡格的可见底纹。

< Last Update @ 2026-12-03 14:12:00 >

CHANGELOG
    - 2026-12-03 仅在受遮挡格全都能确认未部署或不可用时继续识别。
"""
from functools import cache
import json
from pathlib import Path

import cv2
import numpy as np

from ..common.catalog import TILE
from ..common.geometry import pixel_box

BLOCKED = "AWAKENING_NOTICE_OCCLUSION"


def blocked_message(notice):
    """向截图提交者报告无法安全识别的格子。

    < Last Update @ 2026-12-03 13:23:00 >

    CHANGELOG
        - 2026-12-03 给出格坐标与重拍条件。
    """
    if not notice or not notice["blocked_cells"]:
        return None
    cells = "、".join(f"第 {row} 行第 {col} 列" for row, col in notice["blocked_cells"])
    return f"「可觉醒」提醒遮挡了{cells}，无法确认格内装备。请处理提醒，待它消失后重新截图。"


def inspect(image, board, catalog):
    """定位提示并重判所有相交格，只采用遮挡区外的足量底纹。

    < Last Update @ 2026-12-03 14:12:00 >

    CHANGELOG
        - 2026-12-03 向界面返回逐格的确认状态与初始观测。
        - 2026-12-03 将提示像素排除在空格和锁格的模板评分之外。
    """
    bounds = find_notice(image, board)
    if bounds is None:
        return None
    left, top, right, bottom = bounds
    affected, blocked, cell_results = [], [], []
    for cell in board["cells"]:
        x, y, end_x, end_y = pixel_box(cell["bounds"])
        l, t, r, b = max(left, x), max(top, y), min(right, end_x), min(bottom, end_y)
        if r <= l or b <= t:
            continue
        coord = [cell["row"], cell["col"]]
        affected.append(coord)
        reading = {"row": coord[0], "col": coord[1], "state": None, "observed_state": cell["state"], "subtype": None}
        cell_results.append(reading)
        width, height = end_x - x, end_y - y
        visible = np.ones((height, width), dtype=np.float32)
        visible[t-y:b-y, l-x:r-x] = 0
        keep = cv2.resize(visible, (TILE, TILE), interpolation=cv2.INTER_AREA)[5:-5, 5:-5] > .95
        if keep.mean() < 1/3:
            cell["state_low_confidence"] = True
            blocked.append(coord)
            continue
        tile = cv2.resize(image[y:end_y, x:end_x], (TILE, TILE), interpolation=cv2.INTER_AREA)[5:-5, 5:-5][keep]
        scores = {kind: float(np.sqrt(np.mean((tile - ref[5:-5, 5:-5][keep])**2)))
                  for kind, ref in catalog.empty.items()}
        best, runner = sorted(scores, key=scores.get)[:2]
        if scores[best] >= 13 or scores[runner] - scores[best] <= 8:
            cell["state_low_confidence"] = True
            blocked.append(coord)
            continue
        state = "available_empty" if best == "available_empty" else "unavailable"
        reading.update(state=state, subtype=best)
        cell.update(state=state, subtype=best, available=state == "available_empty",
                    state_low_confidence=False, state_template_rmse=scores, state_badge_reading=None)
    if not affected:
        return None
    return {"bounds": bounds, "affected_cells": affected, "blocked_cells": blocked, "cell_results": cell_results}


@cache
def word_template():
    """按标准格宽渲染 APK 字体图集中的「可觉醒」三字。

    < Last Update @ 2026-12-03 13:23:00 >

    CHANGELOG
        - 2026-12-03 使用装备预制体的 prop 字形，忽略提示内可变化的装备图标。
    """
    source = json.loads(Path(__file__).with_name("awakening_notice_glyphs.json").read_text(encoding="utf-8"))
    glyphs = np.array([list(row) for row in source["rows"]], dtype=np.float32)
    return cv2.resize(glyphs, (68, 22), interpolation=cv2.INTER_AREA)


def find_notice(image, location):
    """在棋盘右沿找提示文字，并由文字位置定出整张提示的覆盖范围。

    < Last Update @ 2026-12-03 13:23:00 >

    CHANGELOG
        - 2026-12-03 按当前截图的棋盘格尺寸统一定位尺度。
    """
    board = location["board"]
    box = board["bounds"]
    cell_width, cell_height = board["cell_width"], board["cell_height"]
    sx, sy = 105 / cell_width, 105 / cell_height
    x = max(0, round(box["right"] - .76*cell_width))
    y = max(0, round(box["top"] + .8*cell_height))
    right = min(image.shape[1], round(box["right"] + .54*cell_width))
    bottom = min(image.shape[0], round(box["bottom"] + .1*cell_height))
    template = word_template()
    width, height = round((right-x)*sx), round((bottom-y)*sy)
    if width < template.shape[1] or height < template.shape[0]:
        return None
    sx, sy = width / (right-x), height / (bottom-y)
    roi = cv2.resize(image[y:bottom, x:right], (width, height), interpolation=cv2.INTER_AREA)
    red, green, blue = np.moveaxis(roi.astype(np.float32), 2, 0)
    fill = np.clip(np.minimum((red-120)/100, (green-115)/87), 0, 1) * (red-blue > 20)
    response = cv2.matchTemplate(fill, template, cv2.TM_CCOEFF_NORMED)
    pink = ((red >= 148) & (red <= 240) & (red-green >= 25) & (red-green <= 105)
            & (blue-green >= -5) & (blue-green <= 51))
    text_energy = cv2.integral(fill)
    panel_pixels = cv2.integral(pink.astype(np.uint8))
    best = None
    text_h, text_w = template.shape
    for py, px in np.argwhere(response >= .58):
        if (py < 60 or px + 67 > width
                or abs(x + px/sx - (box["right"]-.48*cell_width)) > .20*cell_width):
            continue
        ink = rectangle_sum(text_energy, px, py, text_w, text_h)
        panel = rectangle_sum(panel_pixels, px+4, py-60, 63, 45)
        if ink < .16*text_w*text_h or panel < .08*63*45:
            continue
        if best is None or response[py, px] > best[0]:
            best = response[py, px], px, py
    if best is None:
        return None
    _, px, py = best
    return [max(0, round(x + (px-12)/sx)), max(0, round(y + (py-67)/sy)),
            min(image.shape[1], round(x + (px+77)/sx)), min(image.shape[0], round(y + (py+25)/sy))]


def rectangle_sum(integral, x, y, width, height):
    """用积分图测量候选窗口的亮字或粉色卡片像素。

    < Last Update @ 2026-12-03 13:26:30 >

    CHANGELOG
        - 2026-12-03 卡片底色与文字共同确认可觉醒提示。
    """
    return integral[y+height, x+width] - integral[y, x+width] - integral[y+height, x] + integral[y, x]
