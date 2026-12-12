"""对已识别的背包求解并生成可用于 CLI 或应用的结果。

< Last Update @ 2026-12-04 00:23:54 >

CHANGELOG
    - 2026-11-29 提供与命令行、应用界面独立的优化入口。
"""

import math
import time

from .scoring import OBJECTIVES, SCORE_SCALE, compile_scoring, evaluate, load_scene
from .search import PACK_ITEM_RESONANCE_WEIGHT, deep, heuristic, pack


def layout_report(scene, scoring, choices):
    """输出可重建棋盘的格坐标、实例和四项分数。

    < Last Update @ 2026-12-02 13:16:00 >

    CHANGELOG
        - 2026-12-02 记录被实际占用的扩展格，并保留其余锁格。
        - 2026-11-30 按输出坐标复核目标格可用性和占用冲突。
        - 2026-11-29 保留未装入清单和原始实例编号。
    """
    grid = [["." if scene.available & (1 << (row * scene.cols + col)) else "#"
             for col in range(scene.cols)] for row in range(scene.rows)]
    placements = []
    unplaced = []
    expanded_cells = []
    for item, choice in zip(scene.items, choices, strict=True):
        entry = {"instance_id": item.instance_id, "equipment_id": item.equipment_id,
                 "name": item.name, "source": item.source, "awakening": item.awakening}
        if choice < 0:
            unplaced.append(entry)
            continue
        cells = item.placements[choice].cells
        for row, col in cells:
            if not (1 <= row <= scene.rows and 1 <= col <= scene.cols):
                raise ValueError(f"装备 {item.instance_id} 的目标格 {row} 行 {col} 列不可放置")
            cell = grid[row - 1][col - 1]
            bit = 1 << ((row - 1) * scene.cols + col - 1)
            if cell == "#" and scene.expandable & bit:
                expanded_cells.append((row, col))
            elif cell != ".":
                raise ValueError(f"装备 {item.instance_id} 的目标格 {row} 行 {col} 列不可放置")
            grid[row - 1][col - 1] = item.instance_id
        placements.append({**entry, "cells": cells})
    scores = {objective: evaluate(scene, compiled, choices) for objective, compiled in scoring.items()}
    return {"occupied_cells": scores["resonance"][1], "equipment_count": len(placements),
            "scores": {objective: result[0] / SCORE_SCALE for objective, result in scores.items()},
            "grid": grid, "placements": placements, "unplaced": unplaced, "expanded_cells": sorted(expanded_cells)}


def optimize(recognition, catalog, mode, objective, seconds, seed, *,
             hidden=(), additions=(), expansion_budget=0, fill_first=False, unlocked_cells=(), on_progress=None):
    """优化已校核的识别结果，并按相同模型复算前后布局。

    < Last Update @ 2026-12-04 00:23:54 >

    CHANGELOG
        - 2026-12-04 区分截图容量、手动解锁格与自动扩展格。
        - 2026-12-03 支持最优模式先最大化占格数，再最大化所选指标。
        - 2026-12-02 提供放全优先的装入流程，扩格只根据可行性逐级放开。
        - 2026-12-02 传入扩格预算并返回当前方案的有效容量。
        - 2026-11-30 复用同一计分和布局校核生成搜索进度及最终结果。
        - 2026-11-29 接收应用的装备参与范围和新增实例。
        - 2026-11-29 保存深度模式可证上界及估算条件。
    """
    if mode not in ("quick", "deep", "pack") or (mode != "deep" and objective != "resonance"):
        raise ValueError("快速与装入模式展示共鸣，最优模式可选择共鸣、攻、防或血")
    if type(fill_first) is not bool or (fill_first and mode != "deep"):
        raise ValueError("优先满格仅用于最优模式，且应为布尔值")
    if expansion_budget and mode != "pack":
        raise ValueError("扩格仅用于查找全装方案")
    if not math.isfinite(seconds) or not .01 <= seconds <= 3600:
        raise ValueError("搜索预算应为 0.01～3600 秒")
    start = time.monotonic()
    scene = load_scene(recognition, catalog, hidden=hidden, additions=additions,
                       expansion_budget=expansion_budget, unlocked_cells=unlocked_cells)
    models = {name: compile_scoring(scene, name) for name in OBJECTIVES}
    selected = models[objective]
    base_report = {
        "schema_version": 1, "mode": mode, "objective": objective, "fill_first": fill_first,
        "scoring_model": "apk_equipment_additive_v1",
        "ordering": {
            "quick": ["occupied_cells", "score"],
            "deep": ["occupied_cells", "score"] if fill_first else ["score", "occupied_cells"],
            "pack": ["all_equipment", "fewest_expanded_cells", "higher_grade_counts",
                     "occupied_cells", "weighted_resonance_and_count"],
        }[mode],
        "image": recognition["image"],
        "board": {"rows": scene.rows, "cols": scene.cols,
                  "original_available_cells": scene.available.bit_count() - len(unlocked_cells),
                  "unlocked_cells": sorted(map(tuple, unlocked_cells)),
                  "expansion_budget": scene.expansion_budget},
        "before": layout_report(scene, models, tuple(item.original for item in scene.items)),
        "teacher_star_estimates": scene.teachers, "warnings": scene.warnings,
    }

    if mode == "pack":
        base_report["packing_item_resonance_weight"] = PACK_ITEM_RESONANCE_WEIGHT

    def report(result):
        upper = None if result.upper_score is None else result.upper_score / SCORE_SCALE
        after = layout_report(scene, models, result.choices)
        return {
            **base_report, "after": after,
            "board": {**base_report["board"], "available_cells": scene.available.bit_count() + len(after["expanded_cells"])},
            "search": {"status": result.status, "proven_optimal": result.status == "optimal",
                       "minimum_expansion_proven": result.status == "packing_complete",
                       "score_upper_bound": upper, "time_limit_seconds": seconds,
                       "elapsed_seconds": round(time.monotonic() - start, 4),
                       "heuristic_trials": result.trials, "nodes": result.nodes, "seed": seed},
        }

    def publish(result):
        on_progress(report(result))

    progress = publish if on_progress is not None else None
    if mode == "pack":
        result = pack(scene, seconds, seed, scoring=selected, on_progress=progress)
    elif mode == "deep":
        result = deep(scene, selected, seconds, seed, fill_first=fill_first, on_progress=progress)
    else:
        result = heuristic(scene, selected, seconds, seed, on_progress=progress)
    return report(result)
