"""单图和截图全集批处理入口。

< Last Update @ 2026-11-30 16:34:55 >

CHANGELOG
    - 2026-11-29 复用可独立调用的识别标注绘制。
    - 2026-11-28 单图和批量支持导出棋盘内装备爆炸图。
    - 2026-11-28 在标注图和批量统计提示低置信度格。
    - 2026-11-27 保存逐图识别结果、批量统计和可核对的原图标注。
"""
import argparse
from collections import Counter
from pathlib import Path
import sys

import cv2

from ..board_recognition.awakening_notice import blocked_message
from ..common.catalog import Catalog, DEFAULT_CATALOG
from .explosion import overlay, render_equipment_explosion
from ..common.io import read_image, write_json, write_png
from .pipeline import recognize
from ..common.screenshot_archive import EXAMPLE_SCREENSHOTS_DIR, ILLEGAL_SCREENSHOTS_DIR, IMAGE_EXTENSIONS, archive_screenshot
from ..common.screenshot_archive import SCREENSHOTS as DEFAULT_INPUT


def run_file(path, output, catalog, render, *, explosion=False):
    """处理一张原图，保存结果并返回精简的统计记录。

    < Last Update @ 2026-11-30 16:34:55 >

    CHANGELOG
        - 2026-11-30 先将通过解码的原图去重归档。
        - 2026-11-28 可导出按装备展开的原图裁片和布局数据。
        - 2026-11-27 对原图及 APK 清单保留哈希。
    """
    output.mkdir(parents=True, exist_ok=True)
    image = read_image(path)
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    result = recognize(rgb, catalog)
    illegal = bool(blocked_message(result["board"].get("awakening_notice")))
    digest = archive_screenshot(path.read_bytes(), path, illegal=illegal)
    result["image"].update(path=str(path.resolve()), sha256=digest)
    if explosion and result["board"]["board"] is not None:
        picture, layout = render_equipment_explosion(rgb, result)
        write_png(output / "explosion.png", cv2.cvtColor(picture, cv2.COLOR_RGB2BGR))
        result["explosion_layout"] = layout
    write_json(output / "recognition.json", result)
    if render:
        write_png(output / "overlay.png", overlay(image, result))
    return result_row(result)


def result_row(result):
    """提取单图计数和状态，供批量统计与独立复核使用。

    < Last Update @ 2026-11-28 22:47:30 >

    CHANGELOG
        - 2026-11-28 批量保留结构校核和装备校核结果。
        - 2026-11-28 统计单图低置信度格数。
        - 2026-11-27 集中单图统计字段。
    """
    verification = result["verification"]
    row = {"status": result["status"], "verification": verification["status"],
           "verification_errors": verification["errors"],
           "structural_verification": verification.get("structural_status", verification["status"]),
           "equipment_verification": verification.get("equipment_status", verification["status"]),
           "equipment_verification_issues": verification.get("equipment_issues", []),
           "geometry": result["board"].get("geometry_status", result["board"]["status"]),
           "board": result["board"]["status"],
           "cells": dict(Counter(cell["state"] for cell in result["board"]["cells"])),
           "low_confidence_cells": sum(bool(cell.get("state_low_confidence")) for cell in result["board"]["cells"]),
           "timing_ms": result["timing_ms"]}
    for key in ("inside", "outside"):
        phase = result[key]
        row[key] = {"status": phase["status"], "reasons": phase["reasons"], "equipment": len(phase["equipment"]),
                    "resolved": sum(item["equipment_id"] is not None for item in phase["equipment"]),
                    "item_issues": dict(Counter(reason for item in phase["equipment"] for reason in item["reasons"])),
                    "identity_methods": dict(Counter(item["identity_method"] for item in phase["equipment"]
                                                     if item["identity_method"] is not None))}
    return row


def summarize(rows, catalog):
    """聚合不同模块的覆盖和未决原因，保留逐图记录。

    < Last Update @ 2026-11-28 22:47:30 >

    CHANGELOG
        - 2026-11-28 汇总结构与装备校核状态。
        - 2026-11-28 汇总低置信度格数。
        - 2026-11-27 材料覆盖和截图输出状态单独列出。
    """
    processed = [row for row in rows if row["status"] != "error"]
    summary = {"input_count": len(rows), "results": dict(Counter(row["status"] for row in rows)),
               "geometry": dict(Counter(row["geometry"] for row in processed)),
               "board": dict(Counter(row["board"] for row in processed)),
               "low_confidence_cells": sum(row.get("low_confidence_cells", 0) for row in processed),
               "verification": dict(Counter(row["verification"] for row in processed)),
               "structural_verification": dict(Counter(row["structural_verification"] for row in processed)),
               "equipment_verification": dict(Counter(row["equipment_verification"] for row in processed)),
               "catalog_entries": len(catalog.entries),
               "catalog_missing_main_art": sum(g["images"]["main"]["status"] != "ok" for _, g in catalog.entries.values())}
    for key in ("inside", "outside"):
        parts = [row[key] for row in processed]
        reasons = Counter()
        methods = Counter()
        for part in parts:
            reasons.update(part["item_issues"])
            methods.update(part["identity_methods"])
        summary[key] = {"status": dict(Counter(part["status"] for part in parts)),
                        "equipment": sum(part["equipment"] for part in parts),
                        "resolved": sum(part["resolved"] for part in parts),
                        "item_issues": dict(reasons), "identity_methods": dict(methods)}
    return {**summary, "screenshots": rows}


def input_paths(root):
    """筛出截图库输入，跳过非法图与已有原件的示例副本。"""
    illegal_dir = DEFAULT_INPUT / ILLEGAL_SCREENSHOTS_DIR
    paths = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
                   and (root != DEFAULT_INPUT or not p.is_relative_to(illegal_dir)))
    if root == DEFAULT_INPUT:
        example_dir = root / EXAMPLE_SCREENSHOTS_DIR
        original_names = {path.name for path in paths if path.parent == root}
        paths = [path for path in paths if path.parent != example_dir or path.name not in original_names]
    return paths


def configure(parser, *, batch=False):
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--overlay", action="store_true")
    parser.add_argument("--explosion", action="store_true", help="导出棋盘内和上方待摆放装备的原像素爆炸图")
    if batch:
        parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT)
    else:
        parser.add_argument("--input", type=Path, required=True)
    parser.set_defaults(run=run, batch=batch, parser=parser)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m component.workflow", description="基于 APK 素材识别背包截图")
    commands = parser.add_subparsers(dest="command", required=True)
    configure(commands.add_parser("recognize", help="识别单张截图"))
    configure(commands.add_parser("batch", help="批量识别截图"), batch=True)
    args = parser.parse_args(argv)
    return args.run(args)


def run(args):
    """执行单图或递归批量识别，返回结果状态对应的退出码。"""
    destination = args.output_dir.resolve()
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        args.parser.error("请选择空输出目录")
    cv2.setNumThreads(1)
    try:
        catalog = Catalog(args.catalog)
        if not args.batch:
            row = run_file(args.input, destination, catalog, args.overlay, explosion=args.explosion)
            print(f'{args.input.name} {row["status"]}')
            return 0 if row["status"] == "ok" else 2
        root = args.input_dir.resolve()
        if root == destination or root in destination.parents:
            args.parser.error("批量输出目录须位于输入目录之外")
        paths = input_paths(root)
        if not paths:
            raise ValueError(f"目录中没有 JPEG 或 PNG {root}")
        rows = []
        for index, path in enumerate(paths, 1):
            relative = path.relative_to(root)
            try:
                row = run_file(path, destination / relative, catalog, args.overlay, explosion=args.explosion)
            except (ValueError, OSError, KeyError, cv2.error) as error:
                row = {"status": "error", "error": str(error)}
            rows.append({"path": relative.as_posix(), **row})
            print(f'[{index}/{len(paths)}] {row["status"]} {relative}', flush=True)
        write_json(destination / "summary.json", summarize(rows, catalog))
        if any(row["status"] == "error" for row in rows):
            return 1
        return 2 if any(row["status"] != "ok" for row in rows) else 0
    except (OSError, ValueError, KeyError, cv2.error) as error:
        print(str(error), file=sys.stderr)
        return 1
