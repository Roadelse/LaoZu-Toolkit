"""在固定格内读取 APK 角标，并用单元格原画核验装备。

< Last Update @ 2026-12-03 01:00:24 >

CHANGELOG
    - 2026-11-29 觉醒角标改在原截图分辨率比对官方火苗及字形。
    - 2026-11-29 增加多格共用位移的原画像素吻合率。
    - 2026-11-28 共用逐格原画误差，支持核对未被特效遮盖的部分。
    - 2026-11-27 增加角标模板、数字独立读取及原画评分。
"""
from functools import cache

import cv2
import numpy as np

from .catalog import TILE, tight_mask

TYPE_MARKER_MIN_SCORE = .855
TYPE_MARKER_MIN_MARGIN = .009


@cache
def marker_templates(catalog, kind, sizes):
    """为固定标记预先缩放模板，仅使用精灵的不透明内区。

    < Last Update @ 2026-11-27 19:44:32 >

    CHANGELOG
        - 2026-11-27 同一目录和尺寸共享模板。
    """
    sprites = catalog.markers[kind] if kind in catalog.markers else catalog.awakening
    templates = []
    for label, sprite in sprites.items():
        for width in sizes:
            height = round(width * sprite.shape[0] / sprite.shape[1])
            resized = cv2.resize(sprite, (width, height), interpolation=cv2.INTER_AREA)
            mask = (resized[:, :, 3] >= 220).astype(np.uint8)
            if kind == "awakening":
                mask[int(.47*height):, int(.25*width):int(.76*width)] = 0
            templates.append((label, resized[:, :, :3].copy(), mask))
    return templates


def element_color_space(rgb):
    """提高属性角标的色度权重，保留字形和明暗信息。

    < Last Update @ 2026-12-03 01:00:24 >

    CHANGELOG
        - 2026-12-03 为属性角标的局部比对和上方搜索共用色差距离。
    """
    pixels = np.asarray(rgb, dtype=np.float32)
    brightness = pixels.mean(axis=-1, keepdims=True)
    return 1.10 * pixels - .30 * brightness


@cache
def element_match_templates(catalog, sizes):
    """预计算属性模板的带权颜色空间。

    < Last Update @ 2026-12-03 01:00:24 >

    CHANGELOG
        - 2026-12-03 缓存各尺寸的属性色差模板。
    """
    return [(label, element_color_space(sprite), mask)
            for label, sprite, mask in marker_templates(catalog, "element", sizes)]


def rank(scores, threshold, margin, *, window=None):
    """返回可解释的观测以及经过门限检查的值。

    < Last Update @ 2026-11-27 19:44:32 >

    CHANGELOG
        - 2026-11-27 保留最佳候选和次优差以便排查歧义。
    """
    ordered = sorted(scores, key=lambda key: (-scores[key], key))
    best = ordered[0] if ordered else None
    score = scores[best] if ordered else 0.
    gap = score - scores[ordered[1]] if len(ordered) > 1 else score
    return {"value": best if score >= threshold and gap >= margin else None,
            "candidate": best, "score": score, "margin": gap, "window": window, "scores": scores}


def read_marker(tile, catalog, kind):
    """在左上固定区域比对属性及类型，觉醒位于共鸣上方。

    < Last Update @ 2026-12-03 01:00:24 >

    CHANGELOG
        - 2026-12-03 在同一匹配位置共同比较属性色差和字形。
        - 2026-11-29 觉醒分支使用原像素火苗定位。
        - 2026-11-29 与原画辅助复核共用类别角标门槛。
        - 2026-11-27 比对完整官方标记，同时保留颜色证据。
    """
    if kind == "awakening":
        return read_flame(tile, catalog)
    if kind == "element":
        patch = element_color_space(tile[:23, :23])
        templates = element_match_templates(catalog, (15, 16, 17, 18, 19))
        threshold, margin = .83, 0.
    else:
        patch = tile[15:40, :22]
        templates = marker_templates(catalog, kind, (14, 15, 16, 17))
        threshold, margin = TYPE_MARKER_MIN_SCORE, TYPE_MARKER_MIN_MARGIN
    scores = {}
    for label, sprite, mask in templates:
        if any(a < b for a, b in zip(patch.shape, sprite.shape)):
            continue
        distances = cv2.matchTemplate(patch, sprite, cv2.TM_SQDIFF, mask=mask)
        error = np.sqrt(max(0., float(distances.min())) / (3 * mask.sum()))
        scores[label] = max(scores.get(label, 0.), 1 - error / 255)
    return rank(scores, threshold, margin)


@cache
def digit_masks(catalog, kind, size, interpolation=cv2.INTER_LINEAR):
    """将各合法数值渲染到相同区间，保留宽高比作为独立证据。

    < Last Update @ 2026-11-29 12:08:02 >

    CHANGELOG
        - 2026-11-29 支持将 APK 字形按原笔画尺寸采样。
        - 2026-11-27 使用 APK 距离场字形，按完整数字比较。
    """
    return {int(value): (cv2.resize(mask, size, interpolation=interpolation), mask.shape[1]/mask.shape[0])
            for value, mask in catalog.digits[kind].items()}


def read_number(tile, catalog, kind="resonance", *, check_backdrop=True):
    """只在固定角标窗口读取数字，用底色检查角标存在。

    < Last Update @ 2026-12-01 19:42:56 >

    CHANGELOG
        - 2026-12-01 共鸣冲突时可比较弱底纹窗口的数字。
        - 2026-11-29 觉醒数字独立按原像素裁切。
        - 2026-11-27 右下共鸣优先，支持独立右上窗口；品级和面积不参与读数。
    """
    if kind == "awakening":
        return read_awakening_digit(tile, catalog)
    windows = ((45, 45, 64, 64), (45, 0, 64, 19))
    readings = []
    size = (24, 24)
    masks = digit_masks(catalog, kind, size)
    for left, top, right, bottom in windows:
        patch = tile[top:bottom, left:right]
        hsv = cv2.cvtColor(patch, cv2.COLOR_RGB2HSV)
        backdrop = float(((hsv[:, :, 0] >= 7) & (hsv[:, :, 0] <= 34) &
                          (hsv[:, :, 1] >= 55) & (hsv[:, :, 2] <= 156)).mean())
        scores = {}
        values = patch.astype(np.int16)
        low, high = values.min(axis=2), values.max(axis=2)
        eligible = not check_backdrop or backdrop >= .16
        for threshold in (168, 185, 202) if eligible else ():
            ink = ((low >= threshold) & (high-low <= 62)).astype(np.uint8)
            _, labels, stats, centers = cv2.connectedComponentsWithStats(ink)
            keep = [index for index, (x, y, width, height, area) in enumerate(stats) if index and area >= 3
                    and height >= 4 and centers[index, 1] >= ink.shape[0] * .22
                    and centers[index, 1] < ink.shape[0] * .85]
            mask = tight_mask(np.isin(labels, keep).astype(np.float32))
            if mask is None or not 6 <= mask.shape[0] <= 16 or not 3 <= mask.shape[1] <= 19:
                continue
            sample = cv2.resize(mask, size)
            aspect = mask.shape[1]/mask.shape[0]
            for value, (reference, ratio) in masks.items():
                overlap = 2 * np.minimum(sample, reference).sum() / (sample.sum() + reference.sum())
                score = float(overlap - .23 * abs(np.log(aspect / ratio)))
                scores[value] = max(scores.get(value, 0.), score)
        reading = rank(scores, .68, .032, window=[left, top, right, bottom])
        if (kind == "resonance" and reading["value"] is None and backdrop >= .30
                and reading["score"] >= .64 and reading["margin"] >= .075):
            reading["value"] = reading["candidate"]
        reading["backdrop_fraction"] = backdrop
        readings.append(reading)
        if check_backdrop and reading["value"] is not None:
            return reading
    return max(readings, key=lambda item: item["score"])


def read_flame(cell, catalog):
    """在末格原像素上同时核对火苗颜色与火舌明暗分布。

    < Last Update @ 2026-11-29 12:05:00 >

    CHANGELOG
        - 2026-11-29 按格宽缩放 APK 精灵；同一位置的颜色与图案须同时吻合。
    """
    h, w = cell.shape[:2]
    x0, y0, y1 = round(w*38/64), round(h*6/64), round(h*48/64)
    patch = cell[y0:y1, x0:]
    sizes = tuple(sorted({max(2, round(w*n/64)) for n in (15, 17, 19, 20.5, 22, 23.5)}))
    matches = {}
    for label, sprite, mask in marker_templates(catalog, "awakening", sizes):
        height, width = sprite.shape[:2]
        if height > patch.shape[0] or width > patch.shape[1] or mask.sum() < 3:
            continue
        distances = cv2.matchTemplate(patch, sprite, cv2.TM_SQDIFF, mask=mask)
        error, _, (x, y), _ = cv2.minMaxLoc(distances)
        color = 1 - np.sqrt(max(0., error) / (3 * mask.sum())) / 255
        if color < .78:
            continue
        # 去掉各色道的均值，平坦的同色装备花纹不能仅靠底色成为火苗。
        visible = mask.astype(bool)
        sample = patch[y:y+height, x:x+width][visible].astype(np.float32)
        reference = sprite[visible].astype(np.float32)
        sample -= sample.mean(axis=0)
        reference -= reference.mean(axis=0)
        energy = (sample*sample + reference*reference).sum()
        pattern = float(2 * (sample*reference).sum() / max(energy, 1.))
        if pattern < .47:
            continue
        score = float(color * pattern)
        if label not in matches or score > matches[label]["score"]:
            matches[label] = {"score": score, "color_score": float(color), "pattern_score": pattern,
                              "window": [x0+x, y0+y, x0+x+width, y0+y+height]}
    reading = rank({label: m["score"] for label, m in matches.items()}, 0., 0.)
    if reading["value"] is not None:
        reading.update(matches[reading["value"]])
    return reading


def read_awakening_digit(cell, catalog):
    """在原图窗口提取白色字形，仅缩放 APK 模板到笔画尺寸。

    < Last Update @ 2026-11-29 12:05:00 >

    CHANGELOG
        - 2026-11-29 对准火苗中心逐连通域比对，细数字与邻近特效分开取样。
    """
    h, w = cell.shape[:2]
    left, top, right, bottom = round(w*47/64), round(h*24/64), round(w*62/64), round(h*42/64)
    patch = cell[top:bottom, left:right].astype(np.int16)
    scores = {}
    if patch.size:
        low, high = patch.min(axis=2), patch.max(axis=2)
        for threshold in (168, 185, 202):
            ink = ((low >= threshold) & (high-low <= 62)).astype(np.uint8)
            _, labels, stats, centers = cv2.connectedComponentsWithStats(ink)
            for index, (x, y, width, height, _) in enumerate(stats[1:], 1):
                cx, cy = centers[index]
                if not (max(3, round(.08*h)) <= height <= .23*h and .24*ink.shape[1] <= cx <= .77*ink.shape[1]
                        and .20*ink.shape[0] <= cy <= .80*ink.shape[0]):
                    continue
                sample = (labels[y:y+height, x:x+width] == index).astype(np.float32)
                for value, (reference, ratio) in digit_masks(catalog, "awakening", (int(width), int(height)),
                                                            cv2.INTER_AREA).items():
                    overlap = 2 * np.minimum(sample, reference).sum() / (sample.sum() + reference.sum())
                    score = float(overlap - .23 * abs(np.log((width/height) / ratio)))
                    scores[value] = max(scores.get(value, 0.), score)
    return rank(scores, .68, .032, window=[left, top, right, bottom])


def read_awakening(cell, catalog):
    """读取共鸣格上的火苗与觉醒数字，弱证据保留未决。

    < Last Update @ 2026-11-29 12:08:02 >

    CHANGELOG
        - 2026-11-29 无火苗记为零，有火苗时独立报告数字读数。
        - 2026-11-27 APK 火苗检测也可用于常规装备。
    """
    flame = read_flame(cell, catalog)
    number = read_awakening_digit(cell, catalog) if flame["value"] is not None else None
    state = "absent" if number is None else "unknown" if number["value"] is None else "recognized"
    return {"level": 0 if number is None else number["value"], "status": state, "flame": flame, "number": number,
            "cell_size_px": [cell.shape[1], cell.shape[0]]}


def art_weight(alpha, key, first, last, cutoff):
    """屏蔽格边与固定角标，只比较 APK 主体像素。

    < Last Update @ 2026-11-29 01:03:27 >

    CHANGELOG
        - 2026-11-29 统一角标与格边遮罩。
    """
    weight = np.maximum(alpha - cutoff, 0.)
    weight[:5] = weight[-5:] = weight[:, :5] = weight[:, -5:] = 0.
    if key == first:
        weight[:39, :22] = 0.
    if key == last:
        weight[:, 43:] = 0.
    return weight


def artwork_agreement(tiles, artwork):
    """在整件共用的一处位移上计算主体颜色吻合的比例，保留逐格证据。

    < Last Update @ 2026-11-29 01:03:27 >

    CHANGELOG
        - 2026-11-29 用透明度加权的逐格吻合率保留特效遮挡以外的原画证据。
    """
    if not artwork:
        return None
    hits, masses = [], []
    first, last = min(tiles), max(tiles)
    for key, tile in tiles.items():
        reference, alpha = artwork[key]
        weight = art_weight(alpha, key, first, last, .50)[5:-5, 5:-5]
        mass = float(weight.sum())
        if mass < 12:
            continue
        reference = reference[5:-5, 5:-5]
        height, width = weight.shape
        shifts = []
        # 裁片缩放和取整可能相差两个像素，所有单元格保持相同位移。
        for y in range(3, 8):
            for x in range(3, 8):
                delta = reference - tile[y:y+height, x:x+width]
                squared = np.einsum("ijk,ijk->ij", delta, delta)
                shifts.append(weight[squared <= 3 * 25**2].sum())
        hits.append(shifts)
        masses.append(mass)
    if len(hits) < 2:
        return None
    matches = np.asarray(hits).sum(axis=0)
    shift = int(matches.argmax())
    return {"fraction": float(matches[shift] / sum(masses)),
            "cell_fractions": [float(row[shift] / mass) for row, mass in zip(hits, masses)],
            "offset": [shift // 5 - 2, shift % 5 - 2]}


def art_patch_errors(tile, reference, weight):
    """按同一组主体权重计算单格各位移的原画残差。

    < Last Update @ 2026-12-01 17:37:29 >

    CHANGELOG
        - 2026-12-01 为装备内定位和占格恢复复用单格匹配。
    """
    return cv2.matchTemplate(tile[3:-3, 3:-3].astype(np.float32), reference[5:-5, 5:-5],
                             cv2.TM_SQDIFF, mask=np.sqrt(weight[5:-5, 5:-5]))[::2, ::2] / 3


def art_cell_errors(tiles, artwork, *, keys=None):
    """计算每格各允许位移的原画残差，避开角标窗口和格边。

    < Last Update @ 2026-12-01 17:37:29 >

    CHANGELOG
        - 2026-12-01 复用单格模板残差计算。
        - 2026-12-01 支持按选定格比较，并保留整件首末角标遮罩。
        - 2026-11-29 整图误差与像素吻合率复用遮罩。
        - 2026-11-28 为整件和局部匹配共用相同取样位置及权重。
    """
    if not artwork:
        return []
    matches = []
    first, last = min(tiles), max(tiles)
    for key in tiles if keys is None else keys:
        tile = tiles[key]
        reference, alpha = artwork[key]
        weight = art_weight(alpha, key, first, last, .25)
        mass = weight.sum()
        if mass < 6:
            continue
        matches.append((art_patch_errors(tile, reference, weight), mass))
    return matches


def art_error(tiles, artwork):
    """以共同的小位移核验整件原画。

    < Last Update @ 2026-12-01 20:59:15 >

    CHANGELOG
        - 2026-12-01 复用整件逐格残差汇总。
        - 2026-11-28 按主体不透明度汇总逐格误差。
    """
    return combine_art_errors(art_cell_errors(tiles, artwork))


def combine_art_errors(matches):
    """以共同位移汇总一次或多次取样得到的逐格残差。

    < Last Update @ 2026-12-01 20:59:15 >

    CHANGELOG
        - 2026-12-01 合并同位移的暂存残差。
        - 2026-12-01 允许浮动装备重复投影共用逐格原画结果。
    """
    total = sum(mass for _, mass in matches)
    if total <= 6:
        return None
    errors = np.sum([errors for errors, _ in matches], axis=0, dtype=np.float64)
    return float(np.sqrt(max(0., errors.min()) / total))


def partial_art_errors(tiles, artwork):
    """返回同一位移下最清晰两格的原画误差。

    < Last Update @ 2026-11-28 22:44:00 >

    CHANGELOG
        - 2026-11-28 要求至少两格有同位移的原画证据。
    """
    matches = art_cell_errors(tiles, artwork)
    if len(matches) < 2:
        return None
    errors = np.stack([errors / mass for errors, mass in matches])
    best_two = np.partition(errors, 1, axis=0)[:2]
    offset = np.unravel_index(best_two[1].argmin(), best_two[1].shape)
    return tuple(float(np.sqrt(max(0., scores[offset]))) for scores in best_two)
