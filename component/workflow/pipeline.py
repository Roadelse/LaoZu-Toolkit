"""三个识别模块的单图流程及独立输出检查。

< Last Update @ 2026-12-05 02:17:51 >

CHANGELOG
    - 2026-12-03 独立复算盘外角标投影与字段证据。
    - 2026-11-29 复核可见原画对应的全部同形候选。
    - 2026-11-28 装备 ID、分组与原画证据纳入整图校核。
    - 2026-11-27 添加占格覆盖、像素边界和装备资料的一致性校验。
"""
from time import perf_counter

from .. import board_recognition, equipment_identify, equipment_outside
from ..board_recognition import awakening_notice
from ..board_recognition.range_verification import check_contract
from ..board_recognition import measure_quality, tile_image
from ..equipment_identify.field_grouping import same_red_fields
from ..common.identity import normalize


def unverified_field_items(items, grouping, grid, catalog, image):
    """用截图复算首末角标、品阶覆盖及同字段红装的单格裁决。

    < Last Update @ 2026-12-05 02:17:51 >

    CHANGELOG
        - 2026-12-05 离线校核也确认原画候选均为同字段红装。
        - 2026-12-01 验证单格投影的相对位置，按原截图复算恢复过程。
        - 2026-12-01 复算字段与单格原画，只报告未通过复算的装备。
        - 2026-11-30 直接确认的占格与 ID 在原截图复算，不读取装备原画。
    """
    if image is not None:
        occupied = {key: cell for key, cell in grid.items() if cell["state"] == "occupied"}
        tiles = {key: tile_image(image, cell) for key, cell in occupied.items()}
        occupied = {key: {**cell, "quality_scores": measure_quality(tiles[key], catalog)}
                    for key, cell in occupied.items()}
        verified, _ = equipment_identify.field_layout(image, occupied, catalog, tiles, {})
        for item in items:
            if item["identity_method"] not in equipment_identify.FIELD_METHODS:
                yield item["instance_id"]
                continue
            replay = verified.get(tuple(map(tuple, item["cells"])), {})
            keys = ("equipment_id", "identity_method", "field_matches", "art_cells") \
                if "field_matches" in item else ("equipment_id",)
            if any(item.get(key) != replay.get(key) for key in keys):
                yield item["instance_id"]
        return

    direct = {tuple(map(tuple, keys)) for keys in grouping.get("fields_confirmed", ())}
    with_art = {tuple(map(tuple, keys)) for keys in grouping.get("field_art_confirmed", ())}
    for item in items:
        cells = tuple(map(tuple, item["cells"]))
        identifier = item["equipment_id"]
        compatible = item["compatible_ids"]
        family, grade = catalog.entries[identifier]
        fields = item.get("field_matches", {kind: reading["value"] for kind, reading in item["observed"].items()})
        field_match = (fields.get("element") == family["element"] and fields.get("resonance") == grade["resonance"]
                       and (fields.get("type") in family["types"] if len(cells) > 1 else not family["types"]))
        if item["identity_method"] == "single_cell_art":
            scores = {c["equipment_id"]: c["art_rmse"] for c in item["candidates"] if c["art_rmse"] is not None}
            evidence = (cells in with_art and len(compatible) > 1 and identifier in scores
                        and all(other in catalog.entries and same_red_fields(catalog, identifier, other)
                                for other in compatible)
                        and scores.keys() == set(compatible) and bool(item.get("art_cells"))
                        and all(tuple(cell) in cells for cell in item["art_cells"]))
            if evidence and len(item["art_cells"]) == 1:
                evidence = scores[identifier] == min(scores.values())
        else:
            evidence = cells in direct and compatible == [identifier]
        if not field_match or not evidence:
            yield item["instance_id"]


def validate(result, catalog, image=None):
    """独立检查输出契约与 APK 配置一致性。

    < Last Update @ 2026-12-05 02:26:22 >

    CHANGELOG
        - 2026-12-05 拒绝旧的原画回退方式，不再调用旧校核分支。
        - 2026-12-03 将可觉醒提示遮挡装备区分为装备识别未运行。
        - 2026-12-03 独立校核上方装备的标定、投影和按需原画证据。
        - 2026-12-01 支持一张截图内同时存在字段直认和单格原画判定。
        - 2026-11-30 分别校核字段直接确认和原画确认的装备结果。
        - 2026-11-28 分组或素材未校核时标记整图待复核。
        - 2026-11-28 验证格状态枚举和可用性一致。
        - 2026-11-27 完整度与结构一致性分开报告。
    """
    board, inside, outside = (result[key] for key in ("board", "inside", "outside"))
    width, height = result["image"]["width"], result["image"]["height"]
    if board["board"] is None:
        return {"status": "unavailable", "structural_status": "unavailable", "equipment_status": "unavailable",
                "errors": ["NO_BOARD_GEOMETRY"], "equipment_issues": []}
    errors = check_contract(dict(board, status="ok"), width, height)
    if len(board["gap_segments"]) != 101:
        errors.append("GAP_SEGMENT_COUNT_MISMATCH")
    grid = {(cell["row"], cell["col"]): cell for cell in board["cells"]}
    for key, cell in grid.items():
        state = cell["state"]
        if state not in board_recognition.CELL_STATES or cell["available"] is not (state != "unavailable"):
            errors.append(f"CELL_STATE_INVALID {key}")
    if (notice := board.get("awakening_notice")) and notice["blocked_cells"]:
        return {"status": "fail" if errors else "unavailable",
                "structural_status": "fail" if errors else "pass", "equipment_status": "unavailable",
                "errors": [*errors, awakening_notice.BLOCKED], "equipment_issues": []}
    owners = {}
    instances = set()
    outside_cells = []
    equipment_issues = []
    confirmed = []
    for region, document in (("inside", inside), ("outside", outside)):
        for item in document["equipment"]:
            instance = item["instance_id"]
            if instance in instances:
                errors.append(f"DUPLICATE_INSTANCE {instance}")
            instances.add(instance)
            keys = list(map(tuple, item["cells"]))
            if not keys:
                errors.append(f"ITEM_WITHOUT_CELLS {instance}")
                continue
            shape = normalize(keys)
            if list(map(list, shape)) != item["shape"] or len(set(keys)) != len(keys):
                errors.append(f"ITEM_SHAPE_MISMATCH {instance}")
            if [(cell["row"], cell["col"]) for cell in item["cell_geometry"]] != keys:
                errors.append(f"ITEM_COORDINATE_MISMATCH {instance}")
            identifier = item["equipment_id"]
            if identifier is not None:
                if (identifier not in catalog.entries or
                        sorted(map(tuple, catalog.entries[identifier][0]["cells"])) != list(shape) or
                        item["metadata"] != catalog.metadata(identifier)):
                    errors.append(f"ITEM_METADATA_MISMATCH {instance}")
                elif item["group_supported"]:
                    confirmed.append((region, item))
            elif item["metadata"] is not None:
                errors.append(f"UNRESOLVED_ITEM_HAS_METADATA {instance}")
            if identifier is None or not item["group_supported"]:
                reason = "EQUIPMENT_GROUP_UNVERIFIED" if not item["group_supported"] else "EQUIPMENT_ID_UNVERIFIED"
                equipment_issues.append({"region": region, "instance_id": instance, "reason": reason})
            for cell in item["cell_geometry"]:
                key, bounds = (cell["row"], cell["col"]), cell["bounds"]
                if not (0 <= bounds["left"] < bounds["right"] <= width and
                        0 <= bounds["top"] < bounds["bottom"] <= height):
                    errors.append(f"ITEM_OUT_OF_BOUNDS {instance}")
                if region == "inside":
                    if key in owners or grid.get(key, {}).get("bounds") != bounds:
                        errors.append(f"INSIDE_CELL_CONFLICT {instance}")
                    owners[key] = instance
                else:
                    search_bounds = outside["search_bounds"]
                    if bounds["top"] < search_bounds["top"] or bounds["bottom"] > search_bounds["bottom"]:
                        errors.append(f"OUTSIDE_ITEM_OUT_OF_SEARCH_ZONE {instance}")
                    if any(owner != instance and equipment_outside.overlap(bounds, other)
                           for owner, other in outside_cells):
                        errors.append(f"OUTSIDE_CELL_CONFLICT {instance}")
                    outside_cells.append((instance, bounds))
    expected = {key for key, cell in grid.items() if cell["state"] == "occupied"}
    reported = {(record["row"], record["col"]): record["instance_id"] for record in inside["cell_ownership"]}
    if expected != owners.keys() or reported != owners:
        errors.append("INSIDE_OWNERSHIP_MISMATCH")
    for reason in ("UNEXPLAINED_OUTSIDE_ANCHOR", "UNEXPLAINED_OUTSIDE_BASE"):
        if reason in outside["reasons"]:
            equipment_issues.append({"region": "outside", "instance_id": None, "reason": reason})
    if not errors:
        fields = [item for region, item in confirmed if region == "inside"
                  and item["identity_method"] in equipment_identify.FIELD_METHODS]
        if fields:
            equipment_issues.extend({"region": "inside", "instance_id": identifier,
                                     "reason": "EQUIPMENT_FIELDS_UNVERIFIED"} for identifier in
                                    unverified_field_items(fields, inside["grouping"], grid, catalog, image))
        equipment_issues.extend({"region": "inside", "instance_id": item["instance_id"],
                                 "reason": "EQUIPMENT_ART_UNVERIFIED"}
                                for region, item in confirmed if region == "inside"
                                and item["identity_method"] not in equipment_identify.FIELD_METHODS)
        outside_items = [item for region, item in confirmed if region == "outside"]
        equipment_issues.extend({"region": "outside", "instance_id": instance,
                                 "reason": "EQUIPMENT_FIELDS_UNVERIFIED"}
                                for instance in equipment_outside.unverified_items(outside_items, image, board, inside, catalog))
    return {"status": "fail" if errors else "partial" if equipment_issues else "pass",
            "structural_status": "fail" if errors else "pass",
            "equipment_status": "unavailable" if errors else "partial" if equipment_issues else "pass",
            "errors": errors, "equipment_issues": equipment_issues}


def finalize(result, catalog, image=None):
    """在独立模块输出汇合后重建整体状态。

    < Last Update @ 2026-11-28 22:45:00 >

    CHANGELOG
        - 2026-11-28 向校核传递本轮原图。
        - 2026-11-27 对串联和单阶段复测使用相同的结果契约。
    """
    verification = validate(result, catalog, image)
    result["verification"] = verification
    result["status"] = "ok" if verification["status"] == "pass" and all(
        result[phase]["status"] == "ok" for phase in ("board", "inside", "outside")) else "partial"
    return result


def recognize(image, catalog):
    """以单张 RGB 截图为输入生成棋盘、棋盘内与上方三个结果。

    < Last Update @ 2026-12-03 01:34:00 >

    CHANGELOG
        - 2026-12-03 盘外识别复用盘内已识别装备进行角标偏移标定。
        - 2026-11-30 记录结果一致性校核与流程总耗时。
        - 2026-11-28 校核已识别装备的原图裁片。
        - 2026-11-27 统一生成可序列化的阶段结果和计时。
    """
    start = perf_counter()
    board = board_recognition.recognize(image, catalog)
    board_end = perf_counter()
    inside = equipment_identify.identify(image, board, catalog)
    inside_end = perf_counter()
    outside = equipment_outside.identify(image, board, catalog, inside)
    outside_end = perf_counter()
    result = {"schema_version": 1, "image": {"width": image.shape[1], "height": image.shape[0]},
              "catalog": {"path": str(catalog.path), "sha256": catalog.sha256},
              "board": board, "inside": inside, "outside": outside,
              "timing_ms": {"board": round(1000*(board_end-start), 2),
                            "inside": round(1000*(inside_end-board_end), 2),
                            "outside": round(1000*(outside_end-inside_end), 2)}}
    finalize(result, catalog, image)
    finished = perf_counter()
    result["timing_ms"].update(verification=round(1000 * (finished - outside_end), 2),
                               total=round(1000 * (finished - start), 2))
    return result
