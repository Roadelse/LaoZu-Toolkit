"""把识别证据整理为网页和 QQ 共用的格坐标提示。

< Last Update @ 2026-12-11 22:39:12 >

CHANGELOG
    - 2026-12-11 定位盘内覆盖问题、失败装备及盘外未解释的位置。
"""
import re

from ..common.geometry import pixel_box
from ..optimizer.scoring import load_scene

MAX_LOCATIONS = 8


def review_locations(document):
    """优先找覆盖失败的局部证据，再使用校核指向的装备或格子。

    < Last Update @ 2026-12-11 22:39:12 >

    CHANGELOG
        - 2026-12-11 返回可标记的原图范围以及可用于文字回复的坐标。
    """
    board, inside, outside = (document[key] for key in ("board", "inside", "outside"))
    grid = {(c["row"], c["col"]): c["bounds"] for c in board["cells"]}
    verification = document["verification"]
    entries = {}

    def add_inside(key, reason):
        if key in grid:
            row, col = key
            entries.setdefault(("inside", key), {
                "label": f"第 {row} 行第 {col} 列", "bounds": pixel_box(grid[key]), "reason": reason,
            })

    def add_outside(bounds, reason):
        x, y, right, bottom = bounds
        if right > x and bottom > y:
            entries.setdefault(("outside", tuple(bounds)), {
                "label": f"棋盘上方（原图坐标 {round((x + right) / 2)}，{round((y + bottom) / 2)}）",
                "bounds": list(bounds), "reason": reason,
            })

    search = inside.get("grouping", {}).get("search", {})
    uncovered = search.get("uncovered_cells", [])
    conflicts = search.get("conflict_cells", search.get("contested_cells", []))
    for key in uncovered:
        add_inside(tuple(key), "没有相容的装备候选，需核对属性、品阶或共鸣角标")
    for key in conflicts:
        add_inside(tuple(key), "附近装备候选的占格有冲突")

    failed_instances = {issue["instance_id"] for issue in verification["equipment_issues"]}
    for error in verification["errors"]:
        if match := re.search(r"\((\d+),\s*(\d+)\)", error):
            add_inside(tuple(map(int, match.groups())), "棋盘格状态未通过校核")
        elif " " in error:
            failed_instances.add(error.rsplit(" ", 1)[-1])
    for region, content in (("inside", inside), ("outside", outside)):
        for item in content["equipment"]:
            failed = item["instance_id"] in failed_instances or item.get("reasons")
            if not failed or (region == "inside" and (uncovered or conflicts) and not item["group_supported"]):
                continue
            for cell in item["cell_geometry"]:
                if region == "inside":
                    add_inside((cell["row"], cell["col"]), "装备分组或 ID 需复核")
                else:
                    add_outside(pixel_box(cell["bounds"]), "装备分组或 ID 需复核")
    for anchor in outside.get("unexplained_anchors", []):
        add_outside(anchor["bounds"], "此处角标未能对应到装备")
    for base in outside.get("unexplained_bases", []):
        add_outside(base["source_pixels"], "此处疑似占格未能分配到装备")
    return list(entries.values())


def review_message(reason, locations):
    """把有限数量的可疑位置附在原识别反馈后。

    < Last Update @ 2026-12-11 22:39:12 >

    CHANGELOG
        - 2026-12-11 输出网页和 QQ 共用的文字说明。
    """
    if not locations:
        return reason
    details = "；".join(f"{item['label']}（{item['reason']}）" for item in locations[:MAX_LOCATIONS])
    rest = f"，另有 {len(locations) - MAX_LOCATIONS} 处" if len(locations) > MAX_LOCATIONS else ""
    return f"{reason.rstrip('。')}。请检查{details}{rest}。"


def recognition_issue(document, catalog):
    """返回妨碍优化的原因和对应的截图位置。"""
    try:
        load_scene(document, catalog)
    except ValueError as error:
        reason = str(error) if document["board"]["board"] else "未能定位棋盘，请上传包含完整背包区域的原截图。"
        locations = review_locations(document)
        return review_message(reason, locations), locations
    return None, []
