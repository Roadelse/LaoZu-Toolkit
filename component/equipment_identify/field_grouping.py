"""用首末角标、品阶与原像素格缝证实装备占位。

< Last Update @ 2026-12-11 22:39:12 >

CHANGELOG
    - 2026-12-01 完整覆盖也复核有相容装备支持的共鸣。
    - 2026-12-01 从冲突格投影原画候选，和字段候选联合覆盖。
    - 2026-12-01 用软性首末格位置证据与覆盖搜索统一决定装备分组。
    - 2026-12-01 联合排序角标与原图格缝，单格区分同字段配置。
    - 2026-11-30 支持按原缝和首末角标直接核对整盘。
"""

from collections import defaultdict
from itertools import combinations
from statistics import median
from time import perf_counter

import numpy as np

from ..common.catalog import GRADES, similar_red_groups
from ..common.evidence import art_cell_errors, art_weight, read_marker, read_number
from ..common.identity import normalize
from ..common.geometry import pixel_box
from .recovery import spanning_links

# 这些是角标提供候选证据的绝对下界，近分候选仍参加覆盖排序。
FIELD_SCORE_FLOORS = {"element": .83, "type": .82, "resonance": .60}


def cell_readings(tiles, catalog, readings):
    """共享逐格角标读数，型号、颜色和位置仍需通过整图核对。

    < Last Update @ 2026-12-01 16:38:22 >

    CHANGELOG
        - 2026-12-01 延后类别取样至合法格形候选。
        - 2026-11-30 为整盘候选共用独立角标读数。
    """
    for key, tile in tiles.items():
        for kind in ("element", "resonance"):
            if (key, kind) not in readings:
                read = read_number(tile, catalog) if kind == "resonance" else read_marker(tile, catalog, kind)
                readings[key, kind] = read


def seam_evidence(image, indexed, background):
    """在原图的完整格缝上测量连续的异色支持度。

    < Last Update @ 2026-12-01 16:38:22 >

    CHANGELOG
        - 2026-12-01 为全部占用邻格保留原始格缝证据。
        - 2026-11-30 在原始格缝上计算依赖本图颜色分布的连续证据。
    """
    strips = {}
    for row, col in sorted(indexed):
        a = row, col
        here = indexed[a]["bounds"]
        for b in ((row, col + 1), (row + 1, col)):
            if b not in indexed:
                continue
            there = indexed[b]["bounds"]
            vertical = b[0] == row
            bounds = ((here["right"], here["top"], there["left"], here["bottom"]) if vertical else
                      (here["left"], here["bottom"], here["right"], there["top"]))
            left, top, right, bottom = pixel_box(bounds)
            crop = image[top:bottom, left:right]
            if crop.size == 0:
                continue
            distances = np.linalg.norm(crop.astype(np.float32) - background, axis=2)
            # 短轴各像素共同支撑连接，所有长轴位置都参与计分。
            strips[a, b] = distances.min(axis=1 if vertical else 0)
    typical = float(np.median(np.concatenate(list(strips.values())))) if strips else 0.
    return {key: float(np.mean(strip / (strip + typical + np.finfo(np.float32).eps)))
            for key, strip in strips.items()}


def choose_full_cover(candidates, occupied, max_visits):
    """遍历合法完整覆盖并按联合证据排序。

    < Last Update @ 2026-12-11 22:39:12 >

    CHANGELOG
        - 2026-12-11 记录无候选格和覆盖冲突的格子。
        - 2026-12-01 记录同分覆盖之间发生冲突的占格。
        - 2026-12-01 利用已访问前缀与逐格上界剪枝。
        - 2026-12-01 应用字段与格缝总分，不设竞争解最小分差。
    """
    by_cell = defaultdict(list)
    for candidate in candidates:
        candidate["score_per_cell"] = candidate["score"] / len(candidate["nodes"])
        for key in candidate["nodes"]:
            by_cell[key].append(candidate)
    for options in by_cell.values():
        options.sort(key=lambda candidate: candidate["score_per_cell"], reverse=True)

    best = ()
    best_rank = float("-inf")
    competing = ()
    prefixes = {}
    visits = complete = tied = 0
    pending = [(frozenset(occupied), (), 0.)]
    dead_end = None
    while pending and visits < max_visits:
        free, chosen, rank = pending.pop()
        visits += 1
        if rank < prefixes.get(free, float("-inf")):
            continue
        prefixes[free] = rank
        if not free:
            complete += 1
            if rank > best_rank:
                best, best_rank, tied = chosen, rank, 1
                competing = ()
            elif rank == best_rank:
                tied += 1
                competing = chosen
            continue
        keys = sorted(free)
        available = [[c for c in by_cell[key] if c["nodes"] <= free] for key in keys]
        options = min(available, key=len)
        if not options:
            if dead_end is None or len(free) < dead_end[0]:
                dead_end = (len(free), [key for key, choices in zip(keys, available, strict=True) if not choices])
            continue
        # 每格假设能独立取得匹配分最高的可用候选，得到剩余覆盖得分的上界。
        upper = rank + sum(choices[0]["score_per_cell"] for choices in available)
        if upper + 1e-9 < best_rank:
            continue
        for candidate in reversed(options):
            pending.append((free - candidate["nodes"], (*chosen, candidate), rank + candidate["score"]))

    search = {"visits": visits, "resolved_cells": len(occupied) if best else 0,
              "truncated": bool(pending), "full_covers": complete, "tied_best": tied}
    if not best and occupied:
        search["uncovered_cells"] = sorted(key for key in occupied if not by_cell[key])
        if dead_end and not search["uncovered_cells"]:
            search["conflict_cells"] = dead_end[1]
    if competing:
        placed = {(item["keys"], item["variants"][0]["id"]) for item in best}
        alternatives = {(item["keys"], item["variants"][0]["id"]) for item in competing}
        search["contested_cells"] = sorted({cell for cells, _ in placed ^ alternatives for cell in cells})
    return best, search


def rank_variants(shape, observed, relative_quality, catalog):
    """让角标候选和整件品阶共同决定目录配置。

    < Last Update @ 2026-12-05 02:17:51 >

    CHANGELOG
        - 2026-12-05 过滤绝对证据偏弱的读数，要求目录字段得到角标支持。
        - 2026-12-01 保留各候选角标的原始模板得分。
    """
    options = []
    supported = {kind: {value: score for value, score in reading["scores"].items()
                        if score >= FIELD_SCORE_FLOORS[kind]}
                 for kind, reading in observed.items()}
    elements = supported["element"]
    numbers = supported["resonance"]
    types = supported.get("type", {})
    for candidate in catalog.shapes.get(shape, ()):
        family, grade = catalog.entries[candidate]
        element, number = family["element"], grade["resonance"]
        if element not in elements or number not in numbers:
            continue
        compatible_types = [typ for typ in family["types"] if typ in types]
        if len(shape) > 1 and not compatible_types or len(shape) == 1 and family["types"]:
            continue
        typ = max(compatible_types, key=lambda kind: types.get(kind, 0.), default=None)
        color = GRADES[grade["grade"] - 1]
        fields = {"element": element, "resonance": number}
        if typ is not None:
            fields["type"] = typ
        # 单格没有类别角标，保留相同的评分基准。
        type_score = .85 if typ is None else types[typ]
        score = 2. * elements[element] + 3. * numbers[number] + 2. * type_score
        score += relative_quality[color]
        options.append({"id": candidate, "grade": grade, "fields": fields, "score": score})
    return sorted(options, key=lambda option: (-option["score"], option["id"]))


def same_red_fields(catalog, first, second):
    """核对两个目录配置的红装品阶、形状、属性、类别和共鸣。

    < Last Update @ 2026-12-05 02:26:22 >

    CHANGELOG
        - 2026-12-05 盘内、上方和原画入口共用同字段判定。
    """
    family, grade = catalog.entries[first]
    other, other_grade = catalog.entries[second]
    return (family["kind"] == other["kind"] == "red"
            and sorted(family["cells"]) == sorted(other["cells"])
            and family["element"] == other["element"]
            and grade["grade"] == other_grade["grade"] and grade["resonance"] == other_grade["resonance"]
            and bool(set(family["types"]) & set(other["types"])))


def single_cell_identity(tiles, catalog, identifiers):
    """用候选模板最容易区分的一格选择最相似的装备。

    < Last Update @ 2026-12-05 02:26:22 >

    CHANGELOG
        - 2026-12-05 只为确有歧义的同字段红装读取原画。
        - 2026-12-01 同字段同品阶 ID 使用同一格比对，素材缺失或完全平局时才扩展。
    """
    candidates = {identifier: catalog.entries[identifier] for identifier in identifiers}
    if not any(len(group) == len(candidates) for group in similar_red_groups(candidates)):
        return None
    templates = {identifier: catalog.art(identifier) for identifier in identifiers}
    if not all(templates.values()):
        return None
    first, last = min(tiles), max(tiles)
    distances = {}
    for key in tiles:
        patches = [(art[key][0], art_weight(art[key][1], key, first, last, .25)) for art in templates.values()]
        # 先比较离线模板来挑格，截图只与选中的同一格比对。
        distances[key] = min(float(np.sum(np.maximum(wa, wb) * np.mean((a - b) ** 2, axis=2)))
                             for (a, wa), (b, wb) in combinations(patches, 2))
    regions = []
    tied = list(identifiers)
    losses = {}
    for key in sorted(distances, key=distances.get, reverse=True):
        residuals = {identifier: art_cell_errors(tiles, templates[identifier], keys=(key,)) for identifier in tied}
        if not all(residuals.values()):
            continue
        regions.append(key)
        losses.update({identifier: float(np.sqrt(max(0., float(errors.min())) / mass))
                       for identifier, ((errors, mass),) in residuals.items()})
        best = min(losses[i] for i in tied)
        tied = [i for i in tied if losses[i] == best]
        if len(tied) == 1:
            break
    return (tied[0], regions, losses) if regions else None


def supported_resonance_cells(choices):
    """找出有完整字段支持的末格读数。

    < Last Update @ 2026-12-01 19:42:56 >

    CHANGELOG
        - 2026-12-01 保留有相容装备支持的共鸣，即使其他覆盖也能填满棋盘。
    """
    supported = set()
    for choice in choices:
        observed = {kind: marker["value"] for kind, marker in choice["observed"].items()
                    if marker["value"] is not None}
        if {"element", "resonance"} <= observed.keys() and any(
                all(variant["fields"].get(kind) == value for kind, value in observed.items())
                for variant in choice["variants"]):
            supported.add(choice["keys"][-1])
    return supported


def unexplained_resonance(choice, supported):
    """查出覆盖中改写了有相容装备支持的共鸣读数的位置。

    < Last Update @ 2026-12-01 19:42:56 >

    CHANGELOG
        - 2026-12-01 字段分组解释不了共鸣时交回联合判定。
    """
    return (choice["keys"][-1] in supported
            and choice["variants"][0]["fields"]["resonance"] != choice["observed"]["resonance"]["value"])


def resonance_conflicts(choices, supported):
    """汇总要核对的分组位置。

    < Last Update @ 2026-12-01 19:42:56 >

    CHANGELOG
        - 2026-12-01 为弱共鸣补读和单格投影提供冲突范围。
    """
    return {key for choice in choices if unexplained_resonance(choice, supported) for key in choice["keys"]}


def infer_fields(image, indexed, quality, readings, catalog, groups, tiles, max_visits):
    """将角标与原图格缝联合搜索，定组后只对真正同字段配置比较原画。

    < Last Update @ 2026-12-05 02:17:51 >

    CHANGELOG
        - 2026-12-05 按角标复读和弱格缝重试覆盖，只对同字段红装比较原画。
        - 2026-12-01 按角标得分和格缝选择首末格位置。
        - 2026-12-01 共鸣与类别的低分差读数纳入完整覆盖，并按整件品阶评分。
    """
    starts = {key: float(readings[key, "element"]["score"]) for key in indexed
              if readings[key, "element"]["scores"]}
    ends = {key: float(readings[key, "resonance"]["score"]) for key in indexed
            if readings[key, "resonance"]["scores"]}
    # 用本图的分数分布为首末格证据居中，候选位置仍都参与覆盖。
    start_reference = 0.
    if starts:
        middle = median(starts.values())
        start_reference = (middle + median(score for score in starts.values() if score >= middle)) / 2
    end_reference = .9 * median(ends.values()) if ends else 0.
    seams = seam_evidence(image, indexed, np.array(catalog.board_rgb))
    links = [(a, b, strength, None) for (a, b), strength in seams.items() if strength > 0]
    largest = {key: max(quality[key].values()) for key in indexed}
    def build_choice(keys, *, require_seams=True):
        """用角标和品阶给固定格形评分，并计入可见格缝。

        < Last Update @ 2026-12-05 02:26:22 >

        CHANGELOG
            - 2026-12-05 可用完整角标组合复核断缝格形。
        """
        first, last = keys[0], keys[-1]
        if first not in starts or last not in ends:
            return None
        shape = normalize(keys)
        nodes = frozenset(keys)
        tree = spanning_links(nodes, links)
        if require_seams and len(keys) > 1 and not tree:
            return None
        observed = {kind: readings[key, kind] for kind, key in (("element", first), ("resonance", last))}
        if len(keys) > 1:
            if (first, "type") not in readings:
                readings[first, "type"] = read_marker(tiles[first], catalog, "type")
            observed["type"] = readings[first, "type"]
        aggregate = {label: sum(quality[key][label] for key in keys) / len(keys) for label in GRADES}
        relative_quality = {
            label: sum(quality[key][label] / largest[key] if largest[key] else 1. for key in keys) / len(keys)
            for label in GRADES
        }
        variants = rank_variants(shape, observed, relative_quality, catalog)
        if not variants:
            return None
        field_score = variants[0]["score"] * len(keys)
        link = sum(score - .5 for score, _ in tree)
        anchors = 6. * (starts.get(first, start_reference) - start_reference)
        anchors += 5. * (ends.get(last, end_reference) - end_reference)
        return {"nodes": nodes, "keys": keys, "score": field_score + link + anchors,
                "quality": aggregate, "observed": observed, "shape": shape, "variants": variants}

    groups = tuple(groups)
    choices = [choice for keys in groups if (choice := build_choice(keys)) is not None]
    selected, search = choose_full_cover(choices, indexed, max_visits)
    supported = supported_resonance_cells(choices)
    conflicts = resonance_conflicts(selected, supported)
    recheck_cells = set(conflicts)
    if not selected:
        recheck_cells.update(keys[-1] for keys in groups
                             if starts.get(keys[0], 0.) >= FIELD_SCORE_FLOORS["element"]
                             and (len(keys) == 1 or spanning_links(frozenset(keys), links)))
    rechecked = []
    for key in sorted(recheck_cells - ends.keys()):
        reading = read_number(tiles[key], catalog, check_backdrop=False)
        if reading["score"] >= FIELD_SCORE_FLOORS["resonance"]:
            readings[key, "resonance"] = reading
            ends[key] = reading["score"]
            rechecked.append(key)
    if rechecked:
        end_reference = .9 * median(ends.values())
        choices = [choice for keys in groups if (choice := build_choice(keys)) is not None]
        selected, search = choose_full_cover(choices, indexed, max_visits)
        supported = supported_resonance_cells(choices)
        conflicts = resonance_conflicts(selected, supported)
    search.update(first_candidates=len(starts), last_candidates=len(ends), candidates=len(choices))
    if rechecked:
        search["resonance_rechecks"] = rechecked

    def solve_consistent(options):
        eligible = [choice for choice in options if not unexplained_resonance(choice, supported)]
        return choose_full_cover(eligible, indexed, max_visits)

    if conflicts:
        selected, consistency_search = solve_consistent(choices)
        search["consistency_search"] = consistency_search
    else:
        consistency_search = search
    if not selected or consistency_search["truncated"]:
        recovery_started = perf_counter()
        relaxed = [choice for keys in groups if (choice := build_choice(keys, require_seams=False)) is not None]
        resolved, relaxed_search = solve_consistent(relaxed)
        search["recovery_ms"] = round((perf_counter() - recovery_started) * 1000, 2)
        search["field_recovery_search"] = relaxed_search
        if resolved and not relaxed_search["truncated"] and relaxed_search["tied_best"] == 1:
            selected = resolved
        elif not selected:
            # 独立且无竞争的字段组合仍可提交，余下占格交给调用方标记。
            support = defaultdict(int)
            for choice in choices:
                for key in choice["nodes"]:
                    support[key] += 1
            selected = [choice for choice in choices if all(support[key] == 1 for key in choice["nodes"])
                        and not unexplained_resonance(choice, supported)]
    placements = {}
    for choice in selected:
        best = choice["variants"][0]
        keys = choice["keys"]
        shape = choice["shape"]
        compatible = [v["id"] for v in choice["variants"]
                      if v["fields"] == best["fields"] and v["grade"]["grade"] == best["grade"]["grade"]]
        identifier, method = best["id"], "fields_and_seams"
        art_cells, losses = [], {}
        if len(compatible) > 1:
            match = single_cell_identity({p: tiles[k] for p, k in zip(shape, keys, strict=True)},
                                         catalog, compatible)
            if match is None:
                continue
            identifier, cells, losses = match
            art_cells = [list(keys[shape.index(cell)]) for cell in cells]
            method = "single_cell_art"
        chosen = next(v for v in choice["variants"] if v["id"] == identifier)
        placements[keys] = {
            "equipment_id": identifier, "status": "ok", "shape": [list(key) for key in shape],
            "group_supported": True, "evidence_score": chosen["score"] / 8.,
            "quality_scores": choice["quality"], "observed": choice["observed"], "identity_method": method,
            "field_matches": best["fields"], "art_cells": art_cells,
            "compatible_ids": compatible, "candidates": [
                {"equipment_id": v["id"], "quality_support": choice["quality"][GRADES[v["grade"]["grade"] - 1]],
                 "field_score": v["score"], "conflicts": [] if v["id"] in compatible else ["field_rank"],
                 "art_rmse": losses.get(v["id"]), "art_status": v["grade"]["images"]["main"]["status"]}
                for v in sorted(choice["variants"], key=lambda v: v["id"] != identifier)[:10]
            ],
            "candidate_count": len(choice["variants"]), "reasons": [],
        }
    return placements, search
