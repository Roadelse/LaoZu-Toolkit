"""原图读取和 JSON／PNG 文件适配，不处理检测算法。

< Last Update @ 2026-10-13 10:44:00 >

CHANGELOG
  - 2026-10-13  实现颜色差识别及底板／间隙契约。
"""
from pathlib import Path
import json
import cv2
import numpy as np
from PIL import Image


def read_image(path):
    """解码 JPEG／PNG 原图，保留源尺寸及坐标口径。

    < Last Update @ 2026-10-13 10:44:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    path = Path(path)
    with Image.open(path) as im:
        if im.format not in ('JPEG', 'PNG'):
            raise ValueError('Only JPEG and PNG inputs are supported')
        if im.getexif().get(274, 1) not in (0, 1):
            raise ValueError('Non-default EXIF orientation is unsupported')
        if im.width * im.height > 80_000_000:
            raise ValueError('Image exceeds 80 megapixels')
        rgb = np.asarray(im.convert('RGB'))
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def write_json(path, document):
    """输出可审阅的 JSON，拒绝非有限数值。

    < Last Update @ 2026-10-13 10:44:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    Path(path).write_text(json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def write_png(path, image):
    """保存 PNG 原尺寸图片。

    < Last Update @ 2026-10-13 10:44:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    success, data = cv2.imencode('.png', image)
    if not success:
        raise OSError('PNG encoding failed')
    Path(path).write_bytes(data.tobytes())
