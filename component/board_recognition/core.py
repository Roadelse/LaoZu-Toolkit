"""定位棋盘并用官方空格模板分类。

< Last Update @ 2026-12-05 02:17:51 >

CHANGELOG
    - 2026-11-29 用旋涡底纹识别受邻格光效覆盖的空格。
    - 2026-11-28 所有已定位格都输出三态之一，并标记低置信度。
    - 2026-11-28 棋盘定位使用 APK 底板色。
    - 2026-11-27 保留旧版格缝定位，增加 APK 格状态识别。
"""
from time import perf_counter

import cv2
import numpy as np

from ..common.catalog import GRADES, TILE
from ..common.evidence import read_number
from ..common.geometry import pixel_box
from . import awakening_notice
from .colordiff import ColorDiffConfig
from .geometry import recognize_board

CELL_STATES = frozenset(("unavailable", "available_empty", "occupied"))

# 格边中间段能够同时避开左上角属性、右下角共鸣和大部分原画。
EDGE_REGIONS = (np.s_[5:12, 18:46], np.s_[52:59, 18:46],
                np.s_[18:46, 5:12], np.s_[18:46, 52:59])
SWIRL_CENTER = np.s_[16:48, 16:48]


def tile_image(image, cell):
    """按棋盘像素中心取整，将格内像素缩放至统一匹配尺度。

    < Last Update @ 2026-11-27 19:44:32 >

    CHANGELOG
        - 2026-11-27 原坐标与模板匹配像素独立。
    """
    left, top, right, bottom = pixel_box(cell["bounds"])
    return cv2.resize(image[top:bottom, left:right], (TILE, TILE), interpolation=cv2.INTER_AREA)


def measure_quality(tile, catalog):
    """用较强的两条格边测量各品级底板的像素支持度。

    < Last Update @ 2026-11-27 19:44:32 >

    CHANGELOG
        - 2026-11-27 品级颜色以同位置的官方底板为参照。
    """
    tile = tile.astype(np.float32)
    scores = {}
    for grade in GRADES:
        backdrop = catalog.backgrounds[grade]
        fractions = [np.mean(np.mean(np.abs(tile[area] - backdrop[area]), axis=2) <= 23)
                     for area in EDGE_REGIONS]
        scores[grade] = float(np.mean(sorted(fractions)[-2:]))
    return scores


def matches_exposed_swirl(tile, reference, intact):
    """核对露出区域里的旋涡明暗变化，避开格边和发光像素。

    < Last Update @ 2026-12-05 02:17:51 >

    CHANGELOG
        - 2026-12-05 用同位置的横纵纹理确认局部可见的旋涡。
    """
    sample = tile[SWIRL_CENTER].mean(axis=2)
    expected = reference[SWIRL_CENTER].mean(axis=2)
    visible = intact[SWIRL_CENTER]
    for head, tail in ((np.s_[:, 4:], np.s_[:, :-4]), (np.s_[4:, :], np.s_[:-4, :])):
        gradient = expected[head] - expected[tail]
        texture = np.abs(gradient) >= 5
        deviation = np.abs(sample[head] - sample[tail] - gradient)
        matching = texture & visible[head] & visible[tail] & (deviation < 3)
        if not texture.any() or 5 * matching.sum() < texture.sum():
            return False
    return True


def classify_cell(tile, catalog):
    """比对空格和装备证据，为每个格子选定状态。

    < Last Update @ 2026-12-05 02:17:51 >

    CHANGELOG
        - 2026-12-05 单通道整格误差较大时，复核未受光处的旋涡纹理。
        - 2026-11-30 在可用旋涡格上复核邻格光效。
        - 2026-11-29 比对原色像素和单通道底纹识别叠加光效。
        - 2026-11-28 弱证据按相对阈值的支持度选择状态并标记低置信度。
        - 2026-11-27 扩展格归入不可用且保留 subtype。
    """
    inset = np.s_[5:-5, 5:-5]
    errors = {kind: float(np.sqrt(np.mean((tile[inset] - ref[inset]) ** 2)))
              for kind, ref in catalog.empty.items()}
    ranking = sorted(errors, key=errors.get)
    best, runner = ranking[:2]
    quality = measure_quality(tile, catalog)
    empty_limit = 27 if best == "expandable" else 17
    empty_match = errors[best] <= empty_limit and errors[runner] - errors[best] >= 4
    quality_support = max(quality.values()) / .15
    state = "available_empty" if best == "available_empty" else "unavailable"
    badge = None
    low_confidence = False
    if not empty_match and best == "available_empty":
        # 邻格发光会抬亮旋涡空格。用露出的原色和受光最少的通道复核底纹。
        reference = catalog.empty[best]
        delta = tile - reference
        original_pixels = np.abs(delta).max(axis=2) <= 8
        darkened_pixels = delta[inset].min(axis=2) < -10
        channel_rmse = np.sqrt(np.mean(delta[inset] ** 2, axis=(0, 1)))
        empty_match = original_pixels[inset].mean() > .10 and darkened_pixels.mean() < .04 and (
            channel_rmse.min() < 10 or matches_exposed_swirl(tile, reference, original_pixels))
    if not empty_match:
        if quality_support >= 1:
            state = "occupied"
        else:
            badge = read_number(tile, catalog)
            badge_support = badge["score"] / .75 if badge["value"] is not None else 0.
            low_confidence = badge_support < 1
            # 支持度以各自的确认门槛为 1，弱证据按接近门槛的程度比较。
            empty_support = empty_limit / max(errors[best], empty_limit)
            if not low_confidence or max(quality_support, badge_support) > empty_support:
                state = "occupied"
    return {"state": state, "subtype": None if state == "occupied" else best,
            "available": state != "unavailable", "state_low_confidence": low_confidence,
            "state_template_rmse": errors, "quality_scores": quality, "state_badge_reading": badge}


def recognize(image, catalog):
    """识别完整棋盘、每个单元格以及互不重叠的内部缝段。

    < Last Update @ 2026-12-03 13:32:45 >

    CHANGELOG
        - 2026-12-03 定位可觉醒提示后用未遮挡底纹复核覆盖格。
        - 2026-11-30 标记格状态语义版本，供旧识别结果兼容。
        - 2026-11-30 记录棋盘定位、格状态分类和格缝整理耗时。
        - 2026-11-28 将分类置信度作为逐格证据输出。
        - 2026-11-28 向格缝定位传入底板精灵的颜色。
        - 2026-11-27 输出格段、交点以及分类证据。
    """
    start = perf_counter()
    config = ColorDiffConfig(background_rgb=catalog.board_rgb)
    location = recognize_board(cv2.cvtColor(image, cv2.COLOR_RGB2BGR), config=config)
    located = perf_counter()
    profile = {"geometry": round(1000 * (located - start), 2)}
    location["profile_ms"] = profile
    location["cell_state_version"] = 2
    if location["status"] != "ok":
        return location
    for cell in location["cells"]:
        cell.update(classify_cell(tile_image(image, cell), catalog))
    notice = awakening_notice.inspect(image, location, catalog)
    if notice is not None:
        location["awakening_notice"] = notice
    classified = perf_counter()
    cells = {(c["row"], c["col"]): c["bounds"] for c in location["cells"]}
    segments = []
    for row, col in cells:
        bounds = cells[row, col]
        right, below = cells.get((row, col+1)), cells.get((row+1, col))
        if right:
            segments.append({"kind": "vertical", "row": row, "col": col,
                             "bounds": dict(bounds, left=bounds["right"], right=right["left"])})
        if below:
            segments.append({"kind": "horizontal", "row": row, "col": col,
                             "bounds": dict(bounds, top=bounds["bottom"], bottom=below["top"])})
        if right and below:
            segments.append({"kind": "intersection", "row": row, "col": col,
                             "bounds": {"left": bounds["right"], "right": right["left"],
                                        "top": bounds["bottom"], "bottom": below["top"]}})
    location["gap_segments"] = segments
    location["geometry_status"] = "ok"
    profile.update(classification=round(1000 * (classified - located), 2),
                   gap_segments=round(1000 * (perf_counter() - classified), 2))
    return location
