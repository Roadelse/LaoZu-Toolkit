"""独立检查底板／间隙几何契约及六项可配置截图范围。

< Last Update @ 2026-10-13 21:28:16 >

CHANGELOG
  - 2026-10-13  统一全部单元格尺寸并由内部间隙推导最终范围。
  - 2026-10-13  外围像素归单元格并保留原棋盘范围。
  - 2026-10-13  实现颜色差识别及底板／间隙契约。
"""
from dataclasses import asdict, dataclass
import math


@dataclass(frozen=True)
class RangeConfig:
    """可配置的截图范围约束。

    < Last Update @ 2026-10-13 10:44:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    min_width_fraction: float = .80
    min_height_fraction: float = .20
    max_height_fraction: float = .60
    max_cell_aspect: float = 1.10
    max_margin_ratio: float = 1.50
    min_top_fraction: float = .40
    max_top_fraction: float = .60
    min_bottom_margin_fraction: float = .10
    max_bottom_margin_fraction: float = .30

    def __post_init__(self):
        """初始化时拒绝非法配置。

        < Last Update @ 2026-10-13 10:44:00 >

        CHANGELOG
          - 2026-10-13  实现颜色差识别及底板／间隙契约。
        """
        for key, value in asdict(self).items():
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError(f'{key} must be a finite number')
            if key.endswith('fraction') and not 0 <= value <= 1:
                raise ValueError(f'{key} must be between 0 and 1')
        for axis in ('height', 'top', 'bottom_margin'):
            if getattr(self, f'min_{axis}_fraction') >= getattr(self, f'max_{axis}_fraction'):
                raise ValueError(f'{axis} minimum must be below maximum')
        if self.max_cell_aspect < 1 or self.max_margin_ratio < 1:
            raise ValueError('Aspect and margin ratios must be at least 1')


def _number(value):
    """只接受有限的 JSON 数值，拒绝布尔值及字符串。

    < Last Update @ 2026-10-13 10:44:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('Coordinates must be finite JSON numbers')
    return value


def _equal(actual, expected):
    """以原图像素容差比较几何数值。

    < Last Update @ 2026-10-13 10:44:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    return abs(_number(actual) - expected) <= 1e-6


def _mapping_equal(actual, expected):
    """检查坐标映射各字段与预期一致。

    < Last Update @ 2026-10-13 10:44:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    return isinstance(actual, dict) and all(_equal(actual[k], v) for k, v in expected.items())


def check_contract(document, width, height):
    """独立核对 schema、6×7 底板与全部间隙，拒绝非法定位。

    < Last Update @ 2026-10-13 21:28:16 >

    CHANGELOG
      - 2026-10-13  统一全部单元格尺寸并由内部间隙推导最终范围。
      - 2026-10-13  外围像素归单元格并保留原棋盘范围。
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    reasons = []
    try:
        if not isinstance(document, dict):
            raise ValueError('Location must be a JSON object')
        if type(document.get('schema_version')) is not int or document['schema_version']!=4:
            reasons.append('SCHEMA_VERSION_MISMATCH')
        board = document.get('board')
        if not isinstance(board, dict):
            return ['NO_BOARD_GEOMETRY']
        if document.get('status') != 'ok':
            reasons.append('LOCATION_NOT_CONFIRMED')
        size = document['image']
        if (type(size['width']) is not int or type(size['height']) is not int
                or size['width'] != width or size['height'] != height):
            reasons.append('SOURCE_DIMENSION_MISMATCH')
        if type(board.get('rows')) is not int or type(board.get('cols')) is not int or board['rows'] != 6 or board['cols'] != 7:
            reasons.append('BOARD_DIMENSION_MISMATCH')
        x, y = _number(board['origin']['x']), _number(board['origin']['y'])
        px, py = _number(board['pitch_x']), _number(board['pitch_y'])
        gx, gy = _number(board['gap_width_x']), _number(board['gap_width_y'])
        if px <= 0 or py <= 0:
            return reasons + ['NONPOSITIVE_CELL_SIZE']
        if not 0 < gx < px or not 0 < gy < py:
            return reasons + ['INVALID_GAP_SIZE']
        if not _equal(board['cell_width'],px-gx) or not _equal(board['cell_height'],py-gy):
            reasons.append('CELL_SIZE_CONTRACT_MISMATCH')
        xs = [x]+[x+i*px-gx/2 for i in range(1,7)]+[x+7*px-gx]
        ys = [y]+[y+i*py-gy/2 for i in range(1,6)]+[y+6*py-gy]
        if not all(math.isfinite(v) for v in xs + ys):
            return reasons + ['NONFINITE_GRID_EXTENT']
        if x < 0 or y < 0 or xs[-1] > width or ys[-1] > height:
            reasons.append('OUT_OF_BOUNDS_GEOMETRY')
        for key, expected in [('x_lines', xs), ('y_lines', ys)]:
            actual = board[key]
            if not isinstance(actual, list) or len(actual) != len(expected) or not all(_equal(a, b) for a, b in zip(actual, expected)):
                reasons.append('GRID_LINE_CONTRACT_MISMATCH')
        if not _mapping_equal(board['bounds'], {'left': x, 'top': y, 'right': xs[-1], 'bottom': ys[-1]}):
            reasons.append('BOARD_BOUNDS_CONTRACT_MISMATCH')
        if not _mapping_equal(board['content_bounds'], {'left':x,'top':y,'right':xs[-1],'bottom':ys[-1]}):
            reasons.append('CONTENT_BOUNDS_CONTRACT_MISMATCH')
        expected_gaps=[]
        for axis,coords,thickness in [('vertical',xs,gx),('horizontal',ys,gy)]:
            for index,coordinate in enumerate(coords[1:-1],1):
                bounds={'left':x,'top':y,'right':xs[-1],'bottom':ys[-1]}
                if axis=='vertical': bounds.update(left=max(x,coordinate-thickness/2),right=min(xs[-1],coordinate+thickness/2))
                else: bounds.update(top=max(y,coordinate-thickness/2),bottom=min(ys[-1],coordinate+thickness/2))
                expected_gaps.append((axis,index,bounds))
        gaps=document['gaps']
        if not isinstance(gaps,list) or len(gaps)!=11:
            reasons.append('GAP_COUNT_MISMATCH')
        elif any(g['axis']!=axis or type(g['index']) is not int or g['index']!=index or not _mapping_equal(g['bounds'],bounds) for g,(axis,index,bounds) in zip(gaps,expected_gaps)):
            reasons.append('GAP_CONTRACT_MISMATCH')
        cells = document['cells']
        if not isinstance(cells, list) or len(cells) != 42:
            reasons.append('CELL_COUNT_MISMATCH')
        else:
            for index, cell in enumerate(cells):
                r, c = divmod(index, 7)
                lattice = {'left': xs[c], 'top': ys[r], 'right': xs[c+1], 'bottom': ys[r+1]}
                bounds = {'left':x+c*px,'top':y+r*py,'right':x+c*px+(px-gx),'bottom':y+r*py+(py-gy)}
                if not _equal(cell['width'],px-gx) or not _equal(cell['height'],py-gy):
                    reasons.append('CELL_SIZE_NOT_UNIFORM')
                center = {'x':(bounds['left']+bounds['right'])/2,'y':(bounds['top']+bounds['bottom'])/2}
                if (type(cell['row']) is not int or type(cell['col']) is not int
                        or cell['row'] != r+1 or cell['col'] != c+1
                        or not _mapping_equal(cell['bounds'], bounds)
                        or not _mapping_equal(cell['lattice_bounds'], lattice)
                        or not _mapping_equal(cell['center'], center)):
                    reasons.append('CELL_CONTRACT_MISMATCH')
                    break
    except (KeyError, TypeError, ValueError, OverflowError):
        reasons.append('MALFORMED_LOCATION_DOCUMENT')
    return list(dict.fromkeys(reasons))


def verify_ranges(document, width, height, config=None):
    """先检查几何契约，再逐项记录范围值、阈值与拒绝原因。

    < Last Update @ 2026-10-13 21:28:16 >

    CHANGELOG
      - 2026-10-13  统一全部单元格尺寸并由内部间隙推导最终范围。
      - 2026-10-13  外围像素归单元格并保留原棋盘范围。
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    config = config or RangeConfig()
    result = {'version': 'geometry-range-v4', 'parameters': asdict(config),
              'scope': 'geometry-contract-and-screenshot-ranges; not ground-truth correctness',
              'image': {'width': width, 'height': height}, 'checks': []}
    reasons = check_contract(document, width, height)
    result['contract'] = {'status': 'fail' if reasons else 'pass', 'reasons': reasons}
    if reasons:
        return result | {'status': 'invalid', 'reasons': reasons}
    b = document['board']; z = b['bounds']
    left, right = z['left'], width - z['right']
    # Both zero passes; one zero fails. Avoid nonfinite ratios in JSON.
    margin_ratio = max(left, right)/min(left, right) if min(left, right) > 0 else (1. if max(left, right) == 0 else None)
    specs = [
        ('BOARD_WIDTH_FRACTION', (z['right']-z['left'])/width, config.min_width_fraction, 1., True),
        ('BOARD_HEIGHT_FRACTION', (z['bottom']-z['top'])/height, config.min_height_fraction, config.max_height_fraction, False),
        ('CELL_ASPECT_RATIO', max(max(c['bounds']['right']-c['bounds']['left'],c['bounds']['bottom']-c['bounds']['top']) / min(c['bounds']['right']-c['bounds']['left'],c['bounds']['bottom']-c['bounds']['top']) for c in document['cells']), 1., config.max_cell_aspect, True),
        ('SIDE_MARGIN_RATIO', margin_ratio, 1., config.max_margin_ratio, True),
        ('BOARD_TOP_FRACTION', z['top']/height, config.min_top_fraction, config.max_top_fraction, True),
        ('BOTTOM_MARGIN_FRACTION', (height-z['bottom'])/height, config.min_bottom_margin_fraction, config.max_bottom_margin_fraction, True),
    ]
    for name, value, minimum, maximum, inclusive in specs:
        passed = value is not None and (minimum <= value <= maximum if inclusive else minimum < value < maximum)
        result['checks'].append({'criterion': name, 'value': value, 'minimum': minimum, 'maximum': maximum,
                                 'inclusive': inclusive, 'status': 'pass' if passed else 'fail'})
        if not passed:
            reasons.append(name + '_OUT_OF_RANGE')
    result['side_margins'] = {'left': left, 'right': right, 'ratio_definition': 'larger / smaller; both zero = 1; one zero = null (fail)'}
    return result | {'status': 'fail' if reasons else 'pass', 'reasons': reasons}
