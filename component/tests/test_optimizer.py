"""优化计分、启发式优先级和位板证明的回归。

< Last Update @ 2026-12-04 00:23:54 >

CHANGELOG
    - 2026-11-29 核对截图裁片、内部格缝、凹形空缺及锁格。
    - 2026-11-29 对照小棋盘穷举，并核对 APK 觉醒和相邻效果。
"""

from dataclasses import replace
from itertools import product
import random
import unittest
from unittest.mock import patch

from component.optimizer.scoring import (
    DEFAULT_CATALOG, SCORE_SCALE, EquipmentAddition, Item, Scene, Scoring, compile_scoring, evaluate,
    load_scene, placements_for, read_json,
)
from component.optimizer.search import SearchResult, deep, heuristic, pack
from component.optimizer.solver import optimize


class OptimizerTests(unittest.TestCase):
    """验证真实效果和小棋盘上的独立穷举。

    < Last Update @ 2026-12-04 00:23:54 >
    """

    def test_layout_png_preserves_screenshot_cells_and_seams(self):
        """移动凹形装备时保留内部格缝，锁格和相邻件之间的格缝仍独立。

        < Last Update @ 2026-11-30 15:39:24 >

        CHANGELOG
            - 2026-11-30 核对没有空格裁片时的旋涡补图和锁格原像素。
        """
        try:
            from PIL import Image
            from component.optimizer.rendering import render_board
        except ImportError:
            self.skipTest("导出 PNG 需要图像依赖")

        def cell(row, col, left, top, state="available_empty"):
            x, y = left + (col - 1) * 15, top + (row - 1) * 15
            return {"row": row, "col": col, "state": state,
                    "bounds": {"left": x, "top": y, "right": x + 12, "bottom": y + 12}}

        board = [cell(row, col, 8, 50, {(1, 2): "unavailable", (1, 3): "occupied"}.get(
            (row, col), "available_empty")) for row in (1, 2) for col in (1, 2, 3)]
        concave = [(1, 1), (2, 1), (2, 2)]
        recognition = {
            "board": {"board": {"bounds": {"left": 8, "top": 50, "right": 50, "bottom": 77}},
                      "cells": board, "gap_segments": [{"row": 1, "col": 1, "kind": "vertical",
                                                       "bounds": [20, 50, 23, 62]}]},
            "inside": {"equipment": [{"instance_id": "B", "cells": [(1, 3)], "cell_geometry": [board[2]]}]},
            "outside": {"equipment": [{"instance_id": "A", "cells": concave,
                                       "cell_geometry": [cell(row, col, 30, 5) for row, col in concave]}]},
        }
        layout = {"grid": [["A", "#", "."], ["A", "A", "B"]],
                  "placements": [{"instance_id": "A", "cells": concave},
                                 {"instance_id": "B", "cells": [(2, 3)]}]}
        source = Image.new("RGB", (72, 80), (20, 30, 40))
        source.paste((180, 0, 0), (30, 5, 57, 32))
        source.paste((220, 180, 0), (42, 20, 45, 32))
        source.paste((0, 210, 180), (30, 17, 42, 20))
        source.paste((230, 0, 230), (42, 17, 57, 20))
        source.paste((81, 84, 94), (23, 50, 35, 62))
        source.paste((98, 115, 83), (8, 50, 20, 62))
        source.paste((0, 120, 0), (38, 50, 50, 62))
        picture = render_board(layout, recognition, source)
        self.assertEqual(picture.size, (42, 27))
        self.assertEqual(picture.getpixel((5, 5)), (180, 0, 0))
        self.assertEqual(picture.getpixel((13, 20)), (220, 180, 0))
        self.assertEqual(picture.getpixel((5, 13)), (0, 210, 180))
        self.assertEqual(picture.getpixel((13, 13)), (20, 30, 40))
        self.assertEqual(picture.getpixel((19, 6)), (81, 84, 94))
        self.assertEqual(picture.getpixel((34, 6)), (98, 115, 83))
        self.assertEqual(picture.getpixel((28, 20)), (20, 30, 40))
        self.assertEqual(picture.getpixel((34, 20)), (0, 120, 0))
        layout = {"grid": [["C", "#", "."], ["C", "C", "D"]],
                  "placements": [{"instance_id": "C", "cells": concave},
                                 {"instance_id": "D", "cells": [(2, 3)]}]}
        sprite = Image.new("RGBA", (5, 5), (0, 0, 0, 0))
        result = render_board(layout, recognition, source, copies={"C": "A"},
                              added_art={"D": (sprite, (12, 34, 56))})
        self.assertEqual(result.getpixel((13, 20)), (220, 180, 0))
        self.assertEqual(result.getpixel((34, 20)), (12, 34, 56))

        recognition["board"]["cells"] = [
            dict(cell, state="occupied") if cell["state"] == "available_empty" else cell for cell in board
        ]
        empty_tile = Image.new("RGB", (12, 12), (77, 88, 99))
        result = render_board(layout, recognition, source, copies={"C": "A"},
                              added_art={"D": (sprite, (12, 34, 56))}, empty_tile=empty_tile)
        self.assertEqual(result.getpixel((34, 6)), (77, 88, 99))
        self.assertEqual(result.getpixel((19, 6)), (81, 84, 94))

    def test_original_catalog_effects(self):
        """红装逐档选取被动，非红装火苗不改变计分。"""
        if not DEFAULT_CATALOG.is_file():
            self.skipTest("需要本地 APK 目录")
        catalog = read_json(DEFAULT_CATALOG)
        by_id = {grade["id"]: (item, grade) for item in catalog["equipment"] for grade in item["grades"]}
        identifiers = [(150103, 5), (150103, 0), (140705, 3)]
        outside = []
        for index, (identifier, awakening) in enumerate(identifiers):
            item, grade = by_id[identifier]
            outside.append({"equipment_id": identifier, "instance_id": f"O{index}", "shape": item["cells"],
                            "metadata": {**item, **grade}, "awakening": {"level": awakening}})
        recognition = {
            "schema_version": 1, "status": "ok", "verification": {"status": "pass"},
            "inside": {"equipment": []}, "outside": {"equipment": outside},
            "board": {"board": {"rows": 6, "cols": 7},
                      "cells": [{"row": r, "col": c, "state": "available_empty"}
                                for r in range(1, 7) for c in range(1, 8)]},
        }
        scene = load_scene(recognition, catalog)
        self.assertEqual(next(iter(scene.teachers.values()))["estimated_stars"], 5)
        self.assertEqual(scene.items[2].awakening, 0)
        attack = compile_scoring(scene, "attack")
        self.assertEqual(attack.base[0] / SCORE_SCALE, 348.75)
        self.assertEqual(attack.adjacent[0][1] / SCORE_SCALE, 104.625)
        self.assertEqual(attack.base[2] / SCORE_SCALE, 82)
        self.assertEqual(compile_scoring(scene, "resonance").adjacent[0][1] / SCORE_SCALE, 25.2)
        recognition["status"] = "partial"
        recognition["board"]["status"] = recognition["inside"]["status"] = "ok"
        recognition["outside"].update(status="partial", reasons=["AWAKENING_LEVEL_UNRESOLVED"])
        outside[0]["awakening"]["level"] = None
        self.assertEqual(len(load_scene(recognition, catalog).warnings), 1)
        hidden_record = outside.pop(0)
        hidden_record["cells"] = [[row + 1, col + 1] for row, col in hidden_record["shape"]]
        recognition["inside"]["equipment"].append(hidden_record)
        for cell in recognition["board"]["cells"]:
            if [cell["row"], cell["col"]] in hidden_record["cells"]:
                cell["state"] = "occupied"
        edited = load_scene(recognition, catalog, hidden={"O0"}, additions=(EquipmentAddition("A1", 140705),))
        self.assertEqual(edited.available.bit_count(), 42)
        self.assertEqual([item.instance_id for item in edited.items], ["O1", "O2", "A1"])
        self.assertEqual(edited.items[-1].source, "added")
        self.assertEqual(edited.items[-1].original, -1)
        self.assertFalse(edited.warnings)
        self.assertEqual(next(iter(edited.teachers.values()))["estimated_stars"], 1)

        # 棋盘内和上方的同名红装共用持有上限，隐藏只影响是否参与求解。
        with self.assertRaisesRegex(ValueError, "金辉裂穹.*最多 2 件"):
            load_scene(recognition, catalog, hidden={"O0", "A2"}, additions=(EquipmentAddition("A2", 150103),))
        different_name = load_scene(recognition, catalog, additions=(EquipmentAddition("A2", 250103),))
        self.assertEqual(different_name.items[-1].equipment_id, 250103)

    def test_score_first_and_fill_first(self):
        """最优模式可从指标优先切换为占格优先。

        < Last Update @ 2026-12-03 23:24:14 >

        CHANGELOG
            - 2026-12-03 通过公开求解入口验证优先满格及其最优证明。
        """
        shapes = (tuple((0, col) for col in range(3)), ((0, 0), (0, 1)), ((0, 0), (0, 1)))
        items = tuple(Item(str(i), min(i, 1), str(i), "outside", "金", (), shape, 0, {}, 0,
                           None, (), (), placements_for(shape, 1, 4, 15), -1)
                      for i, shape in enumerate(shapes))
        scene = Scene(1, 4, 15, items, {}, ())
        empty = ((0, 0, 0),) * 3
        scoring = Scoring((100, 1, 1), empty, empty)
        quick = heuristic(scene, scoring, .03, 1)
        self.assertEqual(evaluate(scene, scoring, quick.choices), (2, 4))
        with (patch("component.optimizer.solver.load_scene", return_value=scene),
              patch("component.optimizer.solver.compile_scoring", return_value=scoring)):
            normal = optimize({"image": "example"}, {}, "deep", "attack", .2, 1)
            packed = optimize({"image": "example"}, {}, "deep", "attack", .2, 1, fill_first=True)
        for result, fill_first, area, score in ((normal, False, 3, 100), (packed, True, 4, 2)):
            self.assertEqual(result["fill_first"], fill_first)
            self.assertEqual(result["ordering"], ["occupied_cells", "score"] if fill_first else ["score", "occupied_cells"])
            self.assertEqual(result["after"]["occupied_cells"], area)
            self.assertEqual(result["after"]["scores"]["attack"], score / SCORE_SCALE)
            self.assertTrue(result["search"]["proven_optimal"])

    def test_bitboard_matches_exhaustive_search(self):
        """用坐标集合而非求解器掩码独立验证最优值及超时上界。"""
        randomizer = random.Random(739)
        shapes = (((0, 0),), ((0, 0), (0, 1)), ((0, 1), (1, 0), (1, 1)))
        for trial in range(48):
            locked = sum(1 << cell for cell in randomizer.sample(range(6), trial % 4))
            available = 0b111111 ^ locked
            budget = trial // 4 % 4
            budget = min(budget, locked.bit_count())
            expandable = locked if budget else 0
            repeated = trial % 3 == 0
            chosen_shapes = randomizer.choices(shapes, k=4)
            if repeated:
                chosen_shapes[1] = chosen_shapes[0]
            items = tuple(Item(str(i), 0 if repeated and i == 1 else i,
                               str(i), "outside", "金", (), shape, 0, {}, 0,
                               None, (), (), placements_for(shape, 2, 3, available | expandable), -1)
                          for i, shape in enumerate(chosen_shapes))
            scene = Scene(2, 3, available, items, {}, (), expandable, budget)
            base = [randomizer.randrange(6) for _ in items]
            adjacent = [[0] * 4 for _ in items]
            bag = [[0] * 4 for _ in items]
            for i, _ in enumerate(items):
                for j in range(i):
                    adjacent[i][j] = adjacent[j][i] = randomizer.randrange(12)
                    bag[i][j] = bag[j][i] = randomizer.randrange(6)
            if repeated:
                base[1] = base[0]
                for other in (2, 3):
                    adjacent[other][1] = adjacent[1][other] = adjacent[0][other]
                    bag[other][1] = bag[1][other] = bag[0][other]
            scoring = Scoring(base, adjacent, bag)
            expected = (0, 0)
            fill_expected = (0, 0)
            choices = [[None, *(option.cells for option in item.placements)] for item in items]
            for candidate in product(*choices):
                occupied = set()
                score = 0
                for i, cells in enumerate(candidate):
                    if cells is None:
                        continue
                    if occupied.intersection(cells):
                        break
                    occupied.update(cells)
                    score += base[i]
                    for j, other in enumerate(candidate[:i]):
                        if other is None:
                            continue
                        score += bag[i][j]
                        if any(abs(a - c) + abs(b - d) == 1 for a, b in cells for c, d in other):
                            score += adjacent[i][j]
                else:
                    used_locked = sum(bool(locked & (1 << ((row - 1) * 3 + col - 1)))
                                      for row, col in occupied)
                    if used_locked <= budget:
                        expected = max(expected, (score, len(occupied)))
                        fill_expected = max(fill_expected, (len(occupied), score))
            with self.subTest(trial=trial):
                result = deep(scene, scoring, .15, trial)
                self.assertEqual(result.status, "optimal")
                self.assertEqual(evaluate(scene, scoring, result.choices), expected)
                self.assertEqual(result.upper_score, expected[0])
                ordered = deep(scene, scoring, .15, trial, fill_first=True)
                self.assertEqual(ordered.status, "optimal")
                self.assertEqual(evaluate(scene, scoring, ordered.choices)[::-1], fill_expected)
                quick = heuristic(scene, scoring, .02, trial)
                self.assertLessEqual(evaluate(scene, scoring, quick.choices)[1], available.bit_count() + budget)
                limited = deep(scene, scoring, .01, trial)
                self.assertLessEqual(evaluate(scene, scoring, limited.choices), expected)
                self.assertGreaterEqual(limited.upper_score, expected[0])

    def test_pack_keeps_higher_grade_when_filling_more_cells_would_drop_it(self):
        """放不全时，低品级多占一格也不能挤掉高品级。"""
        single = ((0, 0),)
        domino = ((0, 0), (0, 1))
        scene = Scene(1, 4, 0b0111, (), {}, ())
        for grade in (2, 3, 4, 5):
            with self.subTest(grade=grade):
                items = tuple(Item(
                    str(i), i, str(i), "outside", "金", (), shape, 0, {}, 0, None, (), (),
                    placements_for(shape, 1, 4, scene.available), -1, grade=item_grade,
                ) for i, (shape, item_grade) in enumerate(((single, grade), (single, grade), (domino, grade - 1))))
                # 选两件单格装备留下一个空格；低品级多格装备不能挤掉其中一件。
                result = pack(replace(scene, items=items), .15, 1)
                self.assertEqual(result.status, "packing_infeasible")
                self.assertEqual(tuple(choice >= 0 for choice in result.choices), (True, True, False))

    def test_pack_prefers_resonance_after_filling_available_cells(self):
        """相同占格的装入方案优先保留实际共鸣更高的装备。

        < Last Update @ 2026-12-03 19:49:00 >

        CHANGELOG
            - 2026-12-03 覆盖初始棋盘已填满，但待装入同形装备更高分的情况。
        """
        shape = ((0, 0), (0, 1))
        placements = placements_for(shape, 1, 3, 0b011)
        items = tuple(Item(str(i), i, str(i), "inside" if i == 0 else "outside", "金", (), shape,
                           resonance, {}, 0, None, (), (), placements, 0 if i == 0 else -1)
                      for i, resonance in enumerate((6, 24)))
        scene = Scene(1, 3, 0b011, items, {}, ())
        empty = ((0, 0),) * 2
        scoring = Scoring((6, 24), empty, empty)
        result = pack(scene, .15, 1, scoring=scoring)
        self.assertEqual(result.status, "packing_infeasible")
        self.assertEqual(result.choices, (-1, 0))

    def test_pack_balances_resonance_against_equipment_count(self):
        """两种方案占格相同时，按每件的固定加权区分附近的共鸣差。

        < Last Update @ 2026-12-03 19:50:00 >

        CHANGELOG
            - 2026-12-03 共鸣差超过一件装备的权重时，允许选择件数更少的方案。
        """
        shapes = (((0, 0), (0, 1)), ((0, 0),), ((0, 0),))
        items = tuple(Item(str(i), i, str(i), "outside", "金", (), shape, 0, {}, 0, None, (), (),
                           placements_for(shape, 1, 3, 0b011), -1)
                      for i, shape in enumerate(shapes))
        scene = Scene(1, 3, 0b011, items, {}, ())
        empty = ((0, 0, 0),) * 3
        for resonance, expected in ((20, (False, True, True)), (23, (True, False, False))):
            with self.subTest(resonance=resonance):
                scoring = Scoring(tuple(value * SCORE_SCALE for value in (resonance, 8, 8)), empty, empty)
                result = pack(scene, .15, 1, scoring=scoring)
                self.assertEqual(tuple(choice >= 0 for choice in result.choices), expected)
                self.assertEqual(evaluate(scene, scoring, result.choices)[1], 2)

    def test_manual_unlock_changes_capacity_and_preserves_recognition(self):
        """手动解锁的未部署格计入容量，原状态可供下一次求解。

        < Last Update @ 2026-12-04 00:23:54 >

        CHANGELOG
            - 2026-12-04 校验剩余扩格预算、手动解锁坐标及原始状态。
        """
        states = ("available_empty", "unavailable", "unavailable")
        cells = [{"row": 1, "col": col, "state": state} for col, state in enumerate(states, 1)]
        recognition = {"schema_version": 1, "status": "ok", "verification": {"status": "pass"}, "image": "example",
                       "board": {"board": {"rows": 1, "cols": 3}, "cells": cells},
                       "inside": {"equipment": []}, "outside": {"equipment": []}}
        catalog = {"schema_version": 1, "equipment": []}
        result = optimize(recognition, catalog, "pack", "resonance", .2, 1,
                          unlocked_cells=[[1, 2]], expansion_budget=1)
        self.assertEqual(result["board"]["unlocked_cells"], [(1, 2)])
        self.assertEqual(result["board"]["original_available_cells"], 1)
        self.assertEqual(result["board"]["available_cells"], 2)
        self.assertEqual(result["after"]["grid"], [[".", ".", "#"]])
        self.assertEqual(result["after"]["expanded_cells"], [])
        self.assertEqual(tuple(cell["state"] for cell in cells), states)
        for invalid in ([[1, 1]], [[1, 4]], [[1, 2], [1, 2]], [[True, 2]], None):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "手动扩格"):
                load_scene(recognition, catalog, unlocked_cells=invalid)
        with self.assertRaisesRegex(ValueError, "允许扩展的格数应为 0～1"):
            load_scene(recognition, catalog, unlocked_cells=[[1, 2]], expansion_budget=2)

    def test_pack_opens_only_the_minimum_for_a_complete_layout(self):
        """有空位也可能受格形限制，完整摆放才会消耗扩格。"""
        domino = ((0, 0), (0, 1))
        single = ((0, 0),)
        for available, shapes, budget, status, expected in (
            (0b0011, (domino,), 2, "packing_complete", 0),
            (0b0101, (domino,), 2, "packing_complete", 1),
            (0b0001, (domino, single), 3, "packing_complete", 2),
            (0b0001, (domino, single, single), 2, "packing_infeasible", 0),
        ):
            with self.subTest(available=available, shapes=shapes, budget=budget):
                expandable = 0b1111 ^ available
                items = tuple(Item(str(i), i, str(i), "outside", "金", (), shape, 0, {}, 0,
                                   None, (), (), placements_for(shape, 1, 4, 0b1111), -1)
                              for i, shape in enumerate(shapes))
                scene = Scene(1, 4, available, items, {}, (), expandable, budget)
                result = pack(scene, 1, 1)
                self.assertEqual(result.status, status)
                expanded = sum((item.placements[choice].mask & expandable).bit_count()
                               for item, choice in zip(items, result.choices) if choice >= 0)
                self.assertEqual(expanded, expected)
                if status == "packing_complete":
                    self.assertTrue(all(choice >= 0 for choice in result.choices))
                else:
                    self.assertEqual(sum(choice >= 0 for choice in result.choices), 1)

    def test_pack_does_not_expand_when_zero_expansion_is_undecided(self):
        """零扩格搜索超时不能当作缺格证明。"""
        shape = ((0, 0), (0, 1))
        item = Item("O1", 1, "装备", "outside", "金", (), shape, 0, {}, 0, None, (), (),
                    placements_for(shape, 1, 4, 0b1111), -1)
        scene = Scene(1, 4, 0b0101, (item,), {}, (), 0b1010, 2)
        with patch("component.optimizer.search.deep", return_value=SearchResult((-1,), "time_limit")) as search:
            result = pack(scene, 1, 1)
        self.assertEqual(result.status, "packing_time_limit")
        self.assertEqual(result.choices, (-1,))
        search.assert_called_once()
        self.assertEqual(search.call_args.args[0].expansion_budget, 0)


if __name__ == "__main__":
    unittest.main()
