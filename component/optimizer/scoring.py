"""从正式 APK 目录编译固定朝向的摆放和整数评分。

< Last Update @ 2026-12-04 00:23:54 >

CHANGELOG
    - 2026-11-29 支持从同一张截图编译经隐藏或新增调整后的装备池。
    - 2026-11-29 编译共鸣、攻防血的基础分、双件相邻分和背包加成。
"""

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
import json
import re

from ..board_recognition.awakening_notice import blocked_message
from ..common.catalog import DEFAULT_CATALOG


RATE_SCALE = 10_000
SCORE_SCALE = RATE_SCALE * RATE_SCALE
ELEMENTS = ("金", "木", "水", "火", "土", "雷", "邪", "体")
ELEMENT_BITS = {element: 1 << index for index, element in enumerate(ELEMENTS, 1)}
WEAPONS = dict(enumerate(("兵", "剑", "乐", "异", "御", "枪", "刀", "锤", "幡", "斗"), 1))
ATTRIBUTES = {"attack": ("攻击力", 2004), "defense": ("防御", 2005), "health": ("生命值", 2006)}
OBJECTIVES = ("resonance", *ATTRIBUTES)
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*[%％]")


def equipment_copy_limit(family):
    """返回同名装备的持有上限。

    < Last Update @ 2026-12-02 13:16:00 >

    CHANGELOG
        - 2026-11-30 同名红装共用两件上限。
    """
    return 2 if family.get("kind") == "red" else None


@dataclass(frozen=True)
class Placement:
    """占格位、四邻接外沿位和从 1 起计的坐标。"""

    mask: int
    neighbors: int
    cells: tuple


@dataclass(frozen=True)
class Item:
    """同一件装备在所有候选摆放中保持自己的实例身份。"""

    instance_id: str
    equipment_id: int
    name: str
    source: str
    element: str
    types: tuple
    shape: tuple
    resonance: int
    stats: dict
    awakening: int | None
    teacher_id: int | None
    skills: tuple
    effects: tuple
    placements: tuple
    original: int
    grade: int = 1


@dataclass(frozen=True)
class EquipmentAddition:
    """额外参与求解、尚未摆入原棋盘的装备实例。"""

    instance_id: str
    equipment_id: int
    awakening: int | None = 0


@dataclass(frozen=True)
class Scene:
    """合法棋盘和全量装备池，长老星级在求解前固定。"""

    rows: int
    cols: int
    available: int
    items: tuple
    teachers: dict
    warnings: tuple
    expandable: int = 0
    expansion_budget: int = 0


@dataclass(frozen=True)
class Scoring:
    """计分项均为整数，相邻和全背包效果各有一张对称矩阵。"""

    base: tuple
    adjacent: tuple
    bag: tuple


def placements_for(shape, rows, cols, available):
    """枚举落在可用格内的平移，记录相邻坐标对应的位。

    < Last Update @ 2026-12-02 13:16:00 >

    CHANGELOG
        - 2026-11-29 允许固定格形跨越包围盒内的洞。
    """
    height = max(row for row, _ in shape) + 1
    width = max(col for _, col in shape) + 1
    choices = []
    for top in range(rows - height + 1):
        for left in range(cols - width + 1):
            cells = tuple((top + row, left + col) for row, col in shape)
            mask = sum(1 << (row * cols + col) for row, col in cells)
            if mask & ~available:
                continue
            neighbors = 0
            for row, col in cells:
                for y, x in ((row - 1, col), (row + 1, col), (row, col - 1), (row, col + 1)):
                    if 0 <= y < rows and 0 <= x < cols:
                        neighbors |= 1 << (y * cols + x)
            choices.append(Placement(mask, neighbors & available & ~mask,
                                     tuple((row + 1, col + 1) for row, col in cells)))
    return tuple(choices)


def board_cell_states(recognition, *, unlocked_cells=()):
    """读取格状态，并校正旧版识别结果中互换的纯灰格与可用旋涡格。

    < Last Update @ 2026-12-04 00:23:54 >

    CHANGELOG
        - 2026-12-04 在副本中将手动解锁的格设为可用空格。
        - 2026-11-30 归一化旧版识别结果中的空格与锁格。
    """
    board = recognition["board"]
    legacy = "cell_state_version" not in board and "catalog" in recognition
    states = {}
    for cell in board["cells"]:
        state = cell["state"]
        if legacy and "state_template_rmse" in cell:
            if state == "available_empty":
                state = "unavailable"
            elif state == "unavailable" and cell.get("subtype") == "unavailable":
                state = "available_empty"
        states[cell["row"], cell["col"]] = state
    if not isinstance(unlocked_cells, (list, tuple)):
        raise ValueError("手动扩格应为格坐标列表")
    for cell in unlocked_cells:
        if (not isinstance(cell, (list, tuple)) or len(cell) != 2
                or any(type(value) is not int for value in cell) or states.get(tuple(cell)) != "unavailable"):
            raise ValueError("手动扩格只能选择原截图中的不可用格，每格只能选择一次")
        states[tuple(cell)] = "available_empty"
    return states


def load_scene(recognition, catalog, *, hidden=(), additions=(), expansion_budget=0, unlocked_cells=()):
    """用当前 APK 目录补全旧版识别 JSON，核对原布局后建立求解输入。

    < Last Update @ 2026-12-04 00:23:54 >

    CHANGELOG
        - 2026-12-04 手动解锁直接计入可用位板，余下锁格用于自动扩格。
        - 2026-12-03 可觉醒提示遮挡装备时显示对应的格坐标和重拍提示。
        - 2026-12-02 按原棋盘锁格数量校验装入搜索上限。
        - 2026-12-02 将可扩展格纳入候选并保留原棋盘校验。
        - 2026-11-30 新增红装前校验同名装备持有上限。
        - 2026-11-30 从归一化的棋盘格状态生成可用位板。
        - 2026-11-29 先校验原布局，再从参与池去除隐藏实例及加入新增实例。
        - 2026-11-29 校验原布局，按同一长老的红装实例数估算星级。
        - 2026-11-29 忽略非红装显示的火苗等级。
    """
    if recognition.get("schema_version") != 1 or catalog.get("schema_version") != 1:
        raise ValueError("不支持的识别结果或目录版本")
    if message := blocked_message(recognition["board"].get("awakening_notice")):
        raise ValueError(message)
    if recognition["verification"]["status"] != "pass":
        raise ValueError("识别结果有未通过校核的项目，请先确认棋盘和装备 ID")
    board = recognition["board"]
    if recognition["status"] != "ok" and (
        board.get("status") != "ok" or any(
            recognition[region]["status"] != "ok"
            and set(recognition[region].get("reasons", ())) != {"AWAKENING_LEVEL_UNRESOLVED"}
            for region in ("inside", "outside")
        )
    ):
        raise ValueError("识别结果有待确认的棋盘或装备，请先完成识别校核")
    rows, cols = (board["board"][key] for key in ("rows", "cols"))
    if rows < 1 or cols < 1 or rows * cols > 64:
        raise ValueError("棋盘必须有 1～64 格")
    cells = board_cell_states(recognition, unlocked_cells=unlocked_cells)
    expected = {(row, col) for row in range(1, rows + 1) for col in range(1, cols + 1)}
    if set(cells) != expected or len(board["cells"]) != len(expected):
        raise ValueError("棋盘格坐标必须完整且唯一")
    available = occupied = 0
    for (row, col), state in cells.items():
        bit = 1 << ((row - 1) * cols + col - 1)
        if state in ("occupied", "available_empty"):
            available |= bit
            if state == "occupied":
                occupied |= bit
        elif state != "unavailable":
            raise ValueError(f"非法棋盘状态 {state!r}")

    locked = ((1 << (rows * cols)) - 1) ^ available
    limit = locked.bit_count()
    if type(expansion_budget) is not int or not 0 <= expansion_budget <= limit:
        raise ValueError(f"允许扩展的格数应为 0～{limit} 的整数")
    expandable = locked if expansion_budget else 0
    entries = {grade["id"]: (family, grade) for family in catalog["equipment"] for grade in family["grades"]}
    items = []
    seen = set()
    owned = 0
    teachers = {}
    choices = {}
    warnings = []
    supplemental = []
    for extra in additions:
        if extra.equipment_id not in entries:
            raise ValueError(f"新增装备的配置 ID 无效 {extra.equipment_id}")
        family, grade = entries[extra.equipment_id]
        supplemental.append({"instance_id": extra.instance_id, "equipment_id": extra.equipment_id,
                             "metadata": {**family, **grade}, "shape": family["cells"],
                             "awakening": {"level": extra.awakening}})
    excluded = set(hidden)
    owned_copies = Counter()
    for region, records in (("inside", recognition["inside"]["equipment"]),
                            ("outside", recognition["outside"]["equipment"]),
                            ("added", supplemental)):
        for record in records:
            instance_id = record["instance_id"]
            identifier = record["equipment_id"]
            if instance_id in seen or identifier not in entries:
                raise ValueError(f"无效的装备实例或配置 ID {instance_id} / {identifier}")
            seen.add(instance_id)
            family, grade = entries[identifier]
            metadata = record["metadata"]
            for part, keys in ((family, ("kind", "cells", "element", "types")), (grade, ("stats", "resonance"))):
                if any(metadata.get(key) != part[key] for key in keys):
                    raise ValueError(f"当前目录与识别使用的装备配置不一致 {identifier}")
            shape = tuple(sorted(map(tuple, family["cells"])))
            if shape != tuple(sorted(map(tuple, record["shape"]))):
                raise ValueError(f"识别格形与 APK 不一致 {instance_id}")
            if shape not in choices:
                choices[shape] = placements_for(shape, rows, cols, available | expandable)
                if expandable:
                    choices[shape] = tuple(pos for pos in choices[shape]
                                           if (pos.mask & expandable).bit_count() <= expansion_budget)
            legal = choices[shape]
            original = -1
            if region == "inside":
                original_cells = tuple(sorted(map(tuple, record["cells"])))
                original = next((index for index, placement in enumerate(legal)
                                 if placement.cells == original_cells), -1)
                if original < 0 or (owned | ~available) & legal[original].mask:
                    raise ValueError(f"原布局占格不合法 {instance_id}")
                owned |= legal[original].mask
            limit = equipment_copy_limit(family)
            if limit is not None:
                name = family["name"]
                owned_copies[name] += 1
                if region == "added" and owned_copies[name] > limit:
                    raise ValueError(f"同名红装「{name}」最多 {limit} 件")
            if instance_id in excluded:
                continue

            teacher_id = None
            level = 0
            unlocked = ()
            if family["kind"] == "red":
                level = record["awakening"]["level"]
                if level is not None and (type(level) is not int or not 0 <= level <= 5):
                    raise ValueError(f"觉醒等级应为 0～5 {instance_id}")
                if level is None:
                    warnings.append(f"{instance_id} {family['name']} 的红装觉醒等级待确认，暂按 0 计")
                if len(family["teacher_star_config"]) != 1:
                    raise ValueError(f"红装缺少唯一的来源长老 {identifier}")
                teacher = family["teacher_star_config"][0]
                teacher_id = teacher["teacher_id"]
                teachers[teacher_id] = teacher
                unlocked = tuple(row for row in family["awakening"] if row["level"] <= (level or 0))
            skills = {skill["id"]: skill for skill in grade["equipment_skills"]}
            effects = []
            awakening_skills = ()
            for row in unlocked:
                for effect in row["effects"]:
                    if effect["type"] == 2:
                        # 每次更新提供当前完整的觉醒被动列表，包含保留或替换的技能。
                        awakening_skills = effect["equipment_skills"]
                    else:
                        effects.append(effect)
            skills.update((skill["id"], skill) for skill in awakening_skills)
            items.append(Item(instance_id, identifier, family["name"], region, family["element"],
                              tuple(family["types"]), shape, grade["resonance"], grade["stats"],
                              level, teacher_id, tuple(skills.values()), tuple(effects), legal, original,
                              grade["grade"]))
    if owned != occupied:
        raise ValueError("原布局的装备占格与棋盘状态不一致")
    if excluded - seen:
        raise ValueError("待隐藏装备不属于当前装备池")

    counts = Counter(item.teacher_id for item in items if item.teacher_id is not None)
    estimates = {}
    for teacher_id, count in counts.items():
        teacher = teachers[teacher_id]
        quality = teacher["quality"]
        level = 1 if count == 1 else {(2, 4): 3, (2, 3): 5}.get((count, quality))
        if level is None:
            warnings.append(f"{teacher['name']} 的 {count} 件红装缺少星级估算规则，加成暂按 0%")
        percent = teacher["levels"][level]["attribute_bonus_percent"] if level is not None else 0
        estimates[teacher_id] = {"name": teacher["name"], "quality": quality, "count": count,
                                 "estimated_stars": level, "attribute_bonus_percent": percent}
    return Scene(rows, cols, available, tuple(items), estimates, tuple(warnings), expandable, expansion_budget)


def compile_scoring(scene, objective):
    """将效果编译成基础、相邻和全背包分，所有比例均以万分数表示。

    < Last Update @ 2026-11-29 17:49:00 >

    CHANGELOG
        - 2026-11-29 共鸣采用被动文案比例，攻防血只计对应属性的静态加成。
    """
    attribute = ATTRIBUTES.get(objective)
    if objective not in OBJECTIVES:
        raise ValueError(f"未知优化目标 {objective}")
    base = []
    adjacent_rules = []
    bag_rules = []
    units = []
    for item in scene.items:
        self_rate = 0
        teacher_rate = 0
        auras = []
        if attribute:
            label, stat_code = attribute
            teacher = scene.teachers.get(item.teacher_id)
            if teacher:
                teacher_rate = int(Decimal(str(teacher["attribute_bonus_percent"])) * 100)
            value = item.stats[label]
            for effect in item.effects:
                args = effect["parameters"]
                if effect["type"] == 3:
                    self_rate += sum(rate for code, rate in zip(args[1::3], args[2::3]) if code == stat_code)
                elif effect["type"] in (4, 5):
                    target, rate = args
                    auras.append((effect["type"], target, rate))
        else:
            value = item.resonance
        weighted = value * (RATE_SCALE + teacher_rate)
        units.append(weighted)
        base.append(weighted * (RATE_SCALE + self_rate))
        bag_rules.append(auras)
        rules = []
        for skill in item.skills:
            kind = skill["type"]
            args = skill["parameters"]
            if kind not in (1005, 1006, 1007, 1008):
                raise ValueError(f"不支持的装备相邻被动类型 {kind}")
            if attribute:
                if not args:
                    continue
                rate = sum(amount for code, amount in zip(args[1::2], args[2::2]) if code == stat_code)
            else:
                percentages = PERCENT.findall(skill["description"])
                if len(percentages) != 1:
                    raise ValueError(f"装备相邻被动 {skill['id']} 缺少唯一的加成比例")
                rate = int(Decimal(percentages[0]) * 100)
            elements = args[0] if args else sum(bit for element, bit in ELEMENT_BITS.items()
                                               if f"相邻{element}系" in skill["description"])
            if rate and not elements:
                raise ValueError(f"装备相邻被动 {skill['id']} 缺少目标属性")
            if rate:
                rules.append((kind in (1005, 1007), elements, rate))
        adjacent_rules.append(rules)

    size = len(scene.items)
    adjacent = [[0] * size for _ in range(size)]
    bag = [[0] * size for _ in range(size)]
    for source, item in enumerate(scene.items):
        for target, other in enumerate(scene.items):
            if target == source:
                continue
            other_element = ELEMENT_BITS[other.element]
            adjacency = sum((units[source] if to_self else units[target]) * rate
                            for to_self, elements, rate in adjacent_rules[source] if elements & other_element)
            adjacent[source][target] += adjacency
            adjacent[target][source] += adjacency
            global_gain = sum(units[target] * rate for kind, match, rate in bag_rules[source]
                              if (WEAPONS[match] in other.types if kind == 4 else ELEMENTS[match - 1] == other.element))
            bag[source][target] += global_gain
            bag[target][source] += global_gain
    return Scoring(tuple(base), tuple(map(tuple, adjacent)), tuple(map(tuple, bag)))


def evaluate(scene, scoring, choices):
    """独立验证摆放索引和占格，按装备对各计一次加成。

    < Last Update @ 2026-11-29 17:49:00 >

    CHANGELOG
        - 2026-12-02 独立核算方案启用的锁格数。
        - 2026-11-29 同时返回占格数和完整整数分。
    """
    if len(choices) != len(scene.items):
        raise ValueError("摆放结果的实例数量不匹配")
    area = 0
    occupied = 0
    total = 0
    placed = []
    for index, choice in enumerate(choices):
        if choice == -1:
            continue
        item = scene.items[index]
        if not 0 <= choice < len(item.placements):
            raise ValueError(f"无效的平移方案 {item.instance_id}")
        pos = item.placements[choice]
        if pos.mask & (occupied | ~(scene.available | scene.expandable)):
            raise ValueError(f"装备重叠或覆盖不可用格 {item.instance_id}")
        occupied |= pos.mask
        if (occupied & scene.expandable).bit_count() > scene.expansion_budget:
            raise ValueError(f"摆放方案超过扩格预算 {item.instance_id}")
        area += len(item.shape)
        total += scoring.base[index]
        for earlier, existing in placed:
            total += scoring.bag[index][earlier]
            if pos.neighbors & existing.mask:
                total += scoring.adjacent[index][earlier]
        placed.append((index, pos))
    return total, area


def read_json(path):
    """读取目录或识别结果的 UTF-8 JSON。"""
    return json.loads(path.read_bytes())
