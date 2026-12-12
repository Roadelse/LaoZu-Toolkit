"""统一原图的坐标取整和像素裁片。"""

import math


def pixel_box(bounds, relative=(0, 0, 1, 1)):
    """根据浮点单元格边界选取像素中心，不修改原图网格。

    < Last Update @ 2026-10-17 23:13:19 >

    CHANGELOG
      - 2026-10-16  与棋盘模块共用半开边界取整口径。
    """
    l, t, r, b = (bounds[k] for k in ('left', 'top', 'right', 'bottom')) if isinstance(bounds, dict) else bounds
    a, c, d, e = relative
    return tuple(math.ceil(v-.5) for v in (l+a*(r-l), t+c*(b-t), l+d*(r-l), t+e*(b-t)))


def crop(image, bounds, relative=(0, 0, 1, 1)):
    """直接裁取 RGB 原像素，拒绝越界及空区域。

    < Last Update @ 2026-10-17 23:13:19 >

    CHANGELOG
      - 2026-10-16  仅匹配特征允许后续重采样。
    """
    l, t, r, b = pixel_box(bounds, relative)
    if not (0 <= l < r <= image.shape[1] and 0 <= t < b <= image.shape[0]):
        raise ValueError('Invalid image crop')
    return image[t:b, l:r]
