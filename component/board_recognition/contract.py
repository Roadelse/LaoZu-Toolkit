"""由等尺寸单元格与内部格缝组成最终棋盘，初定位 box 不决定最终边界。

< Last Update @ 2026-10-13 21:25:00 >

CHANGELOG
  - 2026-10-13  统一全部单元格尺寸，由内部格距和厚度推导最终范围。
  - 2026-10-13  实现颜色差识别及底板／间隙契约。
"""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Grid:
    """原点是第一格左上外沿，格距为格宽加间隙，所有格子使用同一尺寸。

    < Last Update @ 2026-10-13 21:25:00 >

    CHANGELOG
      - 2026-10-13  外缘格不再吸收外围留白，原点改为实际单元格阵列原点。
    """
    x: float
    y: float
    pitch_x: float
    pitch_y: float
    gap_x: float = 4.
    gap_y: float = 4.

    def to_dict(self):
        """导出实际外沿与内部格缝中心，完整范围宽 7px-gx、高 6py-gy。

        < Last Update @ 2026-10-13 21:25:00 >

        CHANGELOG
          - 2026-10-13  首末边界为单元格外沿，中间边界为内部格缝中心。
        """
        right = (self.x + 6 * self.pitch_x) + (self.pitch_x - self.gap_x)
        bottom = (self.y + 5 * self.pitch_y) + (self.pitch_y - self.gap_y)
        xs = [self.x] + [self.x + c * self.pitch_x - self.gap_x / 2 for c in range(1, 7)] + [right]
        ys = [self.y] + [self.y + r * self.pitch_y - self.gap_y / 2 for r in range(1, 6)] + [bottom]
        bounds = {'left': self.x, 'top': self.y, 'right': right, 'bottom': bottom}
        return {
            'rows': 6, 'cols': 7, 'origin': {'x': self.x, 'y': self.y},
            'pitch_x': self.pitch_x, 'pitch_y': self.pitch_y,
            'gap_width_x': self.gap_x, 'gap_width_y': self.gap_y,
            'cell_width': self.pitch_x - self.gap_x, 'cell_height': self.pitch_y - self.gap_y,
            'bounds': bounds, 'content_bounds': bounds.copy(), 'cell_size_scope': 'uniform-all-cells',
            'bounds_source': 'uniform-cells-and-internal-gaps', 'x_lines': xs, 'y_lines': ys,
        }

    @classmethod
    def from_dict(cls, board):
        """读取实际阵列原点、格距与间隙厚度。

        < Last Update @ 2026-10-13 21:25:00 >

        CHANGELOG
          - 2026-10-13  使用 schema 4 的单元格外沿原点。
        """
        return cls(board['origin']['x'], board['origin']['y'], board['pitch_x'], board['pitch_y'],
                   board['gap_width_x'], board['gap_width_y'])

    def cells(self):
        """42 格共享相同 width/height，各格直接由阵列原点和格距平移得到。

        < Last Update @ 2026-10-13 21:25:00 >

        CHANGELOG
          - 2026-10-13  所有格子包含角格均使用同一宽高，不设置外围例外。
        """
        board = self.to_dict()
        xs, ys = board['x_lines'], board['y_lines']
        width, height = board['cell_width'], board['cell_height']
        cells = []
        for r in range(6):
            for c in range(7):
                left, top = self.x + c * self.pitch_x, self.y + r * self.pitch_y
                bounds = {'left': left, 'top': top, 'right': left + width, 'bottom': top + height}
                cells.append({
                    'row': r + 1, 'col': c + 1, 'width': width, 'height': height, 'bounds': bounds,
                    'lattice_bounds': {'left': xs[c], 'top': ys[r], 'right': xs[c + 1], 'bottom': ys[r + 1]},
                    'center': {'x': (bounds['left'] + bounds['right']) / 2,
                               'y': (bounds['top'] + bounds['bottom']) / 2},
                })
        return cells

    def gaps(self):
        """输出仅位于相邻单元格之间的 6 纵、5 横格缝。

        < Last Update @ 2026-10-13 21:25:00 >

        CHANGELOG
          - 2026-10-13  格缝只覆盖最终阵列范围，不包含外围留白。
        """
        board = self.to_dict()
        gaps = []
        for axis, coordinates, thickness in [('vertical', board['x_lines'], self.gap_x),
                                               ('horizontal', board['y_lines'], self.gap_y)]:
            for index, coordinate in enumerate(coordinates[1:-1], 1):
                bounds = board['bounds'].copy()
                if axis == 'vertical':
                    bounds.update(left=self.x+(index-1)*self.pitch_x+(self.pitch_x-self.gap_x),
                                  right=self.x+index*self.pitch_x)
                else:
                    bounds.update(top=self.y+(index-1)*self.pitch_y+(self.pitch_y-self.gap_y),
                                  bottom=self.y+index*self.pitch_y)
                gaps.append({'axis': axis, 'index': index, 'bounds': bounds})
        return gaps

    def in_bounds(self, width, height):
        """只用最终格阵列范围检查原图边界，并拒绝非法尺寸。

        < Last Update @ 2026-10-13 21:25:00 >

        CHANGELOG
          - 2026-10-13  检查 7px-gx、6py-gy 的最终范围。
        """
        values = (self.x, self.y, self.pitch_x, self.pitch_y, self.gap_x, self.gap_y)
        return (all(math.isfinite(v) for v in values)
                and 0 < self.gap_x < self.pitch_x and 0 < self.gap_y < self.pitch_y
                and self.x >= 0 and self.y >= 0
                and self.x + 7 * self.pitch_x - self.gap_x <= width
                and self.y + 6 * self.pitch_y - self.gap_y <= height)
