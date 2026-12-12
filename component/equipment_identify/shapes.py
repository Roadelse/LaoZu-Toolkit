"""装载固定朝向几何先验，不读取截图来源、装备绘画或历史识别结果。

< Last Update @ 2026-10-17 11:43:31 >

CHANGELOG
  - 2026-10-17  常规与红装形状彻底分开，红四格不继承常规定义。
  - 2026-10-17  增加属性／类型／格数形状检查，并显式支持红装形状分支。
"""
import json

from ..common import REPOSITORY


def load_catalog(config):
    """只读通用几何目录，校验格数、唯一性、四邻接与固定朝向坐标。

    < Last Update @ 2026-10-17 11:43:31 >

    CHANGELOG
      - 2026-10-17  来源清单不参与运行时，重复定义直接拒绝。
    """
    path = REPOSITORY/config['paths']['equipment_shapes']
    document = json.loads(path.read_text(encoding='utf-8'))
    if document.get('schema_version')!=2 or document.get('orientation')!='fixed':
        raise ValueError('Unsupported equipment shape catalog')
    catalog = {}
    for entry in document['entries']:
        if any(len(c)!=2 or any(type(v) is not int or v<0 for v in c) for c in entry['cells']):
            raise ValueError('Shape coordinates must be nonnegative integer pairs')
        cells = tuple(sorted(tuple(c) for c in entry['cells']))
        key = (entry['element'],entry['type'],entry['cell_count'],entry['quality_profile'])
        profile = entry['quality_profile']
        allowed = config['equipment_identify']['rules'].get(f'{profile}_cell_counts', [])
        if (key in catalog or len(set(cells))!=entry['cell_count'] or len(cells)!=entry['cell_count'] or not cells
                or profile not in ('normal','red') or entry['cell_count'] not in allowed
                or min(r for r,c in cells)!=0 or min(c for r,c in cells)!=0):
            raise ValueError(f'Invalid shape prior: {key}')
        reached,frontier = {cells[0]},[cells[0]]
        while frontier:
            r,c = frontier.pop()
            for other in ((r-1,c),(r+1,c),(r,c-1),(r,c+1)):
                if other in cells and other not in reached:
                    reached.add(other);frontier.append(other)
        if len(reached)!=len(cells):
            raise ValueError(f'Disconnected shape prior: {key}')
        catalog[key] = cells
    return catalog


def check_shape(item,catalog):
    """只做平移归一化比较；缺项、旋转或镜像不能自动当作匹配。

    < Last Update @ 2026-10-17 11:43:31 >

    CHANGELOG
      - 2026-10-17  常规与红装分别查询，禁止跨体系回退或共享 any 形状。
    """
    profile = 'red' if item['quality']=='red' else 'normal'
    key = (item['element'],item['type'],item['cell_count'])
    expected = catalog.get((*key,profile))
    top,left = min(r for r,c in item['cells']),min(c for r,c in item['cells'])
    actual = tuple(sorted((r-top,c-left) for r,c in item['cells']))
    return {'status':'unknown' if expected is None else 'pass' if expected==actual else 'fail',
            'key':list(key),'quality_profile':profile,
            'expected_cells':[list(c) for c in expected] if expected else None,
            'observed_cells':[list(c) for c in actual]}
