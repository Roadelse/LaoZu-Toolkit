"""同字段红装分组规则，供素材提取与识别共用。"""

from collections import defaultdict


def similar_red_groups(entries):
    """返回至少两个配置共用相同格形、属性、类别、品阶和共鸣的红装组。

    < Last Update @ 2026-12-05 02:26:22 >

    CHANGELOG
        - 2026-12-05 服务版原画缓存和静态版发布包共用素材范围。
    """
    groups = defaultdict(set)
    for identifier, (family, grade) in entries.items():
        if family["kind"] == "red":
            shape = tuple(sorted(map(tuple, family["cells"])))
            for kind in family["types"]:
                groups[shape, family["element"], kind, grade["grade"], grade["resonance"]].add(identifier)
    return [members for members in groups.values() if len(members) > 1]
