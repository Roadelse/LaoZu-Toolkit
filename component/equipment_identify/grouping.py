"""只根据已确认格缝边提取装备连通分量，不读取角标、颜色或共鸣。

< Last Update @ 2026-10-17 01:13:49 >

CHANGELOG
  - 2026-10-17  删除规则候选与完整覆盖，未决边仅影响跨分量的确认状态。
"""


def group_cells(cells, edges):
    """以装备格为节点、joined 为无向边；分离邻边不禁止其他路径连通。

    < Last Update @ 2026-10-17 01:13:49 >

    CHANGELOG
      - 2026-10-17  接口不接收资源或规则，输出确定分量与跨分量未决边。
    """
    occupied = {(cell['row'], cell['col']) for cell in cells if cell['state'] == 'occupied'}
    adjacency = {key: set() for key in occupied}
    for edge in edges:
        a, b = tuple(edge['a']), tuple(edge['b'])
        if edge['state'] == 'joined' and a in occupied and b in occupied:
            adjacency[a].add(b)
            adjacency[b].add(a)
    remaining, groups = set(occupied), []
    while remaining:
        first = min(remaining)
        found, frontier = {first}, [first]
        while frontier:
            key = frontier.pop()
            for neighbor in adjacency[key]-found:
                found.add(neighbor)
                frontier.append(neighbor)
        remaining -= found
        groups.append(sorted(found))
    owner = {key: index for index, group in enumerate(groups) for key in group}
    uncertain = []
    internal_uncertain = 0
    for edge in edges:
        if edge['state'] != 'uncertain':
            continue
        a, b = tuple(edge['a']), tuple(edge['b'])
        if a not in owner or b not in owner:
            continue
        if owner[a] == owner[b]:
            internal_uncertain += 1
        else:
            uncertain.append({'a': list(a), 'b': list(b)})
    return groups, {'method': 'seam-connected-components',
                    'status': 'unresolved' if uncertain else 'confirmed' if groups else 'empty',
                    'component_count': len(groups), 'joined_edge_count': sum(len(v) for v in adjacency.values())//2,
                    'uncertain_boundaries': uncertain, 'internal_uncertain_edge_count': internal_uncertain,
                    'uses_equipment_fields': False}
