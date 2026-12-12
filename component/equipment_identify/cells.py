"""三类无装备格图案匹配、品级颜色及属性圆标颜色观测。

< Last Update @ 2026-10-17 23:13:19 >

CHANGELOG
  - 2026-10-16  先排除无装备格，属性只从颜色读取。
"""
import cv2
import numpy as np

from ..common.geometry import crop


def quality_scores(image, cell, resources):
    """在多个边带计算五品级 HSV 颜色支持，不以装备图案分类。

    < Last Update @ 2026-10-17 23:13:19 >

    CHANGELOG
      - 2026-10-16  采样边带与颜色区间均由 YAML 声明。
    """
    options = resources['options']['quality']
    tile = crop(image, cell['bounds'])
    hsv = cv2.cvtColor(tile, cv2.COLOR_RGB2HSV)
    votes = []
    span = options['side_span']
    for bands in (options['inner_bands'], options['rim_bands']):
        patches = []
        for lo, hi in bands:
            patches.append(crop(hsv, [0, 0, tile.shape[1], tile.shape[0]], [span[0], lo, span[1], hi]).reshape(-1, 3))
            patches.append(crop(hsv, [0, 0, tile.shape[1], tile.shape[0]], [lo, span[0], hi, span[1]]).reshape(-1, 3))
        pixels = np.concatenate(patches).astype(float)
        scores = {}
        for key, spec in options['colors'].items():
            hue = np.zeros(len(pixels), bool)
            for lo, hi in spec['hue']:
                hue |= (pixels[:,0] >= lo) & (pixels[:,0] < hi)
            mask = hue & (pixels[:,1] >= spec['min_saturation']) & (pixels[:,2] >= spec['min_value'])
            scores[key] = float(mask.mean())
        votes.append(scores)
    return {key: round(max(v[key] for v in votes), 6) for key in options['colors']}


def observe_cell(image, cell, resources):
    """与三类无装备内部模板比较，未匹配者按正颜色证据判断装备或未知。

    < Last Update @ 2026-10-17 23:13:19 >

    CHANGELOG
      - 2026-10-17  只初始化格状态和颜色观测，不进行角标扫描或属性判断。
      - 2026-10-16  不把未匹配的任意图案默认当作装备。
    """
    options = resources['options']['cell_state']
    box = resources['config']['regions']['cell_state']['interior_box']
    patch = cv2.resize(crop(image, cell['bounds'], box), tuple(options['comparison_size']), interpolation=cv2.INTER_AREA).astype(float)/255
    errors = {}
    for key, template in resources['templates']['cell_state'].items():
        reference = cv2.resize(template, tuple(options['comparison_size']), interpolation=cv2.INTER_AREA).astype(float)/255
        errors[key] = float(np.sqrt(np.mean((patch-reference)**2)))
    ranking = sorted(errors, key=errors.get)
    best = ranking[0]
    quality = quality_scores(image, cell, resources)
    strongest = max(quality, key=quality.get)
    if errors[best] <= options['max_color_rmse'] and errors[ranking[1]]-errors[best] >= options['min_margin']:
        state = best
    elif quality[strongest] >= resources['options']['quality']['min_support']:
        state = 'occupied'
    else:
        state = 'unknown'
    return {**cell, 'state': state, 'available': state in ('occupied', 'available_empty') if state != 'unknown' else None,
            'equipment_id': None, 'state_template_rmse': {key: round(value, 6) for key, value in errors.items()},
            'quality': None, 'quality_scores': quality, 'marker_roles': [],
            'element': None, 'type_reading': None, 'number_reading': None}


def color_feature(pixels, options):
    """取采样区亮部的 RGB 中位数并转换 HSV，避免深色圆底主导。

    < Last Update @ 2026-10-17 23:13:19 >

    CHANGELOG
      - 2026-10-16  保留无字形依赖的属性颜色特征。
    """
    yy, xx = np.indices(pixels.shape[:2])
    circle = ((xx+.5-pixels.shape[1]/2)/(pixels.shape[1]*options['sample_radius_fraction']))**2+((yy+.5-pixels.shape[0]/2)/(pixels.shape[0]*options['sample_radius_fraction']))**2 <= 1
    interior = pixels[circle]
    value = interior.max(axis=1)
    selected = interior[value >= np.quantile(value, options['bright_quantile'])]
    rgb = np.median(selected, axis=0).astype('uint8')
    hsv = cv2.cvtColor(rgb.reshape(1, 1, 3), cv2.COLOR_RGB2HSV)[0,0].astype(float)
    return rgb, hsv


def observe_element(image, cell, resources, options=None):
    """检查圆底与亮部颜色，以连续Lab距离比较八种属性，不识别文字。

    < Last Update @ 2026-10-17 23:13:19 >

    CHANGELOG
      - 2026-10-17  与上方模块共享Lab读法，参考来自原图裁片，规则不参与分类。
      - 2026-10-16  缺少颜色样本时允许未知，不按属性字形补读。
    """
    options = {**resources['options']['element'], **(options or {})}
    box = resources['config']['regions']['element_color']['sample_box']
    pixels = crop(image, cell['bounds'], box)
    value = pixels.max(axis=2)
    dark = float((value < options['dark_value']).mean())
    spread = float(np.quantile(value, .9)-np.quantile(value, .2))
    present = dark >= options['min_dark_fraction'] and spread >= options['min_brightness_spread']
    rgb, hsv = color_feature(pixels, options)
    measured = cv2.cvtColor(rgb.astype('float32').reshape(1, 1, 3)/255, cv2.COLOR_RGB2LAB)[0, 0]
    identity = (options['sample_radius_fraction'], options['bright_quantile'])
    references = resources.setdefault('element_lab_references', {})
    if identity not in references:
        colors = {}
        for key, reference in resources['templates']['element_color'].items():
            color, _ = color_feature(reference, options)
            colors[key] = cv2.cvtColor(color.astype('float32').reshape(1, 1, 3)/255, cv2.COLOR_RGB2LAB)[0, 0]
        references[identity] = colors
    distances = {key: float(np.linalg.norm(measured-target)) for key, target in references[identity].items()}
    ranked = sorted(distances, key=distances.get)
    best = ranked[0]
    margin = distances[ranked[1]]-distances[best]
    accepted = present and distances[best] <= options['max_lab_distance'] and margin >= options['min_lab_margin']
    return {'present': present, 'value': best if accepted else None, 'candidate': best,
            'rgb': rgb.tolist(), 'hsv': hsv.tolist(), 'lab': measured.tolist(), 'dark_fraction': round(dark, 6),
            'brightness_spread': round(spread, 4), 'margin': round(margin, 6),
            'distances': {key: round(distance, 6) for key, distance in distances.items()}, 'method': 'color-only-lab-reference'}
