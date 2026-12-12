"""每件装备独立的浮点单元格几何，不建立跨装备的公共网格。

< Last Update @ 2026-10-17 22:40:49 >

CHANGELOG
  - 2026-10-17  检索区按配置收窄，保持原图坐标并检验范围边界。
  - 2026-10-17  由左上角标所在格投影固定占格，保留凹形的实际角标格。
"""
import math

from ..common.geometry import pixel_box


def search_bounds(image_height, board_top, options):
    """将可配置纵向比例转为原图半开区间，并裁止于棋盘上边界。

    < Last Update @ 2026-10-17 22:40:49 >

    CHANGELOG
      - 2026-10-17  拒绝非法比例及空范围，不回退到全图检索。
    """
    top_fraction, bottom_fraction = options['search']['y_range']
    if not 0 <= top_fraction < bottom_fraction <= 1:
        raise ValueError('Invalid outside search y_range')
    top = round(image_height*top_fraction)
    bottom = min(round(image_height*bottom_fraction), math.floor(board_top))
    if top >= bottom:
        raise ValueError('Empty outside search region')
    return top, bottom


def anchor_cell(left, top, width, height):
    """构造候选角标所在格，像素范围仍沿用原图浮点坐标。

    < Last Update @ 2026-10-17 22:40:49 >

    CHANGELOG
      - 2026-10-17  不将位置吸附到棋盘原点或整数倍坐标。
    """
    return {'row': 1, 'col': 1, 'width': width, 'height': height,
            'bounds': {'left': left, 'top': top, 'right': left+width, 'bottom': top+height}}


def project_cells(shape, anchor, gap_x, gap_y):
    """由实际顶行最左占格反推各格，行列以本件外接范围从1开始。

    < Last Update @ 2026-10-17 22:40:49 >

    CHANGELOG
      - 2026-10-17  顶格位于第二列的J形也不把空角当作角标位置。
    """
    first_row, first_col = min(shape)
    width, height = anchor['width'], anchor['height']
    left, top = anchor['bounds']['left'], anchor['bounds']['top']
    cells = []
    for row, col in shape:
        cell = anchor_cell(left+(col-first_col)*(width+gap_x), top+(row-first_row)*(height+gap_y), width, height)
        cell.update(row=row+1, col=col+1)
        cells.append(cell)
    return cells


def in_region(cell, width, height, top=0):
    """拒绝越过截图或上方搜索范围的格子。

    < Last Update @ 2026-10-17 22:40:49 >

    CHANGELOG
      - 2026-10-17  先检查整数切片，避免局部角标读取负索引。
    """
    l, t, r, b = pixel_box(cell['bounds'])
    return 0 <= l < r <= width and top <= t < b <= height
