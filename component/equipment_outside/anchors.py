"""上方区域多实例角标粗检及原图精定位，属性分类仍只使用颜色。

< Last Update @ 2026-10-17 22:40:49 >

CHANGELOG
  - 2026-10-17  检索区按配置收窄，保持原图坐标并检验范围边界。
  - 2026-10-17  属性用不含文字的圆环，数字用独立完整数字模板。
"""
import cv2
import numpy as np

from ..common import REPOSITORY
from PIL import Image

from .geometry import anchor_cell, search_bounds


def ring_template(resources, width, height):
    """只保留圆环，不用属性汉字笔画分类属性。

    < Last Update @ 2026-10-17 22:40:49 >

    CHANGELOG
      - 2026-10-17  公共圆标样本仅读取通用边框结构。
    """
    path = REPOSITORY/resources['config']['paths']['output']/'element_color/metal.png'
    with Image.open(path) as decoded:
        reference = np.asarray(decoded.convert('L'))
    reference = cv2.resize(reference, (width, height), interpolation=cv2.INTER_AREA).astype('float32')
    yy, xx = np.indices(reference.shape)
    radius = np.sqrt(((xx+.5-width/2)/(width/2))**2+((yy+.5-height/2)/(height/2))**2)
    options = resources['outside']['anchors']
    mask = ((radius >= options['attribute_ring_inner']) & (radius <= options['attribute_ring_outer'])).astype('uint8')
    return reference, mask


def peaks(response, threshold, spacing, maximum):
    """提取多个局部峰，不把整张图只取最大值，也不保留整组响应图。

    < Last Update @ 2026-10-17 22:40:49 >

    CHANGELOG
      - 2026-10-17  同尺度平顶峰先合并，候选数量有明确预算。
    """
    response = np.nan_to_num(response, nan=-1., posinf=-1., neginf=-1.)
    kernel = np.ones((spacing*2+1, spacing*2+1), 'uint8')
    selected = ((response >= threshold) & (response >= cv2.dilate(response, kernel)-1e-7)).astype('uint8')
    count, labels, stats, _ = cv2.connectedComponentsWithStats(selected, connectivity=8)
    found = []
    for label in range(1, count):
        left, top, width, height, _ = stats[label]
        yy, xx = np.where(labels[top:top+height, left:left+width] == label)
        yy, xx = yy+top, xx+left
        index = np.argmax(response[yy, xx])
        found.append((float(response[yy[index], xx[index]]), int(xx[index]), int(yy[index])))
    found.sort(reverse=True)
    return found[:maximum], len(found) > maximum


def detect_markers(image, location, resources):
    """在配置限定的上方区域搜索两类角标，坐标映射回完整原图。

    < Last Update @ 2026-10-17 22:40:49 >

    CHANGELOG
      - 2026-10-17  只借用单元格尺寸，未采用公共起点或位置先验。
    """
    options = resources['outside']['anchors']
    base = location['cells'][0]
    width, height = base['width'], base['height']
    search_top, limit = search_bounds(image.shape[0], location['board']['bounds']['top'], resources['outside'])
    factor = options['coarse_cell_width']/width
    upper = cv2.resize(image[search_top:limit], None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(upper, cv2.COLOR_RGB2GRAY)
    white = (gray >= resources['options']['glyph']['number_thresholds'][1]).astype('float32')
    gray = gray.astype('float32')
    spacing = max(1, round(width*factor*options['peak_spacing_fraction']))
    proposals, truncated = [], False
    number_region = resources['config']['regions']['resonance']['glyph_box']
    number_badge = resources['config']['regions']['resonance']['template_box']
    attribute_region = resources['config']['regions']['element_color']['template_box']
    for scale in options['scales']:
        cw, ch = width*scale, height*scale
        aw = max(5, round(cw*factor*(attribute_region[2]-attribute_region[0])))
        ah = max(5, round(ch*factor*(attribute_region[3]-attribute_region[1])))
        template, mask = ring_template(resources, aw, ah)
        response = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED, mask=mask)
        found, cut = peaks(response, options['attribute_min_score'], spacing, options['max_candidates'])
        truncated |= cut
        for score, x, y in found:
            proposals.append({'kind': 'attribute', 'score': round(score, 6),
                              'center': [(x+aw/2)/factor, search_top+(y+ah/2)/factor],
                              'cell_origin': [x/factor-attribute_region[0]*cw, search_top+y/factor-attribute_region[1]*ch], 'scale': scale})
        for value, original in resources['templates']['resonance'].items():
            tw = max(3, round(cw*factor*(number_region[2]-number_region[0])))
            th = max(3, round(ch*factor*(number_region[3]-number_region[1])))
            template = cv2.resize(original.astype('float32')/255, (tw, th), interpolation=cv2.INTER_AREA)
            response = cv2.matchTemplate(white, template, cv2.TM_CCORR_NORMED)
            found, cut = peaks(response, options['number_min_score'], spacing, options['max_candidates'])
            truncated |= cut
            for score, x, y in found:
                left, top = x/factor-number_region[0]*cw, search_top+y/factor-number_region[1]*ch
                proposals.append({'kind': 'number', 'score': round(score, 6), 'value_candidate': value,
                                  'center': [left+(number_badge[0]+number_badge[2])/2*cw,
                                             top+(number_badge[1]+number_badge[3])/2*ch],
                                  'cell_origin': [left, top], 'scale': scale})
    kept = []
    for proposal in sorted(proposals, key=lambda p: -p['score']):
        group = next((p for p in kept if p['kind'] == proposal['kind'] and
                      np.linalg.norm(np.array(p['center'])-proposal['center']) < width*options['merge_distance_fraction']), None)
        if group is None:
            proposal['alternatives'] = []
            kept.append(proposal)
        else:
            group['alternatives'].append({k: proposal[k] for k in ('score', 'scale', 'value_candidate') if k in proposal})
    kept.sort(key=lambda p: (p['kind'], p['center'][1], p['center'][0]))
    for index, marker in enumerate(kept, 1):
        marker['id'] = f'M{index:03}'
    return kept, {'coarse_factor': factor, 'search_top': search_top, 'search_bottom': limit, 'truncated': bool(truncated),
                  'raw_proposal_count': len(proposals)}


def refine_attribute(image, marker, width, height, resources):
    """在原图小范围内细化公共圆环位置，不使用装备文字或规则回填。

    < Last Update @ 2026-10-17 22:40:49 >

    CHANGELOG
      - 2026-10-17  形状投影前恢复原分辨率坐标。
    """
    options = resources['outside']['anchors']
    box = resources['config']['regions']['element_color']['template_box']
    tw, th = max(5, round(width*(box[2]-box[0]))), max(5, round(height*(box[3]-box[1])))
    template, mask = ring_template(resources, tw, th)
    x, y = marker['cell_origin']
    radius = max(2, round(width*options['refine_radius_fraction']))
    left, top = max(0, round(x)-radius), max(0, round(y)-radius)
    right, bottom = min(image.shape[1], round(x)+tw+radius), min(image.shape[0], round(y)+th+radius)
    if right-left < tw or bottom-top < th:
        return anchor_cell(x, y, width, height), 0.
    gray = cv2.cvtColor(image[top:bottom, left:right], cv2.COLOR_RGB2GRAY).astype('float32')
    response = np.nan_to_num(cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED, mask=mask), nan=-1., posinf=-1., neginf=-1.)
    _, score, _, position = cv2.minMaxLoc(response)
    return anchor_cell(left+position[0], top+position[1], width, height), round(score, 6)
