"""从原生识别入口导出全量截图对照。2026-12-02"""

from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import sys

import cv2

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from component.board_recognition.awakening_notice import blocked_message
from component.common.catalog import Catalog
from component.common.geometry import pixel_box
from component.common.io import read_image
from component.workflow import recognize


def initialize():
    """每个进程复用 APK 模板目录。"""
    global catalog
    cv2.setNumThreads(1)
    catalog = Catalog()


def reference(path):
    """导出浏览器应复现的状态、原图坐标与装备结果。"""
    result = recognize(cv2.cvtColor(read_image(path), cv2.COLOR_BGR2RGB), catalog)
    board = result["board"]

    def signature(item):
        return [item["equipment_id"], item["awakening"]["level"]]

    inside = [[*signature(item), sorted(item["cells"])] for item in result["inside"]["equipment"]]
    outside = [{"id": item["equipment_id"], "awakening": item["awakening"]["level"],
                "shape": item["shape"], "cells": [pixel_box(cell["bounds"]) for cell in item["cell_geometry"]],
                "art_cells": item["art_cells"], "method": item["identity_method"]}
               for item in result["outside"]["equipment"]]
    return {
        "name": path.name,
        "bounds": pixel_box(board["board"]["bounds"]) if board["board"] else None,
        "cells": [[cell["state"], pixel_box(cell["bounds"])] for cell in board["cells"]],
        "inside": inside,
        "outside": outside,
        "outside_status": result["outside"]["status"],
        "awakening_notice": board.get("awakening_notice"),
        "notice_reason": blocked_message(board.get("awakening_notice")),
        "inside_recovered": [item["equipment_id"] for item in result["inside"]["equipment"]
                             if item["identity_method"] == "single_cell_recovery"],
        "can_optimize": result["verification"]["status"] == "pass",
    }


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "Screenshot"
    paths = sorted(p for p in folder.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    if not paths:
        raise SystemExit("没有可用于回归的 JPEG 或 PNG 截图")
    with ProcessPoolExecutor(max_workers=min(len(paths), 4), initializer=initialize) as pool:
        for record in pool.map(reference, paths):
            print(json.dumps(record, ensure_ascii=False), flush=True)
