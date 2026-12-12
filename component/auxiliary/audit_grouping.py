"""从整个 Screenshot 图集的原始像素反查跨分组的官方装备摆法。

< Last Update @ 2026-11-29 01:06:00 >

CHANGELOG
    - 2026-11-29 枚举现有装备的完整合并以及跨边界的角标相容摆法。
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

import cv2

from component.common.screenshot_archive import SCREENSHOTS
from component.workflow.cli import input_paths
from component.board_recognition import tile_image
from component.common.catalog import Catalog
from component.equipment_identify import catalog_groups
from component.common.evidence import art_error, artwork_agreement, read_marker, read_number
from component.common.identity import normalize
from component.common.io import read_image


def audit_board(image, document, catalog):
    """独立读取原图角标和原画，枚举跨越已提交边界的配置格形。

    < Last Update @ 2026-11-29 01:06:00 >

    CHANGELOG
        - 2026-11-29 完整合并始终比较全部同形原画，包括两端角标被遮挡的候选。
    """
    items = document["inside"]["equipment"]
    counts = Counter(items=len(items))
    issues = []
    grid = {(c["row"], c["col"]): tile_image(image, c) for c in document["board"]["cells"]
            if c["state"] == "occupied"}
    owners = {tuple(key): index for index, item in enumerate(items) for key in item["cells"]}
    if (grid.keys() != owners.keys() or len(grid) != sum(len(i["cells"]) for i in items)
            or document["inside"]["grouping"]["unexplained"]):
        issues.append({"reason": "unverified_ownership"})
    element = {key: read_marker(tile, catalog, "element")["value"] for key, tile in grid.items()}
    resonance = {key: read_number(tile, catalog)["value"] for key, tile in grid.items()}
    starts, ends = set(), set()
    for item in items:
        keys = list(map(tuple, item["cells"]))
        identifier = item["equipment_id"]
        if (identifier not in catalog.entries or not item["group_supported"]
                or identifier not in catalog.shapes.get(normalize(keys), ())):
            issues.append({"cells": keys, "reason": "unverified_item"})
            continue
        family, grade = catalog.entries[identifier]
        if element[keys[0]] == family["element"]:
            starts.add(keys[0])
        if resonance[keys[-1]] == grade["resonance"]:
            ends.add(keys[-1])
        if keys[0] not in starts and keys[-1] not in ends:
            issues.append({"cells": keys, "reason": "both_endpoints_unverified"})
    for keys in catalog_groups(grid, catalog):
        indices = {owners.get(key) for key in keys}
        if len(indices) < 2 or None in indices:
            continue
        counts["cross_boundary_placements"] += 1
        shape = normalize(keys)
        candidates = catalog.shapes[shape]
        whole = sum(len(items[i]["cells"]) for i in indices) == len(keys)
        extra_marker = bool(starts.intersection(keys[1:]) or ends.intersection(keys[:-1]))
        if whole:
            counts["whole_unions"] += 1
            if extra_marker:
                counts["whole_unions_with_internal_marker"] += 1
            else:
                issues.append({"cells": keys, "reason": "union_without_internal_marker"})
        else:
            if extra_marker:
                continue
            candidates = [i for i in candidates if element[keys[0]] == catalog.entries[i][0]["element"]
                          and resonance[keys[-1]] == catalog.entries[i][1]["resonance"]]
            if not candidates:
                continue
            counts["partial_overlaps_checked_against_art"] += 1
        tiles = dict(zip(shape, (grid[k] for k in keys), strict=True))
        for identifier in candidates:
            counts["candidate_art_comparisons"] += 1
            art = catalog.art(identifier)
            error = art_error(tiles, art)
            agreement = artwork_agreement(tiles, art)
            # 单独检验原画的绝对支持，角标不会排除完整合并的原画挑战。
            visible = agreement and agreement["fraction"] >= .40 and sum(
                fraction >= .40 for fraction in agreement["cell_fractions"]) >= 2
            if (error is not None and error <= 44.) or visible:
                issues.append({"cells": keys, "equipment_id": identifier, "rmse": error,
                               "agreement": agreement, "reason": "competing_art", "whole_union": whole})
    return {"counts": dict(counts), "issues": issues}


def main():
    """校验输入覆盖面并输出逐图审计结果，有反例时返回失败。

    < Last Update @ 2026-11-29 01:06:00 >

    CHANGELOG
        - 2026-11-29 对原图及本次清单验证哈希，检查整套批量结果。
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("results", type=Path, help="含逐图 recognition.json 的全量输出目录")
    parser.add_argument("--input-dir", type=Path, default=SCREENSHOTS, help="与批量识别时的输入目录一致")
    args = parser.parse_args()
    root = args.input_dir.resolve()
    catalog = Catalog()
    cv2.setNumThreads(1)
    counts, reports = Counter(), {}
    for path in input_paths(root):
        name = path.relative_to(root).as_posix()
        document = json.loads((args.results / name / "recognition.json").read_bytes())
        if (hashlib.sha256(path.read_bytes()).hexdigest() != document["image"]["sha256"]
                or catalog.sha256 != document["catalog"]["sha256"]):
            raise ValueError(f"原图或清单哈希与识别输出不符 {name}")
        report = audit_board(cv2.cvtColor(read_image(path), cv2.COLOR_BGR2RGB), document, catalog)
        reports[name] = report
        counts.update(report["counts"])
        counts["issues"] += len(report["issues"])
    if not reports:
        raise ValueError("缺少截图")
    summary = {"images": len(reports), **counts}
    (args.results / "grouping-audit.json").write_text(json.dumps(
        {"summary": summary, "screenshots": reports}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return int(bool(counts["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
