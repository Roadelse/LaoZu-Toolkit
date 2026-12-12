"""冻结自洽分量，仅对剩余相邻初始分量逐级尝试整块合并，禁止拆分。

< Last Update @ 2026-10-17 11:03:14 >

CHANGELOG
  - 2026-10-17  合并候选须同时通过独立读数、品级、共鸣及固定形状检查。
"""
from collections import Counter

from .grouping import group_cells
from .readings import describe_equipment


def normalized(cells):
    """平移归一化候选，不旋转或镜像。

    < Last Update @ 2026-10-17 11:03:14 >

    CHANGELOG
      - 2026-10-17  在昂贵读取前排除几何上不存在的候选。
    """
    top,left = min(r for r,c in cells),min(c for r,c in cells)
    return tuple(sorted((r-top,c-left) for r,c in cells))


def spanning_links(nodes,links):
    """选取连接初始分量的最强边生成树，只提交实际用到的弱连接证据。

    < Last Update @ 2026-10-17 11:03:14 >

    CHANGELOG
      - 2026-10-17  不把同件所有相邻边都伪装为直接贯通。
    """
    owners = {node:node for node in nodes}
    selected = []
    for a,b,score,edge in sorted(links,key=lambda link:-link[2]):
        if a not in owners or b not in owners or owners[a]==owners[b]:
            continue
        previous,replacement = owners[b],owners[a]
        for key in owners:
            if owners[key]==previous:owners[key]=replacement
        selected.append((score,edge))
    return selected if len(selected)==len(nodes)-1 else []


def choose_merges(cluster,candidates,atoms,options):
    """比较只含合法合并与保留原分量的解释，竞争不清或超预算则不强行确定。

    < Last Update @ 2026-10-17 11:03:14 >

    CHANGELOG
      - 2026-10-17  优先解释更多未自洽单元格；相近解释只接受共同合并。
    """
    by_node = {node:[] for node in cluster}
    for index,candidate in enumerate(candidates):
        for node in candidate['nodes']:by_node[node].append(index)
    stack = [(frozenset(cluster),(),0,0.)]
    solutions = []
    best_resolved,visits = 0,0
    while stack and visits<options['max_cover_visits']:
        remaining,selected,resolved,score = stack.pop();visits+=1
        if resolved+sum(len(atoms[n]) for n in remaining)<best_resolved:
            continue
        if not remaining:
            if resolved>best_resolved:
                solutions=[];best_resolved=resolved
            if resolved==best_resolved:
                solutions.append((score,selected))
            continue
        node = min(remaining,key=lambda n:(len([i for i in by_node[n] if candidates[i]['nodes']<=remaining]),n))
        stack.append((remaining-{node},selected,resolved,score))
        for index in by_node[node]:
            candidate = candidates[index]
            if candidate['nodes']<=remaining:
                stack.append((remaining-candidate['nodes'],selected+(index,),resolved+len(candidate['cells']),score+candidate['score']))
    report = {'visits':visits,'resolved_cells':best_resolved,'truncated':bool(stack)}
    if stack or not solutions:
        return [],report
    best_score = max(score for score,selected in solutions)
    competitive = [set(selected) for score,selected in solutions if best_score-score<options['min_solution_margin']]
    report.update(competing_solutions=len(competitive),score=round(best_score,6))
    if len(competitive)>options['max_competing_solutions']:
        report['truncated']=True
        return [],report
    common = set.intersection(*competitive) if competitive else set()
    return sorted(common),report


def recover_groups(image,cells,edges,resources):
    """第一轮严格连接不可拆；仅使非自洽候选通过逐级合并，记录每次解释。

    < Last Update @ 2026-10-17 11:03:14 >

    CHANGELOG
      - 2026-10-17  自洽分组冻结，内部候选读取缓存不污染最终角标角色。
    """
    initial,_ = group_cells(cells,edges)
    atoms = [frozenset(group) for group in initial]
    indexed = {(c['row'],c['col']):c for c in cells}
    atom_of = {key:index for index,group in enumerate(atoms) for key in group}
    reading_cache,evaluations = {},{}

    def evaluate(keys):
        """对具体候选固定角标位置独立读取，不将期望数字传给分类器。

        < Last Update @ 2026-10-17 11:03:14 >

        CHANGELOG
          - 2026-10-17  候选只缓存本图的原始位置读数，最终输出另行提交。
        """
        keys = frozenset(keys)
        if keys not in evaluations:
            evaluations[keys] = describe_equipment(image,keys,'candidate',indexed,resources,cache=reading_cache,record=False)
        return evaluations[keys]

    initial_items = [evaluate(group) for group in atoms]
    locked = {i for i,item in enumerate(initial_items) if item['status']=='ok'}
    remaining = set(range(len(atoms)))-locked
    final_groups = [atoms[i] for i in sorted(locked)]
    initial_records = [{'id':i,'cells':[list(c) for c in sorted(group)],'locked':i in locked,
                        'reasons':initial_items[i]['reasons']} for i,group in enumerate(atoms)]
    options = resources['options']['recovery']
    geometries = set(resources['shape_catalog'].values())
    max_area = max(len(shape) for shape in geometries)
    accepted_records,rounds = [],[]
    for level in range(1,len(options['levels'])+1):
        links = []
        adjacency = {node:set() for node in remaining}
        for edge in edges:
            if edge['state']=='excluded':continue
            a,b = atom_of[tuple(edge['a'])],atom_of[tuple(edge['b'])]
            observation = edge['relaxations'][level-1]
            if a in remaining and b in remaining and a!=b and observation['eligible']:
                adjacency[a].add(b);adjacency[b].add(a)
                links.append((a,b,observation['foreground_fraction'],edge))
        unseen = set(remaining)
        clusters = []
        while unseen:
            first = min(unseen);found,frontier={first},[first]
            while frontier:
                node=frontier.pop()
                for other in adjacency[node]-found:found.add(other);frontier.append(other)
            unseen-=found;clusters.append(found)
        round_record = {'level':level,'candidate_count':0,'clusters':[]}
        for cluster in clusters:
            if len(cluster)<2:continue
            queue = [frozenset((node,)) for node in sorted(cluster)]
            seen=set(queue);position=0;candidates=[];truncated=False
            while position<len(queue):
                nodes=queue[position];position+=1
                keys=frozenset().union(*(atoms[node] for node in nodes))
                if len(keys)>max_area:continue
                if len(nodes)>1 and normalized(keys) in geometries:
                    item=evaluate(keys)
                    if item['status']=='ok':
                        tree=spanning_links(nodes,links)
                        if tree:candidates.append({'nodes':nodes,'cells':keys,'tree':tree,'score':sum(s for s,e in tree)})
                if len(keys)==max_area:continue
                frontier=set().union(*(adjacency[node] for node in nodes))-nodes
                for other in sorted(frontier):
                    expanded=nodes|{other}
                    if expanded in seen:continue
                    seen.add(expanded);queue.append(expanded)
                    if len(queue)>options['max_candidate_states']:
                        truncated=True;break
                if truncated:break
            round_record['candidate_count']+=len(candidates)
            chosen,search = ([],{'truncated':True,'reason':'CANDIDATE_SEARCH_BUDGET'}) if truncated else choose_merges(cluster,candidates,atoms,options)
            round_record['clusters'].append({'initial_components':sorted(cluster),'candidate_count':len(candidates),**search})
            for index in chosen:
                candidate=candidates[index]
                if not candidate['nodes']<=remaining:continue
                final_groups.append(candidate['cells']);remaining-=candidate['nodes']
                record={'level':level,'initial_components':sorted(candidate['nodes']),
                        'cells':[list(c) for c in sorted(candidate['cells'])],'links':[],
                        'observed_resonance':evaluate(candidate['cells'])['resonance']['observed_value'],
                        'shape_check':evaluate(candidate['cells'])['shape_check']}
                for score,edge in candidate['tree']:
                    edge['recovery']={'accepted':True,'level':level,'reason':'FIELDS_RESONANCE_AND_SHAPE_PASS'}
                    record['links'].append({'a':edge['a'],'b':edge['b']})
                accepted_records.append(record)
        rounds.append(round_record)
        if not remaining:break
    final_groups.extend(atoms[i] for i in sorted(remaining))
    final_groups.sort(key=lambda group:min(group))
    owner={key:index for index,group in enumerate(final_groups) for key in group}
    good={index for index,group in enumerate(final_groups) if evaluate(group)['status']=='ok'}
    uncertain,validated=[],[]
    for edge in edges:
        if edge['state']!='uncertain' or edge.get('recovery',{}).get('accepted'):continue
        a,b=tuple(edge['a']),tuple(edge['b'])
        if owner[a]==owner[b]:continue
        boundary={'a':list(a),'b':list(b)}
        if owner[a] in good and owner[b] in good:
            edge['decision']='kept_separate_valid_equipment';validated.append(boundary)
        else:uncertain.append(boundary)
    report={'method':'strict-components-then-validated-merges','status':'confirmed' if not remaining and not uncertain else 'unresolved',
            'strict_component_count':len(atoms),'component_count':len(final_groups),'locked_component_count':len(locked),
            'initial_components':initial_records,'accepted_merges':accepted_records,'rounds':rounds,
            'uncertain_boundaries':uncertain,'validated_separate_boundaries':validated,
            'candidate_reading_count':len(reading_cache),'candidate_evaluation_count':len(evaluations),
            'rejected_candidate_reasons':dict(Counter(reason for item in evaluations.values() if item['status']!='ok' for reason in item['reasons'])),
            'uses_equipment_fields':True,'splits_initial_components':False}
    return [sorted(group) for group in final_groups],report,reading_cache
