"""从截图字节执行识别和归档，供 Web 和 QQ Bot 共用。"""

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import cv2
from PIL import Image

from ..board_recognition.awakening_notice import blocked_message
from ..common.io import read_image
from .pipeline import recognize


class ScreenshotDecodeError(ValueError):
    """输入无法解码为截图。"""


class ScreenshotArchiveError(OSError):
    """识别完成后的原图归档失败。"""


@dataclass
class ScreenshotAnalysis:
    document: dict
    started: float
    input_ms: float


def analyze_screenshot(content, catalog, archive):
    """识别并归档原图，返回可用于再次求解的识别文档。"""
    started = perf_counter()
    try:
        with TemporaryDirectory(prefix="laozu-screenshot-") as directory:
            screenshot = Path(directory) / "screenshot"
            screenshot.write_bytes(content)
            image = cv2.cvtColor(read_image(screenshot), cv2.COLOR_BGR2RGB)
    except (OSError, ValueError, cv2.error, Image.DecompressionBombError) as error:
        raise ScreenshotDecodeError("无法读取截图，请选择方向正常的 JPEG 或 PNG 原图。") from error
    decoded = perf_counter()
    document = recognize(image, catalog)
    recognized = perf_counter()
    try:
        notice = document["board"].get("awakening_notice")
        document["image"]["sha256"] = archive.add(content, illegal=bool(blocked_message(notice)))
    except OSError as error:
        raise ScreenshotArchiveError("无法将截图保存到 Screenshot 目录。") from error
    finished = perf_counter()
    return ScreenshotAnalysis(document, started, round(1000 * (decoded - started + finished - recognized), 2))
