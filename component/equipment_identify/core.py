"""按棋盘格缝识别已部署装备并局部恢复冲突分组。

< Last Update @ 2026-12-03 13:32:45 >

CHANGELOG
    - 2026-12-01 单格原画投影取代整件候选重试。
    - 2026-11-29 用官方原画支持缺少格缝的整件分组。
    - 2026-11-29 对未解释占格逐轮复核原画、格缝与相邻分组。
    - 2026-11-28 在完整规则候选中核对被特效遮挡装备的可见格。
    - 2026-11-28 格缝连通对比使用 APK 底板色。
    - 2026-11-27 严格格缝分组复用旧算法，局部恢复使用官方占格和主图。
"""
from time import perf_counter

from ..board_recognition.range_verification import check_contract
from ..board_recognition.awakening_notice import BLOCKED
from ..board_recognition import tile_image
from .field_grouping import cell_readings, infer_fields
from ..common.identity import finish_item

MAX_COVER_VISITS = 30_000
FIELD_METHODS = frozenset({"fields_and_seams", "single_cell_art"})


def catalog_groups(cells, catalog):
    """枚举完全落在当前范围内的官方固定朝向格形。

    < Last Update @ 2026-11-29 00:27:00 >

    CHANGELOG
        - 2026-11-29 首轮和重试使用同一份候选格形。
    """
    for row, col in sorted(cells):
        for shape in catalog.shapes:
            first_col = shape[0][1]
            keys = tuple((row + dy, col + dx - first_col) for dy, dx in shape)
            if all(key in cells for key in keys):
                yield keys


def field_layout(image, indexed, catalog, tiles, readings):
    """独立复算角标、同品阶与原像素格缝的完整覆盖。

    < Last Update @ 2026-12-01 17:37:29 >

    CHANGELOG
        - 2026-12-01 识别和校核共用字段搜索与单格投影。
        - 2026-12-01 首格与末格统一通过整盘证据确定。
        - 2026-12-01 候选字段按整盘覆盖排序，逐步重排有歧义的共鸣末格。
        - 2026-11-30 提供识别和独立校核共用的字段覆盖入口。
    """
    cell_readings(tiles, catalog, readings)
    quality = {key: cell["quality_scores"] for key, cell in indexed.items()}
    if not indexed:
        return {}, {"full_covers": 0, "first_candidates": 0, "last_candidates": 0}
    return infer_fields(image, indexed, quality, readings, catalog, catalog_groups(indexed, catalog), tiles,
                        MAX_COVER_VISITS)


def identify(image, location, catalog):
    """按字段完成整盘覆盖，仅在同字段红装之间比较原画。

    < Last Update @ 2026-12-03 13:32:45 >

    CHANGELOG
        - 2026-12-03 遇到遮挡已部署装备的可觉醒提示时跳过识别。
        - 2026-12-05 格缝冲突继续用字段求解，保留未解释的占用格。
        - 2026-12-01 区分字段直接确认和单格原画裁决的装备。
        - 2026-11-30 先对整盘枚举字段覆盖，未决时再局部回查原画。
        - 2026-11-30 记录取样分组、候选搜索、冲突修复与觉醒读取耗时。
        - 2026-11-29 将原截图传给觉醒读数。
        - 2026-11-29 无格缝候选独立复核并缓存。
        - 2026-11-29 严格和弱格缝搜索后仍有冲突时，继续复核与重分组。
        - 2026-11-28 按棋盘给出的占用状态处理全部占用格。
        - 2026-11-28 严格和宽松连通检查统一使用底板精灵颜色。
        - 2026-11-27 像素支持充分时可修复误合并及漏连，保留未解释占格。
    """
    if (location.get("awakening_notice") or {}).get("blocked_cells"):
        return {"status": "not_run", "equipment": [], "reasons": [BLOCKED]}
    if not location["board"]:
        return {"status": "not_run", "equipment": [], "reasons": ["NO_BOARD_GEOMETRY"]}
    start = perf_counter()
    contract = check_contract(dict(location, status="ok"), image.shape[1], image.shape[0])
    if contract:
        raise ValueError("棋盘几何无效 " + ", ".join(contract))
    cells = location["cells"]
    indexed = {(c["row"], c["col"]): c for c in cells if c["state"] == "occupied"}
    tiles = {key: tile_image(image, cell) for key, cell in indexed.items()}
    readings = {(key, "resonance"): cell["state_badge_reading"] for key, cell in indexed.items()
                if cell.get("state_badge_reading") is not None}
    prepared = perf_counter()
    placements, field_search = field_layout(image, indexed, catalog, tiles, readings)
    matched = perf_counter()
    recovery_ms = field_search.get("recovery_ms", 0.)
    final_search = field_search.get("field_recovery_search", field_search)
    unexplained = set(indexed) - {key for keys in placements for key in keys}

    items = []
    ownership = {}
    groups = sorted([*placements, *((key,) for key in unexplained)])
    for number, keys in enumerate(groups, 1):
        item = placements.get(keys)
        if item is None:
            key = keys[0]
            item = {"equipment_id": None, "identity_method": None, "group_supported": False,
                    "shape": [[0, 0]], "evidence_score": 0., "quality_scores": indexed[key]["quality_scores"],
                    "observed": {kind: readings[key, kind] for kind in ("element", "resonance")},
                    "compatible_ids": [], "candidates": [], "candidate_count": 0,
                    "reasons": ["EQUIPMENT_ID_UNRESOLVED", "UNRESOLVED_GROUPING"]}
        identifier = f"I{number:03}"
        items.append(finish_item(item, identifier, [indexed[key] for key in keys], image, catalog))
        ownership.update(dict.fromkeys(keys, identifier))

    reasons = sorted({reason for item in items for reason in item["reasons"]})
    if unexplained and (field_search.get("truncated") or final_search.get("truncated")):
        reasons.append("GROUPING_SEARCH_TRUNCATED")
    result = {"status": "partial" if reasons else "ok", "equipment": items, "reasons": reasons,
              "cell_ownership": [{"row": row, "col": col, "instance_id": ownership[row, col]}
                                 for row, col in sorted(ownership)],
              "grouping": {
                  "fields_confirmed": sorted(k for k, v in placements.items() if v["identity_method"] == "fields_and_seams"),
                  "field_art_confirmed": sorted(k for k, v in placements.items() if v["identity_method"] == "single_cell_art"),
                  "recovered": [],
                  "field_search": field_search, "unexplained": sorted(unexplained),
                  "search": final_search,
              }}
    result["profile_ms"] = {
        "preparation": round(1000 * (prepared - start), 2),
        "matching": round(max(0., 1000 * (matched - prepared) - recovery_ms), 2),
        "recovery": recovery_ms,
        "finalization": round(1000 * (perf_counter() - matched), 2),
    }
    return result
