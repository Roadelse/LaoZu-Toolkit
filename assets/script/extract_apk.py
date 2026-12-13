#!/usr/bin/env python3
"""从解包目录生成可供装备检索使用的版本化资源清单。
< Last Update @ 2026-11-29 17:40:00 >

CHANGELOG
    - 2026-11-28 移除截图补录入口，按 APK 验证星级与觉醒配置。
    - 2026-11-27 支持按 APK 清单补齐官方按需资源，修正截图参考路径。
    - 2026-11-26 增加命令行提取与可重复更新入口。
"""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
from xml.etree.ElementTree import ParseError

ASSETS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ASSETS.parent))

from component.common.asset_images import asset_lock, image_paths, read_asset_catalog
from component.common.equipment_groups import similar_red_groups

from apk_resources import ApkResources
from board_ui import board_images
from equipment_data import AWAKENING_LEVELS, REQUIRED_TABLES, STAR_LEVELS, collect_equipment
from image_exports import Output, equipment_images
from web_bundles import download_missing


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """解析解包路径、输出路径和同版本资源包选项。
    < Last Update @ 2026-11-28 13:27:00 >

    CHANGELOG
        - 2026-11-28 移除截图补录选项。
        - 2026-11-27 新增官方按需资源下载开关。
        - 2026-11-26 解析解包路径、输出路径和可选的本地补充来源。
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("apk_dir", type=Path, help="APK 解包根目录或里面的 assets/data")
    parser.add_argument("--output", type=Path, default=ASSETS,
                        help="输出目录，默认 assets/")
    parser.add_argument("--extra-bundles", type=Path, action="append", default=[],
                        help="同版本资源包目录，递归读取，可重复提供")
    parser.add_argument("--download-missing", action="store_true",
                        help="从 APK 指定的官方地址补全当前版本缺失的装备图像包")
    parser.add_argument("--cell-size", type=int, default=128, help="逐格 PNG 的视图边长，默认 128 像素")
    parser.add_argument("--require-complete", action="store_true", help="有缺包或未解析字段时退出 2")
    args = parser.parse_args(argv)
    if not 32 <= args.cell_size <= 1024:
        parser.error("--cell-size 必须介于 32 和 1024")
    return args


def load_acoppo_assets(output_dir):
    """保存现有机缘页面素材，背包提取时沿用同一份图片。"""
    for root in dict.fromkeys((output_dir.resolve(), ASSETS)):
        catalog = root / "catalog.json"
        if not catalog.is_file():
            continue
        document = json.loads(read_asset_catalog(catalog))
        if acoppo := document.get("acoppo"):
            images = {path: (root / path).read_bytes() for path in image_paths(acoppo)}
            return acoppo, images
    return None, {}


def run(args: argparse.Namespace, acoppo, acoppo_images) -> bool:
    """提取配置及图像，返回清单是否还有缺项。
    < Last Update @ 2026-11-29 17:40:00 >

    CHANGELOG
        - 2026-11-29 验收红装觉醒档位的效果引用。
        - 2026-11-28 检查红装星级与觉醒配置档位。
        - 2026-11-27 在输出前下载并记录同版本图像包。
        - 2026-11-26 生成内容寻址资源和检索清单。
    """
    apk = ApkResources(args.apk_dir, args.extra_bundles)
    tables = apk.tables(REQUIRED_TABLES, set())
    equipment, glossary, excluded = collect_equipment(tables)
    records = [grade for family in equipment for grade in family["grades"]]
    web_inputs = {}
    if args.download_missing:
        names = {name for grade in records for name in grade["sprite_names"].values() if name}
        web_inputs = download_missing(apk, names, ASSETS / ".local" / "web-bundles")
    output = Output(args.output)
    for path, content in acoppo_images.items():
        target = args.output / path
        if not target.is_file():
            target.write_bytes(content)
    board = board_images(apk, output)
    grid = board["layout"]
    spacing = round(args.cell_size * grid["spacing"][0] / grid["cell_size"][0])
    entries = {grade["id"]: (family, grade) for family in equipment for grade in family["grades"]}
    art_ids = set().union(*similar_red_groups(entries))
    equipment_images(apk, output, equipment, art_ids, args.cell_size, spacing)

    statuses = Counter(entry["status"] for grade in records for entry in grade["images"].values())
    missing_bundles = sorted({entry["bundle"] for grade in records for entry in grade["images"].values()
                              if entry["status"] == "missing_bundle"})
    red = [family for family in equipment if family["kind"] == "red"]
    missing = {
        "image_bundles": missing_bundles,
        "star_config_ids": [family["id"] for family in red
                            if len(family["teacher_star_config"]) != 1 or any(
                                tuple(row["level"] for row in teacher["levels"]) != STAR_LEVELS
                                for teacher in family["teacher_star_config"])],
        "awakening_ids": [family["id"] for family in red
                          if tuple(row["level"] for row in family["awakening"]) != AWAKENING_LEVELS or any(
                              not row["description"] or not row["effects"] for row in family["awakening"])],
        "description_ids": [grade["id"] for grade in records if not grade["description"]],
        "tip_ids": [tip["id"] for tip in glossary.values() if not tip["description"]],
        "dynamic_glyphs": {key: markers["missing_digits"] for key, markers in board["markers"].items()
                           if markers.get("missing_digits")},
    }
    summary = {"equipment": len(equipment), "grades": len(records), "red": len(red),
               "terms": len(glossary), "image_statuses": dict(sorted(statuses.items())),
               "excluded_rows": len(excluded), "missing": missing}
    input_summary = {"resource_index_sha256": sha256(apk.index.read_bytes()).hexdigest(),
                     "table_bundles": sorted(apk.dependency_bundles(sorted(tables))),
                     "tables": sorted(tables)}
    if web_inputs:
        input_summary["web_bundles"] = web_inputs
    incomplete = any(missing.values()) or any(status != "ok" for status in statuses)
    document = {"schema_version": 1, "inputs": input_summary, "summary": summary,
                    "cell_art": {"origin": "top_left", "coordinates": "zero_based_row_col",
                                 "pixels": args.cell_size, "spacing": spacing,
                                 "mapping": "untrimmed_sprite_into_occupied_bounding_box"},
                    "equipment": equipment, "terms": glossary, "board": board, "excluded_rows": excluded}
    if acoppo is not None:
        document["acoppo"] = acoppo
    if icon := output.launcher_icon(apk.index.resolve().parents[2]):
        document["launcher_icon"] = icon
    output.catalog(document, prune=not incomplete)
    print(f"{len(equipment)} 件装备 / {len(records)} 条阶数记录，{len(glossary)} 个术语，新增 {output.written} 张图像")
    print(f"资源状态 {dict(statuses)}，清单 {args.output / 'catalog.json'}")
    if missing_bundles:
        print(f"待补资源包 {' '.join(missing_bundles)}")
    if missing["star_config_ids"] or missing["awakening_ids"]:
        print(f"待核对红装星级配置 {len(missing['star_config_ids'])} 件，觉醒 {len(missing['awakening_ids'])} 件")
    return incomplete


def main(argv: list[str] | None = None) -> int:
    """运行提取，向调用者返回成功、失败或完整性未通过的状态。
    < Last Update @ 2026-11-27 21:35:00 >

    CHANGELOG
        - 2026-11-27 报告 APK 更新配置解析失败。
        - 2026-11-26 运行提取，向调用者返回成功、失败或完整性未通过的状态。
    """
    args = parse_args(argv)
    try:
        acoppo, images = load_acoppo_assets(args.output)
        with asset_lock(args.output):
            missing = run(args, acoppo, images)
    except (OSError, ValueError, KeyError, IndexError, TypeError, ParseError, struct.error) as error:
        print(f"提取失败：{error}", file=sys.stderr)
        return 1
    return 2 if args.require_complete and missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
