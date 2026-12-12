"""只在实际间隙内检查二维贯通，记录 71 条相邻格的直接连接证据。

< Last Update @ 2026-10-17 11:03:14 >

CHANGELOG
  - 2026-10-17  用跨间隙异色连通分量替代扩张带直线覆盖，不推断装备归属。
"""
import math

import cv2
import numpy as np

from ..common.geometry import pixel_box


def observe_seam(image, a, b, options):
    """在有效共享边段内判定短轴贯通；同一分量需有跨度与两侧接触支持。

    < Last Update @ 2026-10-17 01:13:49 >

    CHANGELOG
      - 2026-10-17  只消费几何与格缝参数，保留源像素矩形及逐分量测量。
    """
    aa, bb = a['bounds'], b['bounds']
    vertical_gap = a['row'] == b['row']
    if vertical_gap:
        start, end = aa['top'], aa['bottom']
        low, high = aa['right'], bb['left']
        full_box = [low, start, high, end]
    else:
        start, end = aa['left'], aa['right']
        low, high = aa['bottom'], bb['top']
        full_box = [start, low, end, high]
    trim = (end-start)*options['end_trim_fraction']
    bounds = [low, start+trim, high, end-trim] if vertical_gap else [start+trim, low, end-trim, high]
    left, top, right, bottom = pixel_box(bounds)
    strip = image[top:bottom, left:right]
    if not vertical_gap:
        strip = strip.transpose(1, 0, 2)
    result = {'a': [a['row'], a['col']], 'b': [b['row'], b['col']],
              'state': 'uncertain', 'score': 0., 'reason': 'NO_SAMPLE_PIXELS',
              'source_pixels': [left, top, right, bottom], 'full_gap_pixels': list(pixel_box(full_box)),
              'orientation': 'vertical-gap' if vertical_gap else 'horizontal-gap',
              'foreground_fraction': None, 'spanning_components': []}
    if not strip.size:
        return result
    distance = np.linalg.norm(strip.astype(float)-options['background_rgb'], axis=2)
    mask = (distance > options['background_distance']).astype('uint8')
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=options['pixel_connectivity'])
    spanning = sorted((set(labels[:, 0]) & set(labels[:, -1]))-{0})
    required_span = max(options['min_bridge_span_pixels'], math.ceil((end-start)*options['min_bridge_span_fraction']))
    weak_span = max(options['uncertain_bridge_span_pixels'], math.ceil((end-start)*options['uncertain_bridge_span_fraction']))
    required_contact = max(options['min_side_contact_pixels'], math.ceil((end-start)*options['min_side_contact_fraction']))
    accepted, weak = False, False
    for index in spanning:
        x, y, width, height, area = [int(value) for value in stats[index]]
        contact_a, contact_b = int((labels[:, 0] == index).sum()), int((labels[:, -1] == index).sum())
        supported = height >= required_span and min(contact_a, contact_b) >= required_contact
        accepted |= supported
        weak |= height >= weak_span
        component_box = [left+x, top+y, left+x+width, top+y+height] if vertical_gap else [left+y, top+x, left+y+height, top+x+width]
        result['spanning_components'].append({'source_pixels': component_box, 'area': area,
                                              'tangent_span': height, 'tangent_span_fraction': round(height/(end-start), 6),
                                              'side_contacts': [contact_a, contact_b], 'accepted': bool(supported)})
    result.update(state='joined' if accepted else 'uncertain' if weak else 'separate',
                  reason='SUPPORTED_2D_BRIDGE' if accepted else 'WEAK_2D_BRIDGE' if weak else 'NO_SUPPORTED_BRIDGE',
                  foreground_fraction=round(float(mask.mean()), 6),
                  required_span_pixels=required_span, required_side_contact_pixels=required_contact,
                  score=round(min(1., max((min(c['tangent_span']/required_span,
                                                  min(c['side_contacts'])/required_contact)
                                           for c in result['spanning_components']), default=0.)), 6))
    return result


def build_edges(image, cells, options):
    """枚举共享边并独立检测；无装备格或未知格涉及的边只记录 excluded。

    < Last Update @ 2026-10-17 01:13:49 >

    CHANGELOG
      - 2026-10-17  装备字段不传入判据，格缝状态不受其他边或规则影响。
    """
    indexed = {(cell['row'], cell['col']): cell for cell in cells}
    edges = []
    for key, a in sorted(indexed.items()):
        for next_key in ((key[0], key[1]+1), (key[0]+1, key[1])):
            if next_key not in indexed:
                continue
            b = indexed[next_key]
            if a['state'] != 'occupied' or b['state'] != 'occupied':
                edges.append({'a': list(key), 'b': list(next_key), 'state': 'excluded', 'score': 0.})
            else:
                edges.append(observe_seam(image, a, b, options))
    return edges


def add_relaxed_observations(image,cells,edges,background,levels):
    """独立测量逐级放宽的间隙异色，不直接改变第一轮边状态。

    < Last Update @ 2026-10-17 11:03:14 >

    CHANGELOG
      - 2026-10-17  非贯通异色仅产生候选资格，是否合并由后续规则与形状共同验收。
    """
    indexed = {(c['row'],c['col']):c for c in cells}
    for edge in edges:
        if edge['state']=='excluded':
            continue
        a,b = indexed[tuple(edge['a'])],indexed[tuple(edge['b'])]
        aa,bb = a['bounds'],b['bounds']
        vertical = a['row']==b['row']
        start,end = (aa['top'],aa['bottom']) if vertical else (aa['left'],aa['right'])
        low,high = (aa['right'],bb['left']) if vertical else (aa['bottom'],bb['top'])
        edge['relaxations'] = []
        for number,options in enumerate(levels,1):
            trim = (end-start)*options['end_trim_fraction']
            bounds = [low,start+trim,high,end-trim] if vertical else [start+trim,low,end-trim,high]
            l,t,r,bottom = pixel_box(bounds)
            pixels = image[t:bottom,l:r]
            foreground = np.linalg.norm(pixels.astype(float)-background,axis=2)>options['background_distance']
            count = int(foreground.sum())
            fraction = float(foreground.mean()) if foreground.size else 0.
            edge['relaxations'].append({'level':number,'source_pixels':[l,t,r,bottom],
                                        'foreground_pixels':count,'foreground_fraction':round(fraction,6),
                                        'eligible':count>=options['min_foreground_pixels'] and fraction>=options['min_foreground_fraction']})
