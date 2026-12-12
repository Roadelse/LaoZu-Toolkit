"""按棋盘位置展开整件装备，保持源像素与同件内部坐标差。

< Last Update @ 2026-11-29 01:34:08 >

CHANGELOG
  - 2026-10-18  红装说明增加觉醒等级，不覆盖源像素。
  - 2026-10-17  用质心等比展开替代卡片排列，并检查不同物件裁片间隔。
  - 2026-10-16  保留同件单元格、内部间隙与四格交点。
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..common.geometry import pixel_box


def source_parts(keys, indexed):
    """分解自身格子、两格内缝和四格交点，排除邻件像素。

    < Last Update @ 2026-10-17 11:03:14 >

    CHANGELOG
      - 2026-10-17  爆炸图沿用不重叠的原图裁片分解。
    """
    keys = {tuple(key) for key in keys}
    parts = []
    for row, col in sorted(keys):
        a = indexed[row, col]['bounds']
        parts.append({'kind': 'cell', 'source_pixels': list(pixel_box(a)), 'cell': [row, col]})
        if (row, col+1) in keys:
            b = indexed[row, col+1]['bounds']
            parts.append({'kind': 'internal_vertical_gap', 'source_pixels': list(pixel_box([a['right'], a['top'], b['left'], a['bottom']]))})
        if (row+1, col) in keys:
            b = indexed[row+1, col]['bounds']
            parts.append({'kind': 'internal_horizontal_gap', 'source_pixels': list(pixel_box([a['left'], a['bottom'], a['right'], b['top']]))})
        if {(row, col+1), (row+1, col), (row+1, col+1)} <= keys:
            b, c = indexed[row, col+1]['bounds'], indexed[row+1, col]['bounds']
            parts.append({'kind': 'internal_junction', 'source_pixels': list(pixel_box([a['right'], a['bottom'], b['left'], c['top']]))})
    return parts


def overlap(a, b, margin=0):
    """判断两个半开矩形及所需留白是否冲突。

    < Last Update @ 2026-10-17 11:03:14 >

    CHANGELOG
      - 2026-10-17  用真实裁片检查凹形装备，避免包围盒过度展开。
    """
    return a[0] < b[2]+margin and b[0] < a[2]+margin and a[1] < b[3]+margin and b[1] < a[3]+margin


def render_explosion(image, result, config):
    """质心按统一比例展开，装备整体整数平移，文字仅写在裁片外。

    < Last Update @ 2026-11-29 01:34:08 >

    CHANGELOG
      - 2026-11-29 分区标题可由调用方指定。
      - 2026-10-18  红装说明增加觉醒等级，不覆盖源像素。
      - 2026-10-17  保存源／目标质心、平移量及展开系数，维持相对方向。
    """
    options = config['equipment_identify']['explosion']
    indexed = {(cell['row'], cell['col']): cell for cell in result['cells']}
    objects = []
    for item in result['equipment']:
        element = item['element_label'] or '?'
        kind = item['type_label'] or ('单格' if item['cell_count'] == 1 else '?')
        value = item['resonance']['observed_value']
        awakening = (f'  觉醒{item["awakening_level"] if item["awakening_level"] is not None else "?"}'
                     if 'awakening_level' in item and item['quality'] == 'red' else '')
        objects.append({'id': item['id'], 'kind': 'equipment', 'cells': item['cells'],
                        'title': f'{element}/{kind}/{item["quality_label"]} {item["cell_count"]}格',
                        'subtitle': f'共鸣 {value if value is not None else "?"}{awakening}  {item["status"]}'})
    for cell in result['cells']:
        if cell['state'] != 'occupied':
            objects.append({'id': f'C{cell["row"]}-{cell["col"]}', 'kind': cell['state'],
                            'cells': [[cell['row'], cell['col']]],
                            'title': config['labels']['cell_state'].get(cell['state'], '未确定'),
                            'subtitle': f'第{cell["row"]}行 第{cell["col"]}列'})
    for item in objects:
        item['parts'] = source_parts(item['cells'], indexed)
        boxes = [p['source_pixels'] for p in item['parts']]
        item['source_pixels'] = [min(b[0] for b in boxes), min(b[1] for b in boxes),
                                 max(b[2] for b in boxes), max(b[3] for b in boxes)]
        cell_boxes = [p['source_pixels'] for p in item['parts'] if p['kind'] == 'cell']
        item['source_centroid'] = [sum((b[d]+b[d+2])/2 for b in cell_boxes)/len(cell_boxes) for d in (0,1)]
    margin = options['separation_pixels']
    for step in range(options['max_scale_steps']):
        scale = options['initial_scale'] + step*options['scale_step']
        boxes_by_object = []
        for item in objects:
            dx,dy = [round((scale-1)*v) for v in item['source_centroid']]
            item['translation'] = [dx,dy]
            boxes_by_object.append([[l+dx,t+dy,r+dx,b+dy] for l,t,r,b in (p['source_pixels'] for p in item['parts'])])
        if not any(overlap(a,b,margin) for i,aa in enumerate(boxes_by_object)
                   for bb in boxes_by_object[i+1:] for a in aa for b in bb):
            break
    else:
        raise ValueError('Cannot separate equipment within configured explosion scale budget')
    boxes = [box for group in boxes_by_object for box in group]
    offset = [options['padding']-min(b[0] for b in boxes),
              options['padding']+options['heading_height']-min(b[1] for b in boxes)]
    diagram_right = max(b[2] for b in boxes)+offset[0]+options['padding']
    height = max(max(b[3] for b in boxes)+offset[1]+options['padding'],
                 options['heading_height']+len(objects)*options['legend_line_height']*2+options['padding'])
    width = diagram_right+options['legend_width']
    canvas = np.full((height,width,3),options['background_rgb'],dtype='uint8')
    target_boxes = []
    for item in objects:
        dx,dy = item['translation'] = [item['translation'][d]+offset[d] for d in (0,1)]
        item['target_centroid'] = [item['source_centroid'][d]+item['translation'][d] for d in (0,1)]
        for part in item['parts']:
            l,t,r,b = part['source_pixels']
            canvas[t+dy:b+dy,l+dx:r+dx] = image[t:b,l:r]
            target_boxes.append([l+dx,t+dy,r+dx,b+dy])
    picture = Image.fromarray(canvas)
    draw = ImageDraw.Draw(picture)
    font_path = Path(config['review']['font_file'])
    font = ImageFont.truetype(str(font_path),17) if font_path.is_file() else ImageFont.load_default(size=17)
    small = ImageFont.truetype(str(font_path),13) if font_path.is_file() else ImageFont.load_default(size=13)
    draw.text((options['padding'],14),f'{options.get("heading", "装备爆炸图")} / {result["status"]} / 原像素1:1；整件平移；位置展开×{scale:.2f}',font=font,fill='#202020')
    label_boxes = []
    for index,item in enumerate(objects):
        dx,dy = item['translation']
        l,t,r,b = item['source_pixels']
        w,h = options['label_width'],options['label_height']
        proposals = [[l+dx,t+dy-h-2,l+dx+w,t+dy-2], [l+dx,b+dy+2,l+dx+w,b+dy+2+h],
                     [l+dx-w-2,t+dy,l+dx-2,t+dy+h]]
        item['label_pixels'] = None
        for box in proposals:
            if box[0]<0 or box[1]<options['heading_height'] or box[2]>diagram_right:continue
            if any(overlap(box,other,1) for other in target_boxes+label_boxes):continue
            draw.text((box[0]+1,box[1]+1),item['id'],font=small,fill='#202020')
            item['label_pixels'] = box
            label_boxes.append(box)
            break
        y = options['heading_height']+index*options['legend_line_height']*2
        origin = min(tuple(c) for c in item['cells'])
        draw.text((diagram_right,y),f'{item["id"]} [{origin[0]},{origin[1]}] {item["title"]}',font=small,fill='#202020')
        draw.text((diagram_right,y+options['legend_line_height']),item['subtitle'],font=small,fill='#555555')
    layout = {'mode':'relative-position-explosion','width':width,'height':height,'objects':objects,
              'expansion_factor':round(scale,6),'separation_pixels':margin,'collision_free':True,
              'source_pixels_preserved':True,'same_equipment_transform':'integer-translation-only'}
    return np.asarray(picture),layout
