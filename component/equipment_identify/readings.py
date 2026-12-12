"""在候选指定的固定角标格独立读取字段，缓存观测并核对共鸣和形状。

< Last Update @ 2026-10-17 11:43:31 >

CHANGELOG
  - 2026-10-17  红装不套常规指数，当前支持红四／五格与常规一至四格。
  - 2026-10-17  候选评估不写入最终角色，固定形状与独立共鸣共同自检。
  - 2026-10-17  只读顶行最左格和底行最右格，不逐格寻找起点或数字。
"""
import math

import cv2
import numpy as np

from .cells import observe_element
from ..common.geometry import crop
from .features import match_glyph
from .shapes import check_shape


def read_number(image, cell, resources):
    """只对指定右下角标格独立匹配全部数值，检查该位置的角标底色。

    < Last Update @ 2026-10-17 01:13:49 >

    CHANGELOG
      - 2026-10-17  不接收装备面积或品级，保留原始分类候选与拒绝原因。
    """
    reading = match_glyph(image, cell, resources, 'number')
    region = resources['config']['regions']['resonance']['template_box']
    hsv = cv2.cvtColor(crop(image, cell['bounds'], region), cv2.COLOR_RGB2HSV)
    options = resources['options']['glyph']
    lo, hi = options['badge_background_hue']
    backdrop = ((hsv[:,:,0] >= lo) & (hsv[:,:,0] < hi) &
                (hsv[:,:,1] >= options['badge_background_min_saturation']) &
                (hsv[:,:,2] <= options['badge_background_max_value']))
    fraction = float(backdrop.mean())
    reading['backdrop_fraction'] = round(fraction, 6)
    if fraction < options['badge_background_min_fraction']:
        reading['value'] = None
        reading['rejection'] = 'NO_BADGE_BACKDROP'
    return reading


def describe_equipment(image, group, identifier, indexed, resources, *, cache=None, record=True):
    """只在候选指定的固定角标格读取，保留独立读数及全部自检冲突。

    < Last Update @ 2026-10-17 11:43:31 >

    CHANGELOG
      - 2026-10-17  增加观测缓存、无副作用候选评估与固定形状检查。
      - 2026-10-17  单格不读取类型，后验保留实际占格、实读数值及计算值。
    """
    group = sorted(group)
    cells = [indexed[key] for key in group]
    if cache is None:
        cache = {}

    def observe(kind,key):
        """按当前候选的固定角标请求原始读数，缓存不含期望品级、形状或数值。

        < Last Update @ 2026-10-17 11:03:14 >

        CHANGELOG
          - 2026-10-17  多候选共享同一位置独立读数，最终只提交选中分组的读取角色。
        """
        identity = (kind,key)
        if identity not in cache:
            cell = indexed[key]
            cache[identity] = (observe_element(image,cell,resources) if kind=='element' else
                               read_number(image,cell,resources) if kind=='number' else
                               match_glyph(image,cell,resources,'type'))
        return cache[identity]
    quality_options = resources['options']['quality']
    scores = {}
    for quality in quality_options['colors']:
        values = sorted((cell['quality_scores'][quality] for cell in cells), reverse=True)
        count = max(1, math.ceil(len(values)*quality_options['strongest_cell_fraction']))
        weight = quality_options['strongest_cell_weight']
        scores[quality] = float(weight*np.mean(values[:count])+(1-weight)*np.mean(values))
    quality = max(scores, key=scores.get)
    conflicts = []
    for key, cell in zip(group, cells):
        candidate = max(cell['quality_scores'], key=cell['quality_scores'].get)
        support = cell['quality_scores'][candidate]
        if record:
            cell['quality'] = candidate
        if (candidate != quality and support >= quality_options['consistency_min_support']
                and cell['quality_scores'][quality] < support*quality_options['consistency_max_group_ratio']):
            conflicts.append(list(key))
    attribute_key, badge_key = group[0], group[-1]
    attribute_cell, badge_cell = indexed[attribute_key], indexed[badge_key]
    attribute_read = observe('element',attribute_key)
    if record:
        attribute_cell['element'] = attribute_read
        attribute_cell['marker_roles'].append('attribute')
    element = attribute_read['value']
    equipment_type = None
    if len(group) > 1:
        type_read = observe('type',attribute_key)
        if record:
            attribute_cell['type_reading'] = type_read
            attribute_cell['marker_roles'].append('type')
        equipment_type = type_read['value']
    number_read = observe('number',badge_key)
    if record:
        badge_cell['number_reading'] = number_read
        badge_cell['marker_roles'].append('resonance')
    reading = number_read['value']
    observed = int(reading) if reading is not None else None
    rules = resources['options']['rules']
    profile = 'red' if quality == 'red' else 'normal'
    supported_area = len(group) in rules[f'{profile}_cell_counts']
    if quality == 'red':
        calculated = rules['red_overrides'].get(str(len(group))) if rules['red_rule_confirmed'] and supported_area else None
    else:
        calculated = (len(group)+1)*2**rules['quality_exponents'][quality] if supported_area else None
    reasons = []
    if conflicts:
        reasons.append('QUALITY_INCONSISTENT')
    if scores[quality] < quality_options['min_support']:
        reasons.append('QUALITY_UNREADABLE')
    if element is None:
        reasons.append('ELEMENT_UNREADABLE')
    if len(group) > 1 and equipment_type is None:
        reasons.append('TYPE_UNREADABLE')
    if observed is None:
        reasons.append('RESONANCE_UNREADABLE')
    if not supported_area:
        reasons.append('UNSUPPORTED_RED_AREA' if quality == 'red' else 'UNSUPPORTED_NORMAL_AREA')
    if quality == 'red' and not rules['red_rule_confirmed']:
        check = 'not_checked'
    elif calculated is None:
        check = 'fail'
        if supported_area:
            reasons.append('RED_RESONANCE_RULE_MISSING')
    elif observed is None:
        check = 'not_checked'
    elif observed != calculated:
        check = 'fail'
        reasons.append('RESONANCE_RULE_MISMATCH')
    else:
        check = 'pass'
    bounds = {name: (min if name in ('left', 'top') else max)(cell['bounds'][name] for cell in cells)
              for name in ('left', 'top', 'right', 'bottom')}
    origin = [min(key[0] for key in group), min(key[1] for key in group)]
    result = {'id': identifier, 'status': 'partial' if reasons else 'ok', 'cells': [list(key) for key in group],
            'cell_count': len(group), 'shape': [[r-origin[0], c-origin[1]] for r, c in group],
            'shape_origin': origin, 'bounds': bounds, 'element': element,
            'element_label': resources['config']['labels']['element_color'].get(element),
            'type': equipment_type, 'type_label': resources['config']['labels']['equipment_type'].get(equipment_type),
            'type_status': 'not_applicable' if len(group) == 1 else 'recognized' if equipment_type else 'unknown',
            'quality': quality, 'quality_label': quality_options['colors'][quality]['label'],
            'quality_scores': {key: round(score, 6) for key, score in scores.items()},
            'quality_consistency': {'status': 'fail' if conflicts else 'pass', 'conflicting_cells': conflicts},
            'attribute_cell': list(attribute_key),
            'resonance': {'observed_value': observed, 'calculated_value': calculated, 'check': check,
                          'rule_status': 'pending_red_confirmation' if quality == 'red' and not rules['red_rule_confirmed'] else 'configured',
                          'badge_cell': list(badge_key)}, 'reasons': reasons}
    result['shape_check'] = check_shape(result,resources['shape_catalog'])
    if result['shape_check']['status']!='pass':
        reasons.append('SHAPE_PRIOR_MISSING' if result['shape_check']['status']=='unknown' else 'SHAPE_MISMATCH')
        result['status'] = 'partial'
    return result
