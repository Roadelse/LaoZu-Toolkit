"""读取固定格形的角标，并输出装备实例的截图证据。

< Last Update @ 2026-12-05 02:26:22 >

CHANGELOG
    - 2026-11-29 为最终装备从原图提取觉醒角标。
    - 2026-11-29 局部重试比较同形各阶级的可见原画与角标。
    - 2026-11-29 类别角标难以区分时，比较所有同形装备的可见原画。
    - 2026-11-29 局部重试时用完整角标和明确的原画优势核对接近门槛的候选。
    - 2026-11-29 用原画、底色和角标的联合证据消解相容 ID 歧义。
    - 2026-11-28 棋盘内完整规则匹配可用两格原画核对被特效遮挡的装备。
    - 2026-11-27 识别结果保留候选、图像证据和完整目录字段。
"""
from .geometry import pixel_box
from .catalog import GRADES
from .evidence import read_awakening, read_marker, read_number


def normalize(keys):
    """仅平移到包围盒左上起点，保留固定朝向。

    < Last Update @ 2026-11-27 19:44:32 >

    CHANGELOG
        - 2026-11-27 共用棋盘内外的零基局部占格格式。
    """
    top, left = (min(axis) for axis in zip(*keys))
    return tuple(sorted((row-top, col-left) for row, col in keys))


def shape_fields(tiles, qualities, catalog, cache=None):
    """读取首末角标并筛选同形的目录配置。

    < Last Update @ 2026-12-01 20:59:15 >

    CHANGELOG
        - 2026-12-01 供字段投影和原画识别共享。
        - 2026-12-01 将字段筛选作为浮动装备投影的共享入口。
    """
    keys = sorted(tiles)
    shape = normalize(keys)
    first, last = keys[0], keys[-1]
    readings = {} if cache is None else cache
    observations = {}
    for kind, key in (("element", first), ("resonance", last), ("type", first)):
        if kind == "type" and len(keys) == 1:
            continue
        if (key, kind) not in readings:
            readings[key, kind] = (read_number(tiles[key], catalog) if kind == "resonance"
                                   else read_marker(tiles[key], catalog, kind))
        observations[kind] = readings[key, kind]
    quality = {}
    for label in GRADES:
        scores = sorted((qualities[key][label] for key in keys), reverse=True)
        count = (len(scores)+1)//2
        quality[label] = .7 * sum(scores[:count])/count + .3 * sum(scores)/len(scores)

    element, resonance = (observations[name]["value"] for name in ("element", "resonance"))
    type_label = observations.get("type", {}).get("value")
    shape_ids = catalog.shapes.get(shape, ())
    strongest = max(quality.values())
    structural, candidates = [], {}
    for identifier in shape_ids:
        family, grade = catalog.entries[identifier]
        color = GRADES[grade["grade"]-1]
        support = quality[color]
        conflicts = []
        if support < max(.12, strongest - .23):
            conflicts.append("quality")
        if element is not None and family["element"] != element:
            conflicts.append("element")
        if type_label is not None and type_label not in family["types"]:
            conflicts.append("type")
        if resonance is not None and resonance != grade["resonance"]:
            conflicts.append("resonance")
        candidates[identifier] = {"equipment_id": identifier, "quality_support": support,
                                  "conflicts": conflicts, "art_rmse": None,
                                  "art_status": grade["images"]["main"]["status"]}
        if not conflicts:
            structural.append(identifier)

    return shape, observations, quality, structural, candidates


def finish_item(item, instance_id, cells, image, catalog):
    """为已选分组提交原图坐标、实例编号、动态读数和配置资料。

    < Last Update @ 2026-11-29 17:56:00 >

    CHANGELOG
        - 2026-11-29 忽略已确认非红装上的显示火苗。
        - 2026-11-29 直接裁取末格原像素并记录觉醒。
        - 2026-11-27 实例编号单独保存以支持同种装备多件。
    """
    cells = sorted(cells, key=lambda cell: (cell["row"], cell["col"]))
    observed = item["observed"]
    left, top, right, bottom = pixel_box(cells[-1]["bounds"])
    identifier = item["equipment_id"]
    metadata = catalog.metadata(identifier) if identifier is not None else None
    if metadata is not None and metadata["kind"] != "red":
        awakening = {"level": 0, "status": "not_applicable", "flame": None, "number": None,
                     "cell_size_px": [right - left, bottom - top]}
    else:
        awakening = read_awakening(image[top:bottom, left:right], catalog)
    reasons = list(item["reasons"])
    if awakening["status"] == "unknown":
        reasons.append("AWAKENING_LEVEL_UNRESOLVED")
    bounds = {key: (min if key in ("left", "top") else max)(cell["bounds"][key] for cell in cells)
              for key in ("left", "top", "right", "bottom")}
    return {**item, "instance_id": instance_id, "metadata": metadata,
            "status": "partial" if reasons else "ok", "reasons": reasons,
            "cells": [[cell["row"], cell["col"]] for cell in cells],
            "cell_geometry": [{"row": cell["row"], "col": cell["col"], "bounds": cell["bounds"]} for cell in cells],
            "bounds": bounds, "attribute_cell": [cells[0]["row"], cells[0]["col"]],
            "resonance_cell": [cells[-1]["row"], cells[-1]["col"]],
            "resonance": {"observed": observed["resonance"]["value"],
                          "catalog": metadata["resonance"] if metadata else None},
            "awakening": awakening}
