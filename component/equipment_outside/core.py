"""定位、投影并识别棋盘上方各自独立的装备。

< Last Update @ 2026-12-03 13:32:45 >

CHANGELOG
    - 2026-12-03 使用棋盘格距和角标内边距，按字段与轮廓确认上方装备。
    - 2026-12-01 双端确认、单格原画与同一裁片缓存减少重复匹配。
    - 2026-11-29 结合字形、圆边和整件证据裁决上方角标。
    - 2026-11-27 使用 APK 圆标、底板和逐格主图确定待摆放装备。
"""
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cache
from itertools import product
from math import isclose
from statistics import median

from time import perf_counter

import cv2
import numpy as np

from ..board_recognition import measure_quality, tile_image
from ..board_recognition.awakening_notice import BLOCKED
from ..common.catalog import GRADES
from ..common.evidence import element_color_space, read_awakening, read_marker, read_number
from ..common.geometry import pixel_box
from ..common.identity import finish_item, shape_fields
from ..equipment_identify.field_grouping import same_red_fields, single_cell_identity
from .anchors import peaks as response_peaks
from .geometry import anchor_cell, in_region, project_cells
from .lab import prepare_lab, unexplained_bases

COARSE_WIDTH = 48
MAX_ANCHORS = 72
BASE_OPTIONS = {
    "max_distance": 14., "border_span": (.20, .80), "inner_band": (.04, .13),
    "edge_offset_fraction": .035, "edge_samples": 24, "min_edge_contrast": 6.,
    "min_cell_support": .06, "mean_cell_support": .28, "min_edge_support": .20,
    "coverage_min_area_fraction": .25, "coverage_min_extent_fraction": .70,
    "coverage_max_extent_cells": 5.2, "coverage_unexplained_fraction": .65,
    "coverage_close_radius_fraction": .015, "coverage_extent_tolerance": .13,
    "coverage_min_mean_support": .45, "coverage_min_edge_support": .55,
}


@cache
def anchor_templates(catalog):
    """准备官方属性和共鸣底图，圆形共鸣模板避开中间数字。

    < Last Update @ 2026-11-27 19:44:32 >

    CHANGELOG
        - 2026-11-27 上方搜索使用两类官方圆标。
    """
    templates = []
    sources = [(label, sprite) for label, sprite in catalog.markers["element"].items()]
    sources += [(None, sprite) for sprite in catalog.badges]
    for label, sprite in sources:
        for width in ((11, 12, 13, 14) if label else (13, 14, 15)):
            height = max(4, round(width*sprite.shape[0]/sprite.shape[1]))
            rendered = cv2.resize(sprite, (width, height), interpolation=cv2.INTER_AREA)
            mask = rendered[:, :, 3] > 229
            if not label:
                yy, xx = np.ogrid[:height, :width]
                radius = ((yy+.5-height/2)/(height/2))**2 + ((xx+.5-width/2)/(width/2))**2
                mask &= (radius > .46) & (radius < 1.00)
            templates.append((label, rendered[:, :, :3].copy(), mask.astype(np.uint8)))
    return templates


@cache
def element_detail_template(catalog, label):
    """从 APK 圆标分离中心字形与有色外缘，保存各自的对比度。

    < Last Update @ 2026-11-29 11:13:00 >

    CHANGELOG
        - 2026-11-29 用字形对比度最高的色道保留深红等低亮度笔画。
    """
    sprite = cv2.resize(catalog.markers["element"][label], (24, 24), interpolation=cv2.INTER_AREA)
    yy, xx = np.ogrid[:24, :24]
    radius_sq = ((xx-11.5)/12)**2 + ((yy-11.5)/12)**2
    core = (radius_sq <= .48) & (sprite[:, :, 3] > 240)
    rim = (radius_sq >= .54) & (sprite[:, :, 3] > 200)
    channel = int(sprite[:, :, :3][core].std(axis=0).argmax())
    regions = []
    for mask in (core, rim):
        reference = sprite[:, :, channel][mask].astype(np.float32)
        reference -= reference.mean()
        regions.append((mask, reference, float(reference @ reference)))
    return channel, regions


def element_detail(image, bounds, catalog, label):
    """在同一个原图框内核对笔画与圆边的明暗分布。

    < Last Update @ 2026-11-29 11:13:00 >

    CHANGELOG
        - 2026-11-29 亮度偏移可容忍，缺笔画或对比度消失会降低得分。
    """
    l, t, r, b = pixel_box(bounds)
    channel, regions = element_detail_template(catalog, label)
    patch = cv2.resize(image[t:b, l:r, channel], (24, 24), interpolation=cv2.INTER_LINEAR)
    scores = []
    for mask, reference, energy in regions:
        sample = patch[mask].astype(np.float32)
        sample -= sample.mean()
        scores.append(float(2 * (sample @ reference) / (sample @ sample + energy + 1e-6)))
    return scores


def find_anchors(image, top, bottom, board, catalog):
    """在上方范围内发现圆标，以 NMS 合并同类的多尺度峰。

    < Last Update @ 2026-12-03 01:00:24 >

    CHANGELOG
        - 2026-12-03 上方属性角标搜索采用共用色差权重。
        - 2026-12-01 共享掩膜窗口能量，减少圆标模板计算。
        - 2026-11-29 颜色粗搜后在原图同框核对笔画和圆边。
        - 2026-11-27 属性圆标和共鸣底图分别产生候选。
    """
    factor = COARSE_WIDTH / board["cell_width"]
    roi = cv2.resize(image[top:bottom], None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
    roi_float = roi.astype(np.float32)
    search_pixels = {False: roi_float, True: element_color_space(roi_float)}
    energies = {kind: np.sum(values ** 2, axis=2) for kind, values in search_pixels.items()}
    window_energies = {}
    bright = (roi.min(axis=2) >= 162).astype(np.uint8)
    integral = cv2.integral(bright)
    proposals = []
    for label, sprite, mask in anchor_templates(catalog):
        is_element = label is not None
        mask_key = is_element, mask.shape, mask.tobytes()
        mask_float = mask.astype(np.float32)
        if mask_key not in window_energies:
            window_energies[mask_key] = cv2.matchTemplate(energies[is_element], mask_float, cv2.TM_CCORR)
        reference = (element_color_space(sprite) if is_element else sprite) * mask_float[:, :, None]
        correlation = cv2.matchTemplate(search_pixels[is_element], reference, cv2.TM_CCORR)
        distance = window_energies[mask_key] + np.sum(reference ** 2) - 2 * correlation
        response = 1 - np.sqrt(np.maximum(distance, 0) / (3 * mask.sum())) / 255
        height, width = sprite.shape[:2]
        if label is None:
            rows, cols = response.shape
            y0, y1 = height//4, (3*height)//4
            x0, x1 = width//5, (4*width)//5
            ink = (integral[y1:y1+rows, x1:x1+cols] - integral[y0:y0+rows, x1:x1+cols]
                   - integral[y1:y1+rows, x0:x0+cols] + integral[y0:y0+rows, x0:x0+cols])
            response[(ink < 3) | (ink > (x1-x0)*(y1-y0)*.8)] = -1
        peaks, _ = response_peaks(response, .845 if label else .887, 7, MAX_ANCHORS)
        for score, x, y in peaks:
            proposals.append({"kind": "element" if label else "resonance", "label": label, "score": score,
                              "bounds": [x/factor, top+y/factor, (x+width)/factor, top+(y+height)/factor]})
    anchors = []
    board_width, board_height = board["cell_width"], board["cell_height"]
    for proposal in sorted(proposals, key=lambda p: -p["score"]):
        left, y, right, end = proposal["bounds"]
        if any(other["kind"] == proposal["kind"] and abs(other["bounds"][0]-left) <= .17*board["cell_width"]
               and abs(other["bounds"][1]-y) <= .17*board["cell_height"] for other in anchors):
            continue
        x, y = (left, y) if proposal["kind"] == "element" else (right-board_width, end-board_height)
        seed = anchor_cell(x, y, board_width, board_height)
        if not in_region(seed, image.shape[1], bottom, top):
            continue
        tile = tile_image(image, seed)
        clear_element = False
        if proposal["kind"] == "element":
            glyph, rim = element_detail(image, proposal["bounds"], catalog, proposal["label"])
            if glyph < .22 or .7 * glyph + .3 * rim < .32:
                continue
            proposal.update(glyph_score=glyph, rim_score=rim)
            clear_element = glyph >= .55 and rim >= .35
        if not clear_element and max(measure_quality(tile, catalog).values()) < .19:
            continue
        if proposal["kind"] == "resonance" and read_number(tile, catalog)["value"] is None:
            continue
        anchors.append(proposal)
    return anchors[:MAX_ANCHORS], len(anchors) > MAX_ANCHORS


@cache
def local_marker_template(catalog, label, width, height):
    """为原像素定位准备属性精灵或去掉数字的共鸣圆边。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 共享盘内标定与盘外定位的同尺寸模板。
    """
    source = catalog.badges[0] if label is None else catalog.markers["element"][label]
    rgba = cv2.resize(source, (width, height), interpolation=cv2.INTER_AREA)
    mask = rgba[:, :, 3] > 229
    if label is None:
        y, x = np.ogrid[:height, :width]
        radius = ((x+.5-width/2)/(width/2))**2 + ((y+.5-height/2)/(height/2))**2
        mask &= (radius > .46) & (radius < 1.)
    return rgba[:, :, :3].copy(), mask.astype(np.uint8)


def locate_marker(image, marker, catalog, radius=None):
    """在粗搜窗口附近定位实际角标的原图边界。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 读取原图角标位置，保留棋盘格尺寸与间距。
    """
    left, top, right, bottom = marker["bounds"]
    width, height = round(right-left), round(bottom-top)
    if min(width, height) <= 0:
        return 0., marker
    rgb, mask = local_marker_template(catalog, marker["label"], width, height)
    mass = int(mask.sum())
    radius = radius or max(2, round(width*.20))
    x0, y0 = max(0, round(left)-radius), max(0, round(top)-radius)
    patch = image[y0:round(top)+height+radius, x0:round(left)+width+radius]
    if not mass or patch.shape[0] < height or patch.shape[1] < width:
        return 0., marker
    response = cv2.matchTemplate(patch, rgb, cv2.TM_SQDIFF, mask=mask)
    error, _, (dx, dy), _ = cv2.minMaxLoc(response)
    score = 1 - (max(0., error)/(3*mass))**.5/255
    return score, {**marker, "bounds": [x0+dx, y0+dy, x0+dx+width, y0+dy+height]}


def measure_offsets(image, board, items, catalog):
    """从盘内已知首末格反推同一截图的角标像素内边距。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 同属性优先，按同一种角标的中位偏移补足。
    """
    offsets = defaultdict(list)
    cell_width = board["cell_width"]
    for item in items:
        if item["equipment_id"] is None:
            continue
        cells = item["cell_geometry"]
        label = item["metadata"]["element"]
        for kind, label, cell, source, sizes in (
                ("element", label, cells[0], catalog.markers["element"][label], (11, 12, 13, 14)),
                ("resonance", None, cells[-1], catalog.badges[0], (13, 14, 15))):
            box = cell["bounds"]
            matches = []
            for size in sizes:
                width = round(size*cell_width/COARSE_WIDTH)
                height = round(width*source.shape[0]/source.shape[1])
                left, top = ((box["left"], box["top"]) if kind == "element"
                             else (box["right"]-width, box["bottom"]-height))
                marker = {"kind": kind, "label": label, "bounds": [left, top, left+width, top+height]}
                matches.append(locate_marker(image, marker, catalog, max(3, round(cell_width*.10))))
            score, marker = max(matches, key=lambda pair: pair[0])
            if score < .82:
                continue
            left, top, right, bottom = marker["bounds"]
            offset = ((left-box["left"], top-box["top"]) if kind == "element"
                      else (box["right"]-right, box["bottom"]-bottom))
            offsets[kind, label].append(offset)
            if label is not None:
                offsets[kind, None].append(offset)
    return {key: tuple(median(axis) for axis in zip(*pairs)) for key, pairs in offsets.items()}


def frame_inset(marker, offsets):
    """读取当前截图测得的偏移，缺少盘内参考时以格角作为初始值。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 只用偏移移动角标参考点。
    """
    kind = marker["kind"]
    return offsets.get((kind, marker["label"]), offsets.get((kind, None), (0., 0.)))


def scan_anchors(image, location, catalog, inside):
    """共享粗搜、原图精定位和盘内偏移，供识别与独立校核使用。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 只有存在上方角标时才进行盘内标定。
    """
    board = location["board"]
    height = image.shape[0]
    top = round(height*.10)
    bottom = min(round(height*.40), int(board["bounds"]["top"]))
    anchors, truncated = find_anchors(image, top, bottom, board, catalog)
    if not anchors:
        return top, bottom, [], truncated, {}
    if inside is None:
        from .. import equipment_identify

        inside = equipment_identify.identify(image, location, catalog)
    offsets = measure_offsets(image, board, inside["equipment"], catalog)
    refined = [locate_marker(image, marker, catalog)[1] for marker in anchors]
    return top, bottom, refined, truncated, offsets


@cache
def resonance_rings(catalog, widths):
    """按原图末格的尺寸绘制官方共鸣圆边，避开数字。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 将共鸣圆边的存在性与数字排序分开。
    """
    rings = []
    for source in catalog.badges:
        for width in widths:
            height = round(width * source.shape[0] / source.shape[1])
            if min(width, height) < 4:
                continue
            rgba = cv2.resize(source, (width, height), interpolation=cv2.INTER_AREA)
            y, x = np.ogrid[:height, :width]
            radius = ((x+.5-width/2)/(width/2))**2 + ((y+.5-height/2)/(height/2))**2
            mask = ((rgba[:, :, 3] > 229) & (radius > .46) & (radius < 1)).astype(np.float32)
            if mask.any():
                rings.append((rgba[:, :, :3].astype(np.float32), mask))
    return rings


@dataclass
class Sampling:
    """在同一张截图上复用同一像素裁片、角标和模板计算。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-01 复用同一截图中相同坐标的采样。
        - 2026-12-01 按原始像素范围缓存三种尺度和两端角标共用的证据。
    """

    image: np.ndarray
    catalog: object
    offsets: dict = field(default_factory=dict)
    tiles: dict = field(default_factory=dict)
    markers: dict = field(default_factory=dict)
    digit_scores: dict = field(default_factory=dict)
    rings: dict = field(default_factory=dict)
    local_rings: dict = field(default_factory=dict)
    outlines: dict = field(default_factory=dict)

    def tile(self, cell):
        """取得格像素与底色。

        < Last Update @ 2026-12-01 20:59:15 >

        CHANGELOG
            - 2026-12-01 共用像素裁片和底色支持度。
        """
        bounds = pixel_box(cell["bounds"])
        if bounds not in self.tiles:
            pixels = tile_image(self.image, cell)
            self.tiles[bounds] = pixels, measure_quality(pixels, self.catalog)
        return self.tiles[bounds]

    def marker(self, cell, kind):
        """取得固定窗口的角标读数。

        < Last Update @ 2026-12-03 01:34:00 >

        CHANGELOG
            - 2026-12-03 复读数字时只裁取原图像素。
            - 2026-12-01 缓存同一裁片的角标读数。
        """
        key = kind, pixel_box(cell["bounds"])
        if key not in self.markers:
            pixels = self.tiles[key[1]][0] if key[1] in self.tiles else tile_image(self.image, cell)
            reader = read_number if kind == "resonance" else read_marker
            self.markers[key] = reader(pixels, self.catalog, kind)
        return self.markers[key]

    def resonance_present(self, cell):
        """在预期末格右下角寻找有底色的数字或匹配原像素圆边。

        < Last Update @ 2026-12-03 01:34:00 >

        CHANGELOG
            - 2026-12-03 弱数字读数须由圆边模板战胜同位置均匀背景来补证。
        """
        bounds = cell["bounds"]
        key = tuple(bounds[side] for side in ("left", "top", "right", "bottom"))
        if key not in self.rings:
            reading = self.marker(cell, "resonance")
            self.rings[key] = (reading["value"] is not None and reading["window"][1] != 0
                               or self.has_resonance_ring(bounds))
        return self.rings[key]

    def has_resonance_ring(self, bounds):
        """比较右下局部的圆边模型与同一位置的纯色背景模型。

        < Last Update @ 2026-12-03 01:34:00 >

        CHANGELOG
            - 2026-12-03 在原始像素上复核共鸣底图。
        """
        right, bottom = bounds["right"], bounds["bottom"]
        width, height = right - bounds["left"], bottom - bounds["top"]
        patch = self.image[max(0, round(bottom-.48*height)):round(bottom+.08*height),
                           max(0, round(right-.48*width)):round(right+.08*width)].astype(np.float32)
        energy = np.sum(patch**2, axis=2)
        sizes = tuple(sorted({round(size*width/COARSE_WIDTH) for size in (12, 13, 14, 15)}))
        for sprite, mask in resonance_rings(self.catalog, sizes):
            if any(a < b for a, b in zip(patch.shape[:2], mask.shape)):
                continue
            sums = [cv2.matchTemplate(channel, mask, cv2.TM_CCORR) for channel in cv2.split(patch)]
            flat_error = cv2.matchTemplate(energy, mask, cv2.TM_CCORR) - sum(s*s for s in sums)/mask.sum()
            ring_error = cv2.matchTemplate(patch, sprite, cv2.TM_SQDIFF, mask=mask)
            if np.any(flat_error > np.maximum(ring_error, 0.)):
                return True
        return False

    def local_ring(self, cell):
        """检查最邻近角标位置的原图圆边。

        < Last Update @ 2026-12-03 01:34:00 >

        CHANGELOG
            - 2026-12-03 仅在圆边贴合末格时按邻近窗口尝试其他数字。
        """
        box = cell["bounds"]
        key = tuple(box.values())
        if key not in self.local_rings:
            self.local_rings[key] = self.match_local_ring(box)
        return self.local_rings[key]

    def match_local_ring(self, box):
        """比较局部共鸣圆边与均匀底色。

        < Last Update @ 2026-12-03 01:34:00 >

        CHANGELOG
            - 2026-12-03 数字笔画不参与圆边存在性检查。
        """
        cell_width = box["right"]-box["left"]
        right, bottom = box["right"], box["bottom"]
        source = self.catalog.badges[0]
        for size in (13, 14, 15):
            width = round(size*cell_width/COARSE_WIDTH)
            height = round(width*source.shape[0]/source.shape[1])
            if min(width, height) < 4:
                continue
            seed = {"label": None, "bounds": (right-width, bottom-height, right, bottom)}
            score, marker = locate_marker(self.image, seed, self.catalog)
            l, t, r, b = marker["bounds"]
            patch = self.image[round(t):round(b), round(l):round(r)]
            if patch.shape[:2] != (height, width):
                continue
            _, mask = local_marker_template(self.catalog, None, width, height)
            if mask.any():
                pixels = patch[mask != 0].astype(np.float32)
                flat_score = 1 - np.sqrt(np.mean((pixels-pixels.mean(axis=0))**2))/255
                if score > flat_score:
                    return True
        return False

    def resonance_scores(self, cell):
        """在末格右下的小范围复读数字，保留各数值最佳得分。

        < Last Update @ 2026-12-03 01:34:00 >

        CHANGELOG
            - 2026-12-03 复读只调整数字窗口，装备投影坐标保持固定。
        """
        bounds = cell["bounds"]
        key = tuple(bounds.values())
        if key not in self.digit_scores:
            width, height = bounds["right"]-bounds["left"], bounds["bottom"]-bounds["top"]
            scores = {}
            for dx, dy in product((0., -.03, .03, -.06, .06), repeat=2):
                box = {side: value + (dx*width if side in ("left", "right") else dy*height)
                       for side, value in bounds.items()}
                shifted = {"bounds": box}
                if not in_region(shifted, self.image.shape[1], self.image.shape[0]):
                    continue
                reading = self.marker(shifted, "resonance")
                if reading["window"][1] == 45:
                    for number, score in reading["scores"].items():
                        scores[number] = max(scores.get(number, 0.), score)
            self.digit_scores[key] = scores
        return self.digit_scores[key]

    def outline(self, cells, grade):
        """判断品阶底色的过渡是否集中在投影外沿。

        < Last Update @ 2026-12-03 01:34:00 >

        CHANGELOG
            - 2026-12-03 缓存用于校核和排序的轮廓证据。
        """
        sides = ("left", "top", "right", "bottom")
        key = grade, tuple((cell["row"], cell["col"], *(cell["bounds"][side] for side in sides)) for cell in cells)
        if key not in self.outlines:
            self.outlines[key] = measure_outline(self.image, cells, self.catalog.backgrounds[grade])
        return self.outlines[key]

    def outline_supported(self, cells, grade):
        """比较投影外沿和内缘的底色过渡。

        < Last Update @ 2026-12-03 01:34:00 >

        CHANGELOG
            - 2026-12-03 保留同位置外沿的自洽检查。
        """
        boundary, interior, _ = self.outline(cells, grade)
        return boundary > max(0., interior)


def measure_outline(image, cells, background):
    """比较投影外沿与格内的颜色过渡，跳过装备内部格缝和圆角。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 装备外沿应比相邻内缘更能解释品阶色的出现。
    """
    reference = np.median(background[12:52, 14:50], axis=(0, 1))
    occupied = {(cell["row"], cell["col"]) for cell in cells}
    tangent = np.linspace(.20, .80, 24)
    bands = np.array([-.06, .06, .18])
    transitions, contrasts = [], []
    for cell in cells:
        box = cell["bounds"]
        width, height = box["right"] - box["left"], box["bottom"] - box["top"]
        for dr, dc, side in ((0, -1, "left"), (0, 1, "right"), (-1, 0, "top"), (1, 0, "bottom")):
            if (cell["row"]+dr, cell["col"]+dc) in occupied:
                continue
            direction = -1 if dr > 0 or dc > 0 else 1
            if dc:
                y = np.rint(box["top"] + tangent*height).astype(int)
                x = np.rint(box[side] + bands*direction*width).astype(int)
                if x.min() < 0 or x.max() >= image.shape[1]:
                    continue
                samples = image[y[None, :], x[:, None]]
            else:
                x = np.rint(box["left"] + tangent*width).astype(int)
                y = np.rint(box[side] + bands*direction*height).astype(int)
                if y.min() < 0 or y.max() >= image.shape[0]:
                    continue
                samples = image[y[:, None], x[None, :]]
            distances = np.linalg.norm(samples - reference, axis=2)
            transitions.append(np.median(-np.diff(distances, axis=0), axis=1))
            contrast = np.linalg.norm(samples[0].astype(np.float32)-samples[1], axis=1)
            contrasts.append(np.mean(contrast > 15))
    if not transitions:
        return 0., 0., 0.
    boundary, interior = np.mean(transitions, axis=0)
    return boundary, interior, float(np.mean(contrasts))


@dataclass
class Projection:
    """保存角标投影到原图后的占格与字段证据。

    < Last Update @ 2026-12-01 20:59:15 >

    CHANGELOG
        - 2026-12-01 保存原画验收前的投影及字段证据。
        - 2026-12-01 在取用装备原画之前保留投影。
    """

    marker: dict
    cells: list
    tiles: dict
    qualities: dict
    quality: float
    fields: tuple
    suitable: list
    reading: dict


def anchor_projections(image, marker, location, search_top, search_bottom, catalog, sampling, *, review=False):
    """投影目录格形并读取字段，为后续裁决准备证据。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 固定使用盘内格距，保留同一角标窗口里的相容字段。
        - 2026-12-01 分离字段投影和原图模板验收。
        - 2026-12-01 推迟装备原画请求至投影筛选后。
    """
    board = location["board"]
    left, top, right, bottom = marker["bounds"]
    element_anchor = marker["kind"] == "element"
    # 首格可能被原画遮住，强角标重试时品级由整件装备判断。
    use_group_grade = (review and element_anchor
                       and marker["glyph_score"] >= .55 and marker["rim_score"] >= .35)
    dx, dy = frame_inset(marker, sampling.offsets)
    if element_anchor:
        left, top = left-dx, top-dy
    else:
        right, bottom = right+dx, bottom+dy
    width, height = board["cell_width"], board["cell_height"]
    x, y = (left, top) if element_anchor else (right-width, bottom-height)
    seed = anchor_cell(x, y, width, height)
    if not in_region(seed, image.shape[1], search_bottom, search_top):
        return
    _, quality = sampling.tile(seed)
    if not use_group_grade and max(quality.values()) < .24:
        return
    if element_anchor:
        reading = sampling.marker(seed, "element")
        if not reading["scores"]:
            return
    else:
        reading = sampling.marker(seed, "resonance")
        if not reading["scores"] or reading["window"][1] == 0:
            return

    for shape, identifiers in catalog.shapes.items():
        suitable = [identifier for identifier in identifiers if
                    (use_group_grade or quality[GRADES[catalog.entries[identifier][1]["grade"]-1]] >= .15) and (
                        catalog.entries[identifier][0]["element"] in reading["scores"] if element_anchor
                        else catalog.entries[identifier][1]["resonance"] in reading["scores"])]
        if not suitable:
            continue
        gap_x = board["gap_width_x"]
        gap_y = board["gap_width_y"]
        anchor = seed
        if not element_anchor:
            first, last = shape[0], shape[-1]
            anchor = anchor_cell(x-(last[1]-first[1])*(width+gap_x),
                                          y-(last[0]-first[0])*(height+gap_y), width, height)
        cells = project_cells(shape, anchor, gap_x, gap_y)
        if not all(in_region(cell, image.shape[1], search_bottom, search_top) for cell in cells):
            continue
        tiles, qualities = {}, {}
        for cell in cells:
            key = (cell["row"], cell["col"])
            tiles[key], qualities[key] = sampling.tile(cell)
        if not use_group_grade and min(max(scores.values()) for scores in qualities.values()) < .10:
            continue
        group_quality = max(sum(scores[grade] for scores in qualities.values())/len(cells) for grade in GRADES)
        if group_quality < .28:
            continue
        first_key, last_key = min(tiles), max(tiles)
        first_cell, last_cell = cells[0], cells[-1]
        cache_for_shape = {}
        for kind, key, cell in (("element", first_key, first_cell), ("type", first_key, first_cell),
                                ("resonance", last_key, last_cell)):
            if kind == "type" and len(cells) == 1:
                continue
            cache_for_shape[key, kind] = sampling.marker(cell, kind)
        fields = shape_fields(tiles, qualities, catalog, cache_for_shape)
        yield Projection(marker, cells, tiles, qualities, group_quality, fields, suitable, reading)


def ranked_fields(proposal, sampling):
    """按角标相似度、品阶和外沿联合排序目录候选。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 共鸣只在末格右下复读，目录约束和外沿参与排序。
    """
    _, observed, quality, _, candidates = proposal.fields
    if not observed["element"]["scores"] or not has_visible_centers(proposal.tiles):
        return []
    last = proposal.cells[-1]
    if not sampling.resonance_present(last):
        return []
    number_scores = sampling.resonance_scores(last)
    direct = observed["resonance"]
    if not number_scores and direct["window"][1] == 45:
        number_scores = direct["scores"]
    ring = sampling.local_ring(last)
    ranked = []
    for identifier, candidate in candidates.items():
        family, grade = sampling.catalog.entries[identifier]
        label, resonance = family["element"], grade["resonance"]
        if label not in observed["element"]["scores"] or resonance not in number_scores:
            continue
        if not ring and (direct["window"][1] != 45 or direct["candidate"] != resonance):
            continue
        color = GRADES[grade["grade"]-1]
        if candidate["quality_support"] <= 0 or not sampling.outline_supported(proposal.cells, color):
            continue
        boundary, _, contrast = sampling.outline(proposal.cells, color)
        score = (quality[color] + 2*number_scores[resonance]
                 - 3*marker_loss(observed["element"], (label,))
                 - 2*marker_loss(observed.get("type", {}), family["types"])
                 + boundary/255 + .15*contrast)
        marker = proposal.marker
        if marker["kind"] == "element" and marker["label"] == label:
            score += .16*marker["score"]
        ranked.append((score, identifier))
    return sorted(ranked, reverse=True)


def marker_loss(reading, values):
    """计算相容标签与同一窗口最高标签的得分差。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 分差用于候选排序。
    """
    scores = reading.get("scores", {})
    return max(scores.values(), default=0.) - max((scores.get(value, 0.) for value in values), default=0.)


def resolve_projection(proposal, sampling, identifiers, score, endpoints):
    """确认投影的装备 ID，只有同字段红装进行单格原画区分。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 字段直认和原画确认共用输出契约。
    """
    catalog = sampling.catalog
    shape, observed, quality, _, candidates = proposal.fields
    identifier = identifiers[0]
    art_cells, errors = [], {}
    method = "outside_fields"
    if len(identifiers) > 1:
        local = dict(zip(shape, proposal.tiles.values(), strict=True))
        match = single_cell_identity(local, catalog, identifiers)
        if match is None:
            return None
        identifier, local_cells, errors = match
        art_cells = [[row+1, col+1] for row, col in local_cells]
        method = "outside_single_cell_art"
    color = GRADES[catalog.entries[identifier][1]["grade"]-1]
    if not sampling.outline_supported(proposal.cells, color):
        return None

    # 将排序确定的目录字段与最佳独立读数一并保留。
    family, grade = catalog.entries[identifier]
    values = {"element": family["element"], "resonance": grade["resonance"]}
    if "type" in observed:
        type_scores = observed["type"]["scores"]
        values["type"] = max(family["types"], key=lambda label: type_scores.get(label, 0.))
    readings = {kind: {**reading, "value": values[kind], "independent_value": reading["value"]}
                for kind, reading in observed.items()}
    evidence = {
        "equipment_id": identifier, "shape": [list(cell) for cell in shape], "group_supported": True,
        "observed": readings, "evidence_score": score, "quality_scores": quality,
        "identity_method": method, "compatible_ids": identifiers,
        "candidates": [{**candidates[candidate], "art_rmse": errors.get(candidate)}
                       for candidate in identifiers],
        "candidate_count": len(candidates), "reasons": [], "art_cells": art_cells,
        "anchor_evidence": endpoints, "projected_from": proposal.marker,
    }
    return score, evidence, proposal.cells, proposal.tiles


def match_projection(proposal, sampling, review_shapes=None):
    """为弱读数投影按联合证据恢复候选。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 排序恢复候选与首轮候选统一裁决占格冲突。
    """
    if ranked := ranked_fields(proposal, sampling):
        score, identifier = ranked[0]
        identifiers = [identifier]
        identifiers += [other for _, other in ranked[1:] if same_red_fields(sampling.catalog, identifier, other)]
        return resolve_projection(proposal, sampling, identifiers, score+.12*proposal.quality, [])
    _, observed, quality, structural, _ = proposal.fields
    if (review_shapes is not None and not has_visible_centers(proposal.tiles)
            and proposal.reading["value"] == proposal.marker["label"]
            and observed["resonance"]["value"] is not None
            and sampling.resonance_present(proposal.cells[-1])
            and has_review_outline(proposal, sampling, quality, structural)):
        review_shapes.append(proposal.cells)
    return None


def has_review_outline(proposal, sampling, quality, identifiers):
    """仅将仍有相容底色和外沿支持的未确认投影列为待复核。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 背景杂色形成的投影不触发待复核。
    """
    grades = {GRADES[sampling.catalog.entries[i][1]["grade"] - 1]
              for i in identifiers if i in proposal.suitable}
    return any(quality[grade] >= .40 and sampling.outline_supported(proposal.cells, grade) for grade in grades)


def marker_offset(marker, cell, offsets):
    """度量实际圆标与投影格相应角的偏移。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 扣除盘内校准的相同圆标像素偏移。
        - 2026-12-01 比较首末角标与浮动投影的距离。
    """
    left, top, right, bottom = marker["bounds"]
    bounds = cell["bounds"]
    dx, dy = frame_inset(marker, offsets)
    if marker["kind"] == "element":
        dx, dy = left-dx-bounds["left"], top-dy-bounds["top"]
    else:
        dx, dy = right+dx-bounds["right"], bottom+dy-bounds["bottom"]
    return max(abs(dx) / (bounds["right"] - bounds["left"]),
               abs(dy) / (bounds["bottom"] - bounds["top"]))


def has_visible_centers(tiles):
    """排除被整块纯色覆盖、只能看见外框和角标的投影。

    < Last Update @ 2026-12-01 20:59:15 >

    CHANGELOG
        - 2026-12-01 用格内主体检查覆盖情况。
    """
    return all(np.ptp(tile[24:40, 24:40], axis=(0, 1)).any() for tile in tiles.values())


def anchored_fields(proposal, anchors, sampling):
    """按角标和同品阶底色筛出具有完整字段的候选。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 按校准后的首末格位置比较独立角标。
        - 2026-12-01 核对首末角标与同品阶底色。
        - 2026-12-01 以两端角标与同品阶底色确认投影。
    """
    _, observed, quality, structural, _ = proposal.fields
    if not structural or any(reading["value"] is None for reading in observed.values()) or not has_visible_centers(proposal.tiles):
        return None
    if observed["resonance"]["window"][1] == 0:
        return None
    catalog = sampling.catalog
    element = observed["element"]["value"]
    endpoints = []
    displacement = 0.
    for kind, cell in (("element", proposal.cells[0]), ("resonance", proposal.cells[-1])):
        compatible = [m for m in anchors if m["kind"] == kind and (kind != "element" or m["label"] == element)]
        if not compatible:
            continue
        marker = min(compatible, key=lambda m: marker_offset(m, cell, sampling.offsets))
        offset = marker_offset(marker, cell, sampling.offsets)
        if offset > .17:
            continue
        displacement += offset
        endpoints.append(marker)

    if not endpoints:
        return None
    grades = {catalog.entries[i][1]["grade"] for i in structural}
    if len(grades) != 1:
        return None
    grade = GRADES[next(iter(grades)) - 1]
    if quality[grade] < .40 or any(scores[grade] < .15 for scores in proposal.qualities.values()):
        return None
    score = sum(reading["score"] for reading in observed.values()) / len(observed) + quality[grade] - displacement
    return score, endpoints


def same_projection(a, b):
    """识别来自不同角标或尺度的同一装备投影。

    < Last Update @ 2026-12-01 20:59:15 >

    CHANGELOG
        - 2026-12-01 以实际像素位置识别尺度和角标重复。
    """
    shape_a, _, _, ids_a, _ = a.fields
    shape_b, _, _, ids_b, _ = b.fields
    return shape_a == shape_b and ids_a == ids_b and all(
        abs(x["bounds"]["left"] - y["bounds"]["left"]) <= .17 * x["width"]
        and abs(x["bounds"]["top"] - y["bounds"]["top"]) <= .17 * x["height"]
        for x, y in zip(a.cells, b.cells, strict=True))


def overlaps_projection(a, b):
    """按实际占格判断两种投影是否竞争。

    < Last Update @ 2026-12-01 20:59:15 >

    CHANGELOG
        - 2026-12-01 核对真实占格竞争。
    """
    return any(overlap(x["bounds"], y["bounds"]) for x in a.cells for y in b.cells)


def confirm_field_projections(projected, anchors, sampling):
    """用两端角标和外沿优先确认字段自洽的投影。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 单端投影用真实共鸣圆标与外沿补证，独有字段无需原画。
    """
    catalog, image = sampling.catalog, sampling.image
    ranked = []
    for projection in projected:
        support = anchored_fields(projection, anchors, sampling)
        if support is None or not sampling.resonance_present(projection.cells[-1]):
            continue
        identifiers = projection.fields[3]
        first = identifiers[0]
        color = GRADES[catalog.entries[first][1]["grade"]-1]
        if (any(not same_red_fields(catalog, first, other) for other in identifiers[1:])
                or not sampling.outline_supported(projection.cells, color)):
            continue
        score, endpoints = support
        ranked.append((score, projection, endpoints))
    selected = []
    for score, projection, endpoints in sorted(ranked, key=lambda row: (-len(row[2]), -row[0])):
        if not unclaimed(projection.cells, selected):
            continue
        if any(overlaps_projection(projection, other) and not same_projection(projection, other)
               for _, other, landmarks in ranked if other is not projection and len(landmarks) >= len(endpoints)):
            continue
        match = resolve_projection(projection, sampling, projection.fields[3], score, endpoints)
        if match is None:
            continue
        identifier = match[1]["equipment_id"]
        if catalog.entries[identifier][0]["kind"] == "red":
            left, top, right, bottom = pixel_box(projection.cells[-1]["bounds"])
            if read_awakening(image[top:bottom, left:right], catalog)["status"] == "unknown":
                continue
        selected.append(match)
    return selected


def verify_projection(item, catalog, board, sampling=None, anchors=(), top=0, bottom=0):
    """重建角标投影与选中装备的字段、外沿、原画和觉醒证据。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 验证棋盘格距并独立复算直认或红装单格证据。
    """
    identifier = item["equipment_id"]
    identifiers = item.get("compatible_ids", ())
    cells = item["cell_geometry"]
    if (identifier not in catalog.entries or identifier not in identifiers or not cells
            or any(other not in catalog.entries or not same_red_fields(catalog, identifier, other)
                   for other in identifiers if other != identifier)):
        return False
    first = cells[0]
    for cell in cells:
        box = cell["bounds"]
        expected = (board["cell_width"], board["cell_height"], (cell["col"]-first["col"])*board["pitch_x"],
                    (cell["row"]-first["row"])*board["pitch_y"])
        actual = (box["right"]-box["left"], box["bottom"]-box["top"],
                  box["left"]-first["bounds"]["left"], box["top"]-first["bounds"]["top"])
        if not all(isclose(a, e, abs_tol=1e-6) for a, e in zip(actual, expected)):
            return False
    method = item["identity_method"]
    art_cells = item.get("art_cells", ())
    if len(identifiers) == 1:
        if method != "outside_fields" or art_cells:
            return False
    elif method != "outside_single_cell_art" or not art_cells or any(cell not in item["cells"] for cell in art_cells):
        return False
    family, grade = catalog.entries[identifier]
    observed = item["observed"]
    if (observed["element"]["value"] != family["element"] or observed["resonance"]["value"] != grade["resonance"]
            or (len(cells) > 1 and observed.get("type", {}).get("value") not in family["types"])):
        return False
    marker = item.get("projected_from")
    if sampling is None:
        return bool(marker) and (not art_cells or any(c["equipment_id"] == identifier and c["art_rmse"] is not None
                                                      for c in item["candidates"]))
    if marker not in anchors or not sampling.resonance_present(cells[-1]):
        return False
    location = {"board": board}
    shape = tuple(map(tuple, item["shape"]))
    for review in (False, True):
        for projection in anchor_projections(sampling.image, marker, location, top, bottom, catalog, sampling,
                                             review=review):
            if projection.fields[0] != shape or [cell["bounds"] for cell in projection.cells] != [
                    cell["bounds"] for cell in cells]:
                continue
            if item["anchor_evidence"]:
                support = anchored_fields(projection, anchors, sampling)
                if support is None or support[1] != item["anchor_evidence"] or projection.fields[3] != identifiers:
                    continue
                match = resolve_projection(projection, sampling, identifiers, *support)
            else:
                match = match_projection(projection, sampling)
            if match is not None:
                verified = finish_item(match[1], item["instance_id"], projection.cells, sampling.image, catalog)
                if projection_evidence_matches(verified, item):
                    return True
    return False


def projection_evidence_matches(verified, item):
    """核对独立恢复的身份、首末字段与觉醒，兼容 JSON 的对象键表示。

    < Last Update @ 2026-12-03 01:38:00 >

    CHANGELOG
        - 2026-12-03 校核持久化结果时比较可复算的读数及原画格。
    """
    if any(verified[key] != item[key] for key in ("equipment_id", "compatible_ids", "art_cells", "identity_method")):
        return False
    observed = item["observed"]
    return (all(confirmed[key] == observed.get(kind, {}).get(key)
                for kind, confirmed in verified["observed"].items()
                for key in ("value", "candidate", "independent_value"))
            and all(verified["awakening"][key] == item["awakening"].get(key) for key in ("level", "status")))


def unverified_items(items, image, location, inside, catalog):
    """按截图重建标定后，返回未通过上方独立校核的实例。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 每张截图只为上方校核粗搜和标定一次。
    """
    if not items:
        return []
    board = location["board"]
    if image is None:
        return [item["instance_id"] for item in items if not verify_projection(item, catalog, board)]
    top, bottom, anchors, _, offsets = scan_anchors(image, location, catalog, inside)
    sampling = Sampling(image, catalog, offsets=offsets)
    return [item["instance_id"] for item in items
            if not verify_projection(item, catalog, board, sampling, anchors, top, bottom)]


def overlap(a, b):
    """按实际单元格判断候选竞争，允许凹形占格的空洞相邻。

    < Last Update @ 2026-11-27 19:44:32 >

    CHANGELOG
        - 2026-11-27 以较小格面积的三分之一为冲突门限。
    """
    common = max(0., min(a["right"], b["right"])-max(a["left"], b["left"])) * max(
        0., min(a["bottom"], b["bottom"])-max(a["top"], b["top"]))
    return common > .15 * min((bound["right"]-bound["left"])*(bound["bottom"]-bound["top"]) for bound in (a,b))


def remaining_bases(image, top, bottom, board, cells, catalog):
    """在降采样后的上方区域检查未被装备覆盖的规则底板。

    < Last Update @ 2026-11-27 19:44:32 >

    CHANGELOG
        - 2026-11-27 以官方底板颜色为参照，返回原图坐标。
    """
    factor = COARSE_WIDTH / board["cell_width"]
    roi = cv2.resize(image[top:bottom], None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
    references = {grade: np.median(sprite[12:52, 14:50], axis=(0, 1))
                  for grade, sprite in catalog.backgrounds.items()}
    options = {**BASE_OPTIONS, "reference_rgb": references}
    lab, distances = prepare_lab(roi, options)
    local = [{"bounds": {key: (value-(top if key in ("top", "bottom") else 0))*factor
                         for key, value in cell["bounds"].items()}} for cell in cells]
    found = unexplained_bases(local, lab, distances, COARSE_WIDTH, board["cell_height"]*factor, options)
    for candidate in found:
        left, y, right, end = candidate["source_pixels"]
        candidate["source_pixels"] = [round(left/factor), top+round(y/factor), round(right/factor), top+round(end/factor)]
    return found


def select(proposals, selected):
    """保留尚未占用的分组，分数较高的候选优先。

    < Last Update @ 2026-11-29 11:16:17 >

    CHANGELOG
        - 2026-11-29 使用统一的格形占用检查。
        - 2026-11-27 局部重试沿用第一轮占格。
    """
    for score, evidence, cells, tiles in sorted(proposals, key=lambda p: -p[0]):
        if not unclaimed(cells, selected):
            continue
        selected.append((score, evidence, cells, tiles))


def unclaimed(cells, selected):
    """检查整组投影是否仍有独立的摆放空间。

    < Last Update @ 2026-11-29 11:13:00 >

    CHANGELOG
        - 2026-11-29 待复核投影和已确认候选共用占格冲突检查。
    """
    return not any(overlap(cell["bounds"], other["bounds"]) for cell in cells
                   for _, _, group, _ in selected for other in group)


def identify(image, location, catalog, inside=None):
    """识别上方独立装备，输出未解释强角标。

    < Last Update @ 2026-12-03 13:32:45 >

    CHANGELOG
        - 2026-12-03 沿用棋盘对可觉醒提示遮挡的中止判定。
        - 2026-12-03 正式接入固定格距、盘内标定与同字段红装单格区分。
        - 2026-12-03 直认和原画复核共用末格角标与外沿证据。
        - 2026-12-01 先投影与去重，再依据可用证据确认。
        - 2026-11-30 记录角标检索、格形匹配、补检与结果整理耗时。
        - 2026-11-29 待摆放装备从原始截图的投影末格读取觉醒。
        - 2026-11-29 缺乏相容装备证据的局部响应直接舍弃。
        - 2026-11-27 支持空区域、已确认结果及证据不足的区域。
    """
    if (location.get("awakening_notice") or {}).get("blocked_cells"):
        return {"status": "not_run", "equipment": [], "reasons": [BLOCKED]}
    if not location["board"]:
        return {"status": "not_run", "equipment": [], "reasons": ["NO_BOARD_GEOMETRY"]}
    start = perf_counter()
    width = image.shape[1]
    board = location["board"]
    top, bottom, anchors, truncated, offsets = scan_anchors(image, location, catalog, inside)
    anchored = perf_counter()
    sampling = Sampling(image, catalog, offsets=offsets)
    projected = [p for marker in anchors for p in anchor_projections(image, marker, location, top, bottom, catalog, sampling)]
    projected_at = perf_counter()
    selected = confirm_field_projections(projected, anchors, sampling)
    proposals = [candidate for p in projected if unclaimed(p.cells, selected)
                 and (candidate := match_projection(p, sampling)) is not None]
    matched = perf_counter()
    recovered, pending = [], []
    for marker in anchors:
        if marker["kind"] != "element":
            continue
        left, y = marker["bounds"][:2]
        seed = anchor_cell(left, y, board["cell_width"], board["cell_height"])
        if not unclaimed([seed], selected):
            continue
        review_shapes = []
        for projection in anchor_projections(image, marker, location, top, bottom, catalog, sampling, review=True):
            if not unclaimed(projection.cells, selected):
                continue
            candidate = match_projection(projection, sampling, review_shapes=review_shapes)
            if candidate is not None:
                recovered.append(candidate)
        if review_shapes:
            pending.append((marker, review_shapes))
    confirmed_count = len(selected)
    select([*proposals, *recovered], selected)
    unexplained = [marker for marker, shapes in pending if any(unclaimed(cells, selected) for cells in shapes)]
    recovered_at = perf_counter()
    selected.sort(key=lambda p: (p[2][0]["bounds"]["top"], p[2][0]["bounds"]["left"]))
    equipment = [finish_item(evidence, f"O{index:03}", cells, image, catalog)
                 for index, (_, evidence, cells, _) in enumerate(selected, 1)]
    reasons = sorted({reason for item in equipment for reason in item["reasons"]})
    if unexplained:
        reasons.append("UNEXPLAINED_OUTSIDE_ANCHOR")
    bases = remaining_bases(image, top, bottom, board,
                            [cell for item in equipment for cell in item["cell_geometry"]], catalog)
    if bases:
        reasons.append("UNEXPLAINED_OUTSIDE_BASE")
    if truncated:
        reasons.append("OUTSIDE_ANCHOR_SEARCH_TRUNCATED")
    result = {"status": "partial" if reasons else "ok", "equipment": equipment, "reasons": reasons,
            "search_bounds": {"left": 0, "top": top, "right": width, "bottom": bottom},
            "anchor_count": len(anchors), "candidate_count": len(proposals)+len(recovered)+confirmed_count,
            "projected_count": len(projected),
            "unexplained_anchors": unexplained, "unexplained_bases": bases}
    result["profile_ms"] = {
        "anchors": round(1000 * (anchored - start), 2),
        "projection": round(1000 * (projected_at - anchored), 2),
        "matching": round(1000 * (matched - projected_at), 2),
        "recovery": round(1000 * (recovered_at - matched), 2),
        "finalization": round(1000 * (perf_counter() - recovered_at), 2),
    }
    return result
