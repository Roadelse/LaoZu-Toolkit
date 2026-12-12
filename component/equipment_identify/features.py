"""原图裁切、模板装载及灰度字形相似度，不读取截图参考答案。

< Last Update @ 2026-10-18 00:23:36 >

CHANGELOG
  - 2026-10-18  装载共享觉醒外形及独立1～5数字模板。
  - 2026-10-17  越格数字窗口裁止于原图，保持独立完整数值分类。
  - 2026-10-17  装载无来源信息的纯几何形状目录。
  - 2026-10-16  使用显式相对区域和有限类别模板建立基础特征。
"""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
import yaml

from ..common import REPOSITORY
from ..common.geometry import crop, pixel_box
from .shapes import load_catalog


DEFAULT_CONFIG = REPOSITORY/'component/assets/config/config.yaml'


def load_resources(path=DEFAULT_CONFIG):
    """装载配置、模板PNG和纯几何形状，不使用备料来源标注参与识别。

    < Last Update @ 2026-10-18 00:23:36 >

    CHANGELOG
      - 2026-10-18  装载共享觉醒外形及独立1～5数字模板。
      - 2026-10-17  同时装载固定形状，仍无需本地结果或来源目录。
      - 2026-10-16  模板目录取自 YAML，允许独立运行而无需 .local 结果库。
    """
    path = Path(path)
    config = yaml.safe_load(path.read_text(encoding='utf-8'))
    options = config['equipment_identify']
    root = REPOSITORY/config['paths']['output']
    templates = {}
    for group, suffix in [('cell_state', 'interior'), ('equipment_type', 'mask'), ('resonance', 'mask'), ('element_color', 'sample')]:
        templates[group] = {}
        for candidate in sorted((root/group).glob(f'*.{suffix}.png')):
            key = candidate.name.removesuffix(f'.{suffix}.png')
            with Image.open(candidate) as image:
                templates[group][key] = np.asarray(image.convert('L' if suffix == 'mask' else 'RGB')).copy()
        if not templates[group]:
            raise ValueError(f'Missing prepared templates: {group}')
    for group in ('cell_state', 'equipment_type'):
        if set(templates[group]) != set(config['labels'][group]):
            raise ValueError(f'Incomplete template category: {group}')
    gray_templates = {}
    for key in templates['equipment_type']:
        with Image.open(root/'equipment_type'/f'{key}.glyph.png') as image:
            gray_templates[key] = np.asarray(image.convert('L')).copy()
    awakening_frames, awakening_digits = {}, {}
    for key in options['awakening']['frame_templates']:
        with Image.open(root/'awakening'/f'{key}.png') as image:
            awakening_frames[key] = np.asarray(image.convert('L')).copy()
    for key, paths in options['awakening']['digit_templates'].items():
        awakening_digits[key] = []
        for relative in paths:
            with Image.open(root/relative) as image:
                awakening_digits[key].append(np.asarray(image.convert('L')).copy())
    if not awakening_frames or set(awakening_digits) != {str(level) for level in options['awakening']['levels']}:
        raise ValueError('Incomplete awakening digit templates')
    return {'config': config, 'options': options, 'templates': templates, 'type_gray_templates': gray_templates,
            'awakening_frames': awakening_frames, 'awakening_digits': awakening_digits,
            'shape_catalog':load_catalog(config)}


def match_glyph(image, cell, resources, kind):
    """在局部候选窗口比较二值字形，保留各类别独立最佳分数和次优差。

    < Last Update @ 2026-10-17 23:13:19 >

    CHANGELOG
      - 2026-10-16  类型与数值仅从像素分类，不接收格数或品级期望值。
    """
    config, options = resources['config'], resources['options']['glyph']
    group = 'equipment_type' if kind == 'type' else 'resonance'
    region = config['regions'][group]
    box = region['glyph_box']
    tx, ty = options[f'{kind}_position_tolerance']
    allowed = region['search_box']
    search = [max(allowed[0], box[0]-tx), max(allowed[1], box[1]-ty),
              min(allowed[2], box[2]+tx), min(allowed[3], box[3]+ty)]
    # 数字局部容差可以略越格，实际采样窗口仍须位于原图，避免边缘候选导致整图失败。
    bounds = cell['bounds']
    search = [max(search[0], -bounds['left']/cell['width']),
              max(search[1], -bounds['top']/cell['height']),
              min(search[2], (image.shape[1]-bounds['left'])/cell['width']),
              min(search[3], (image.shape[0]-bounds['top'])/cell['height'])]
    pixels = crop(image, cell['bounds'], search)
    gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    width, height = cell['width'], cell['height']
    scores = {}
    placements = {}
    for key, original in resources['templates'][group].items():
        best, placement = 0., None
        for scale in options['scales']:
            w = max(3, round(width*(box[2]-box[0])*scale))
            h = max(3, round(height*(box[3]-box[1])*scale))
            if w > gray.shape[1] or h > gray.shape[0]:
                continue
            template = cv2.resize(original.astype('float32')/255, (w, h), interpolation=cv2.INTER_AREA)
            gray_score = None
            if kind == 'type':
                reference = cv2.resize(resources['type_gray_templates'][key], (w, h), interpolation=cv2.INTER_AREA)
                gray_score = np.maximum(0, cv2.matchTemplate(gray, reference, cv2.TM_CCOEFF_NORMED))
            for threshold in options[f'{kind}_thresholds']:
                ink = (gray < threshold if kind == 'type' else gray >= threshold).astype('float32')
                cross = cv2.matchTemplate(ink, template, cv2.TM_CCORR)
                sums = cv2.matchTemplate(ink, np.ones((h, w), np.float32), cv2.TM_CCORR)
                f1 = 2*cross/np.maximum(sums+template.sum(), 1e-6)
                if gray_score is not None:
                    weight = options['type_gray_weight']
                    f1 = (1-weight)*f1+weight*gray_score
                density = sums/(w*h)
                f1[(density < options['min_foreground_fraction']) | (density > options['max_foreground_fraction'])] = 0
                _, score, _, position = cv2.minMaxLoc(f1)
                if score > best:
                    best = float(score)
                    origin = pixel_box(cell['bounds'], search)
                    placement = {'source_pixels': [origin[0]+position[0], origin[1]+position[1], origin[0]+position[0]+w, origin[1]+position[1]+h],
                                 'threshold': threshold, 'scale': scale}
        scores[key] = round(best, 6)
        placements[key] = placement
    ranking = sorted(scores, key=lambda key: (-scores[key], key))
    best = ranking[0]
    margin = scores[best]-scores[ranking[1]] if len(ranking) > 1 else scores[best]
    accepted = scores[best] >= options[f'{kind}_min_score'] and margin >= options[f'{kind}_min_margin']
    return {'value': best if accepted else None, 'candidate': best, 'score': scores[best],
            'margin': round(margin, 6), 'scores': scores, 'placement': placements[best],
            'method': 'gray-and-mask-template' if kind == 'type' else 'independent-mask-template-f1'}
