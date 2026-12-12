"""使用品级底板Lab支持和外边缘对比核验已提出的离散装备位置。

< Last Update @ 2026-10-17 22:40:49 >

CHANGELOG
  - 2026-10-17  检索区按配置收窄，保持原图坐标并检验范围边界。
  - 2026-10-17  不要求装备绘画全部为前景，保留逐格支持及外边缘证据。
"""
import cv2
import numpy as np
from ..common.geometry import pixel_box


def prepare_lab(image, options, search_top=0):
    """一次转换Lab并生成五品级色差图，不使用旧识别结果或来源位置。

    < Last Update @ 2026-10-17 22:40:49 >

    CHANGELOG
      - 2026-10-17  每张图共享转换与颜色距离，阈值全部来自配置。
    """
    # 保留原图行索引，前缀不参与转换或色差检索，避免导出坐标出现裁切偏移。
    lab = np.zeros(image.shape, 'float32')
    lab[search_top:] = cv2.cvtColor(image[search_top:].astype('float32')/255, cv2.COLOR_RGB2LAB)
    distances = {}
    for quality, rgb in options['reference_rgb'].items():
        reference = cv2.cvtColor(np.array(rgb, 'float32').reshape(1, 1, 3)/255, cv2.COLOR_RGB2LAB)[0, 0]
        distance = np.full(image.shape[:2], np.inf, 'float32')
        distance[search_top:] = np.linalg.norm(lab[search_top:]-reference, axis=2)
        distances[quality] = distance
    return lab, distances


def cell_support(cell, distances, options):
    """在格内四条边带统计各品级支持，圆角、角标和中央绘画不主导。

    < Last Update @ 2026-10-17 22:40:49 >

    CHANGELOG
      - 2026-10-17  允许局部绘画遮挡，不把单个暗像素当作边界断裂。
    """
    span, band = options['border_span'], options['inner_band']
    regions = [(span[0], band[0], span[1], band[1]), (span[0], 1-band[1], span[1], 1-band[0]),
               (band[0], span[0], band[1], span[1]), (1-band[1], span[0], 1-band[0], span[1])]
    result = {}
    for quality, distance in distances.items():
        supports = []
        for region in regions:
            l, t, r, b = pixel_box(cell['bounds'], region)
            values = distance[t:b, l:r]
            supports.append(float((values <= options['max_distance']).mean()) if values.size else 0.)
        result[quality] = {'mean': round(float(np.mean(supports)), 6), 'sides': [round(v, 6) for v in supports]}
    return result


def footprint_check(cells, quality, lab, distances, options):
    """比较实际预测格和外侧像素，结果仅为图像支持，不是形状真值。

    < Last Update @ 2026-10-17 22:40:49 >

    CHANGELOG
      - 2026-10-17  每件独立投影，不将邻件吸附到同一格阵。
    """
    support = [cell_support(c, distances, options)[quality]['mean'] for c in cells]
    keys = {(c['row'], c['col']) for c in cells}
    contrasts = []
    for cell in cells:
        row, col = cell['row'], cell['col']
        box = cell['bounds']
        width, height = cell['width'], cell['height']
        for dr, dc, side in [(0, -1, 'left'), (0, 1, 'right'), (-1, 0, 'top'), (1, 0, 'bottom')]:
            if (row+dr, col+dc) in keys:
                continue
            start, end = options['border_span']
            tangent = np.linspace(start, end, options['edge_samples'])
            offset = options['edge_offset_fraction']
            if side in ('left', 'right'):
                y = np.rint(box['top']+tangent*height).astype(int)
                sign = 1 if side == 'left' else -1
                x1 = np.full_like(y, round(box[side]+sign*width*offset))
                x2 = np.full_like(y, round(box[side]-sign*width*offset))
                y1, y2 = y, y
            else:
                x1 = x2 = np.rint(box['left']+tangent*width).astype(int)
                sign = 1 if side == 'top' else -1
                y1 = np.full_like(x1, round(box[side]+sign*height*offset))
                y2 = np.full_like(x1, round(box[side]-sign*height*offset))
            valid = ((x1 >= 0) & (x2 >= 0) & (y1 >= 0) & (y2 >= 0) &
                     (x1 < lab.shape[1]) & (x2 < lab.shape[1]) & (y1 < lab.shape[0]) & (y2 < lab.shape[0]))
            values = np.linalg.norm(lab[y1[valid], x1[valid]]-lab[y2[valid], x2[valid]], axis=1)
            contrasts.extend(values.tolist())
    edge_support = float(np.mean(np.array(contrasts) >= options['min_edge_contrast'])) if contrasts else 0.
    mean = float(np.mean(support))
    passed = min(support) >= options['min_cell_support'] and mean >= options['mean_cell_support'] and edge_support >= options['min_edge_support']
    return {'status': 'pass' if passed else 'fail', 'cell_support': support, 'mean_cell_support': round(mean, 6),
            'edge_support': round(edge_support, 6), 'scope': 'Measured Lab base-color and local exterior contrast, not ground truth'}


def unexplained_bases(cells, lab, distances, width, height, options, search_top=0):
    """检查未被装备解释的近整格底板，补充双端角标覆盖而非证明无漏检。

    < Last Update @ 2026-10-17 22:40:49 >

    CHANGELOG
      - 2026-10-17  只将尺寸接近整格且有实际外边缘的色块列为未决证据。
    """
    minimum = np.minimum.reduce(list(distances.values()))
    mask = (minimum <= options['max_distance']).astype('uint8')
    radius = max(1, round(min(width, height)*options['coverage_close_radius_fraction']))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((radius*2+1, radius*2+1), 'uint8'))
    mask[:search_top] = 0
    owned = np.zeros(mask.shape, 'uint8')
    for cell in cells:
        l, t, r, b = pixel_box(cell['bounds'])
        owned[max(0, t):min(b, owned.shape[0]), max(0, l):min(r, owned.shape[1])] = 1
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    unexplained = []
    for label in range(1, count):
        l, t, w, h, area = stats[label]
        # 截图边缘不等于检测到的底板边；闭合矩形必须在四侧都有可观测外侧。
        margin = max(1, round(min(width, height)*options['edge_offset_fraction']))
        if l < margin or t < search_top+margin or l+w+margin > lab.shape[1] or t+h+margin > lab.shape[0]:
            continue
        if area < width*height*options['coverage_min_area_fraction']:
            continue
        if not (options['coverage_min_extent_fraction'] <= w/width <= options['coverage_max_extent_cells'] and
                options['coverage_min_extent_fraction'] <= h/height <= options['coverage_max_extent_cells']):
            continue
        if (abs(w/width-round(w/width)) > options['coverage_extent_tolerance'] or
                abs(h/height-round(h/height)) > options['coverage_extent_tolerance']):
            continue
        local = labels[t:t+h, l:l+w] == label
        ratio = float((local & (owned[t:t+h, l:l+w] == 0)).sum()/area)
        if ratio < options['coverage_unexplained_fraction']:
            continue
        cell = {'row': 1, 'col': 1, 'width': float(w), 'height': float(h),
                'bounds': {'left': float(l), 'top': float(t), 'right': float(l+w), 'bottom': float(t+h)}}
        support = cell_support(cell, distances, options)
        quality = max(support, key=lambda q: support[q]['mean'])
        evidence = footprint_check([cell], quality, lab, distances, options)
        if (evidence['mean_cell_support'] >= options['coverage_min_mean_support'] and
                evidence['edge_support'] >= options['coverage_min_edge_support']):
            unexplained.append({'source_pixels': [int(l), int(t), int(l+w), int(t+h)],
                                'unexplained_fraction': round(ratio, 6), 'quality_candidate': quality,
                                'lab': evidence, 'reason': 'UNEXPLAINED_RECTANGULAR_BASE'})
    return unexplained
