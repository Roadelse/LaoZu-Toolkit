"""从装备、技能、词条、星级和觉醒配置构建检索记录。
< Last Update @ 2026-11-29 17:37:00 >

CHANGELOG
    - 2026-11-28 按客户端星级逻辑导出各档实际适用的红装属性加成百分比。
    - 2026-11-28 只从 APK 配置导出长老星级和装备相关效果。
    - 2026-11-28 从正式装备目录排除两件水系历史剑装。
    - 2026-11-26 实现装备与效果表的关联。
"""

from collections import defaultdict
from html import unescape
import re


REQUIRED_TABLES = {"WanderingEquip", "WanderingEquipSlot", "BattleSkill", "Icon", "TextDesc",
                   "WanderingEquipSkill", "Teacher", "TeacherAwakening", "TeacherAwakenEffect",
                   "TeacherStarAffect"}
HISTORICAL_EQUIPMENT_IDS = {250305, 250306}
STAR_LEVELS = (0, 1, 2, 3, 4, 5)
AWAKENING_LEVELS = (1, 2, 3, 4, 5)

ELEMENTS = {
    3: "金", 5: "木", 9: "水", 17: "火", 33: "土", 65: "雷", 129: "邪", 257: "体",
}
TYPES = {1: "兵", 2: "剑", 3: "乐", 4: "异", 5: "御", 6: "枪", 7: "刀", 8: "锤", 9: "幡", 10: "斗"}
STAT_NAMES = {2001: "攻击力", 2002: "防御", 2003: "生命值"}
LINKS = re.compile(r"""<link\s*=\s*["']?tips_(\d+)["']?\s*>(.*?)</link>""", re.I | re.S)
TAGS = re.compile(r"</?[A-Za-z][^>]*>")
AMOUNTS = re.compile(r"(?P<value>[+-]?\d+(?:\.\d+)?)(?P<unit>[%％]|层|回合|次|道|点|件|格|把|秒|星|倍)?")


def plain(text: str) -> str:
    """将本地化富文本转成搜索用的显示文本。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 保留可供搜索的纯文本。
    """
    return unescape(TAGS.sub("", re.sub(r"<br\s*/?>", "\n", text, flags=re.I)))


def numbers(text: str) -> list[dict]:
    """按出现顺序保留效果中的数值、单位和原始写法。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 记录原始数值及单位。
    """
    return [{"text": part[0], "value": float(part["value"]) if "." in part["value"] else int(part["value"]),
             "unit": part["unit"]}
            for part in AMOUNTS.finditer(text)]


def shape_for(slots, slot_id: int) -> tuple[list[list[int]], set[int]]:
    """用占用位解出起始朝向和属性位。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 用占用位解出起始朝向和属性位。
    """
    row = slots.by_id[slot_id]
    occupied = [(y, x, value) for y, ptr in enumerate(row[2:8])
                for x, value in enumerate(slots.integers(ptr)) if value & 1]
    if not occupied:
        raise ValueError(f"装备格形 {slot_id} 没有占用格")
    top = min(y for y, _, _ in occupied)
    left = min(x for _, x, _ in occupied)
    cells = [[y - top, x - left] for y, x, _ in occupied]
    return cells, {value for _, _, value in occupied}


def teacher_star_data(teachers, effects, equip, teacher_id: int) -> dict:
    """关联长老升星门槛、数值和可按主键查到的官方效果。
    < Last Update @ 2026-11-29 17:37:00 >

    CHANGELOG
        - 2026-11-29 保留长老原始品级。
        - 2026-11-28 按最近已达到的门槛换算星级属性加成。
        - 2026-11-28 保留零基 APK 列号与原始数值。
    """
    row = teachers.by_id[teacher_id]
    columns = {}
    for column in (8, 9, 17):
        values = teachers.integers(row[column])
        if len(values) % 2 or tuple(sorted(set(values[::2]))) != values[::2]:
            raise ValueError(f"长老 {teacher_id} 第 {column} 列的升星门槛无效")
        columns[column] = dict(zip(values[::2], values[1::2]))
    levels = columns[17]
    if any(columns[column].keys() - levels.keys() for column in (8, 9)):
        raise ValueError(f"长老 {teacher_id} 的升星参数使用了未知门槛")

    star_levels = []
    active_bonus = 0
    for level, threshold in enumerate(levels):
        raw_bonus = columns[8].get(threshold)
        if raw_bonus is not None:
            active_bonus = raw_bonus
        star_levels.append({"level": level, "threshold": threshold,
                            "attribute_bonus_raw": raw_bonus,
                            "attribute_bonus_percent": active_bonus / 100,
                            "craft_limit_increment": columns[9].get(threshold)})

    help_values = teachers.integers(row[12])
    help_threshold = None
    help_effects = []
    if help_values:
        help_threshold, *effect_ids = help_values
        if help_threshold not in levels:
            raise ValueError(f"长老 {teacher_id} 的长老助我使用了未知门槛")
        for eid in effect_ids:
            effect = effects.by_id[eid]
            raw = effects.text(effect[2])
            help_effects.append({"id": eid, "description": plain(raw), "description_raw": raw,
                                 "values": effects.integers(effect[3]),
                                 "extra_values": effects.integers(effect[4])})

    target_ids = teachers.integers(row[21])
    type_codes = teachers.integers(row[22])
    if target_ids or type_codes:
        if not target_ids or not type_codes or any(eid not in equip.by_id for eid in target_ids):
            raise ValueError(f"长老 {teacher_id} 的装备类型配置不完整")
    return {
        "teacher_id": teacher_id, "name": teachers.text(row[1]), "quality": row[7],
        "source": "Teacher",
        "level_source": {"thresholds": "Teacher[17]", "attribute_bonus_raw": "Teacher[8]",
                         "attribute_bonus_percent": "Assembly-CSharp/TeacherUtility.GetStarPropValue/GetStarEffectStr",
                         "craft_limit_increment": "Teacher[9]"},
        "levels": star_levels,
        "help": {"threshold": help_threshold, "effects": help_effects,
                 "source": "Teacher[12]/TeacherStarAffect"},
        "extra_parameters": {"values": teachers.integers(row[20]), "source": "Teacher[20]"},
        "equipment_type_additions": {"equipment_ids": target_ids, "type_codes": type_codes,
                                     "types": [TYPES[code] for code in type_codes],
                                     "source": "Teacher[21:23]/WanderingEquip"},
    }


def equipment_skill(skills, skill_id: int) -> dict:
    """导出装备被动及其参数。
    < Last Update @ 2026-11-29 17:37:00 >

    CHANGELOG
        - 2026-11-29 保留装备被动表的类型、文案和原始参数。
    """
    row = skills.by_id[skill_id]
    return {"id": skill_id, "type": row[1], "description": plain(skills.text(row[3])),
            "parameters": skills.integers(row[4]), "source": "WanderingEquipSkill"}


def awakening_effects(effects, skills, effect_ids) -> list[dict]:
    """关联觉醒档位的效果记录与装备被动。
    < Last Update @ 2026-11-29 17:37:00 >

    CHANGELOG
        - 2026-11-29 按 APK 效果主键解析觉醒参数和被动引用。
    """
    result = []
    for effect_id in effect_ids:
        row = effects.by_id[effect_id]
        kind, parameters = row[1], effects.integers(row[2])
        effect = {"id": effect_id, "type": kind, "parameters": parameters,
                  "source": "TeacherAwakenEffect"}
        if kind == 2:
            effect["equipment_skills"] = [equipment_skill(skills, skill_id) for skill_id in parameters]
        result.append(effect)
    return result


def collect_equipment(tables: dict) -> tuple[list[dict], dict, list[dict]]:
    """用游戏主键构建装备、阶级和术语记录。
    < Last Update @ 2026-11-29 17:37:00 >

    CHANGELOG
        - 2026-11-29 导出各阶装备的被动和红装逐档觉醒效果的原始参数。
        - 2026-11-28 从官方表关联长老星级、帮助和装备效果。
        - 2026-11-28 过滤历史剑装，排除原因随导出清单记录。
        - 2026-11-26 关联装备、技能、词条和长老配置。
    """
    equip, slots, skills, icons, tip_table = (tables[name] for name in (
        "WanderingEquip", "WanderingEquipSlot", "BattleSkill", "Icon", "TextDesc"))
    minimum_columns = {"WanderingEquip": 27, "WanderingEquipSlot": 8, "BattleSkill": 5, "Icon": 2,
                       "TextDesc": 2, "WanderingEquipSkill": 5, "Teacher": 23,
                       "TeacherAwakening": 11, "TeacherAwakenEffect": 3, "TeacherStarAffect": 5}
    for name, table in tables.items():
        if table.columns < minimum_columns[name]:
            raise ValueError(f"{name} 的字段数与已支持的布局不匹配")
    teachers = tables["Teacher"]
    teacher_effects = tables["TeacherStarAffect"]
    awakening = tables["TeacherAwakening"]
    awaken_effects = tables["TeacherAwakenEffect"]
    equip_skills = tables["WanderingEquipSkill"]
    wake_by_equip = defaultdict(list)
    for item in awakening.rows:
        wake_by_equip[item[10]].append(item)
    families = {}
    glossary = {}
    excluded = []

    for row in sorted(equip.rows, key=lambda r: r[0]):
        item_id, name, grade = row[0], equip.text(row[1]), row[18]
        main = icons.by_id.get(row[4])
        thumbnail = icons.by_id.get(row[5])
        main_name = icons.text(main[1]) if main else None
        small_name = icons.text(thumbnail[1]) if thumbnail else None
        if item_id in HISTORICAL_EQUIPMENT_IDS:
            excluded.append({"id": item_id, "name": name, "grade": grade, "sprite": main_name,
                             "reason": "historical_water_sword_variant"})
            continue
        sprite_key = (main_name or "").casefold()
        is_red = sprite_key.startswith("equip_rb_") and grade == row[7] == 5 and row[19] > 0
        is_regular = (
            sprite_key.startswith("equip_") and not sprite_key.startswith("equip_rb_")
            and 1 <= grade <= 4 and grade == row[7]
        )
        if not (is_red or is_regular):
            excluded.append({"id": item_id, "name": name, "grade": grade, "sprite": main_name})
            continue

        cells, element_codes = shape_for(slots, row[3])
        categories = equip.integers(row[16])
        family_id = f"red-{item_id}" if is_red else f"regular-{row[3]}"
        identity = {"id": family_id, "name": name, "kind": "red" if is_red else "regular",
                    "element": ELEMENTS.get(min(element_codes)) if len(element_codes) == 1 else None,
                    "element_codes": sorted(element_codes), "type": TYPES.get(categories[0]) if categories else None,
                    "types": [TYPES.get(code, str(code)) for code in categories if code],
                    "slot_id": row[3], "cells": cells}
        family = families.setdefault(family_id, {**identity, "grades": []})
        if any(family[key] != value for key, value in identity.items()):
            raise ValueError(f"同一个装备族包含不同的基础定义：{family_id}, {item_id}")

        skill = skills.by_id.get(row[9])
        raw = skills.text(skill[4]) if skill else None
        description = plain(raw) if raw is not None else None
        terms = []
        for match in LINKS.finditer(raw or ""):
            lid = int(match[1])
            label = plain(match[2]).strip("【】")
            link = {"id": lid, "label": label}
            if link not in terms:
                terms.append(link)
            if str(lid) not in glossary:
                source_row = tip_table.by_id.get(lid)
                source_text = tip_table.text(source_row[1]) if source_row else None
                text = plain(source_text) if source_text is not None else None
                glossary[str(lid)] = {"id": lid, "labels": [], "description": text,
                                      "description_raw": source_text,
                                      "numbers": numbers(text) if text else [],
                                      "source": "TextDesc" if source_row else None}
            if label not in glossary[str(lid)]["labels"]:
                glossary[str(lid)]["labels"].append(label)

        attrs = equip.integers(row[11])
        if len(attrs) % 2:
            raise ValueError(f"装备属性表出现不完整的键值对：{item_id}")
        stat_codes = dict(zip(attrs[::2], attrs[1::2]))
        version = {"id": item_id, "grade": grade,
                   "stats": {label: stat_codes.get(code, 0) for code, label in STAT_NAMES.items()},
                   "stat_codes": stat_codes, "resonance": row[19], "battle_skill_id": row[9],
                   "equipment_skills": [equipment_skill(equip_skills, skill_id)
                                        for skill_id in equip.integers(row[10])],
                   "description": description, "description_raw": raw,
                   "description_numbers": numbers(description) if description else [],
                   "terms": terms, "icon_ids": {"main": row[4], "thumbnail": row[5]},
                   "sprite_names": {"main": main_name, "thumbnail": small_name}}
        family["grades"].append(version)

        if not is_red:
            continue
        awaken_rows = sorted(wake_by_equip[item_id], key=lambda item: (item[1], item[0]))
        family["awakening"] = [
            {"level": a[1], "teacher_id": a[0], "title": awakening.text(a[2]),
             "description": plain(awakening.text(a[3])), "description_raw": awakening.text(a[3]),
             "numbers": numbers(plain(awakening.text(a[3]))),
             "effects": awakening_effects(awaken_effects, equip_skills, awakening.integers(a[6])),
             "source": "TeacherAwakening"}
            for a in awaken_rows
        ]
        family["teacher_star_config"] = [
            teacher_star_data(teachers, teacher_effects, equip, tid)
            for tid in sorted({a[0] for a in awaken_rows})
        ]

    result = list(families.values())
    names = defaultdict(list)
    for family in result:
        names[family["name"]].append(family["id"])
    for family in result:
        for effect in family.get("awakening", []):
            effect["equipment_mentions"] = [
                {"label": name, "ids": names[name]} for name in dict.fromkeys(re.findall(r"【(.*?)】", effect["description"]))
                if name in names
            ]
    return result, glossary, excluded
