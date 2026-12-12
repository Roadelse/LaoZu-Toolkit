"""校验 Web 求解入口如何根据原棋盘选择模式。

< Last Update @ 2026-12-11 22:39:12 >

CHANGELOG
    - 2026-12-11 回归整盘覆盖失败时的局部复核提示。
    - 2026-12-03 覆盖锁格、未部署格与扩格预算的组合。
"""

from types import SimpleNamespace
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import cv2

from app.backpack.server import ApiError, Workspace, recognition_summary
from component.common.catalog import Catalog
from component.common.io import read_image
from component.optimizer.scoring import read_json
from component.workflow import recognize


class BoardModesTest(unittest.TestCase):
    """用最小格状态样本检查传给求解器的模式和预算。

    < Last Update @ 2026-12-03 02:00:00 >

    CHANGELOG
        - 2026-12-03 锁格决定快速装入，未部署格只参与正常占格。
    """

    def test_failed_coverage_pinpoints_the_uncovered_cell(self):
        """两份角标被遮挡的截图都应指向同一格。

        < Last Update @ 2026-12-11 22:39:12 >

        CHANGELOG
            - 2026-12-11 核对原截图坐标及网页复核文案。
        """
        catalog = Catalog()
        directory = Path(__file__).resolve().parents[3] / "Screenshot" / "illegal"
        for prefix in ("c3191d0", "6654258"):
            with self.subTest(prefix=prefix):
                image = cv2.cvtColor(read_image(next(directory.glob(f"capture-{prefix}*.jpg"))), cv2.COLOR_BGR2RGB)
                result = recognize(image, catalog)
                summary = recognition_summary(result, read_json(catalog.path))
                self.assertFalse(summary["can_optimize"])
                self.assertEqual([location["label"] for location in summary["review_locations"]], ["第 1 行第 5 列"])
                self.assertIn("第 1 行第 5 列", summary["reason"])
                cell = next(c for c in summary["board"]["cells"] if (c["row"], c["col"]) == (1, 5))
                self.assertEqual(summary["review_locations"][0]["bounds"], cell["bounds"])

    def test_mode_selection(self):
        """未部署格不改变模式，有锁格时才能使用扩格预算。

        < Last Update @ 2026-12-03 02:00:00 >

        CHANGELOG
            - 2026-12-03 覆盖四种锁格与空格组合。
        """
        class SolverInvoked(Exception):
            pass

        workspace = Mock(catalog=None, catalog_document={}, edits=Mock(return_value=((), (), {})))
        for locked in (False, True):
            for empty in (False, True):
                with self.subTest(locked=locked, empty=empty):
                    states = ["occupied"]
                    if locked:
                        states.extend(["unavailable", "unavailable"])
                    if empty:
                        states.append("available_empty")
                    recognition = {"board": {"cells": [{"row": 1, "col": col, "state": state}
                                                       for col, state in enumerate(states, 1)]}}
                    scene = SimpleNamespace(content=b"", recognition=recognition)
                    options = {"mode": "quick" if locked else "deep",
                               "objective": "resonance" if locked else "attack", "seconds": 1}
                    with patch("app.backpack.server.optimize", side_effect=SolverInvoked) as solver:
                        for allow_expansion in (False, True):
                            options["allow_expansion"] = allow_expansion
                            solver.reset_mock()
                            if allow_expansion and not locked:
                                with self.assertRaises(ApiError) as context:
                                    Workspace.solve(workspace, "sample", scene, options)
                                self.assertEqual(context.exception.status, 422)
                                solver.assert_not_called()
                                continue
                            with self.assertRaises(SolverInvoked):
                                Workspace.solve(workspace, "sample", scene, options)
                            self.assertEqual(solver.call_args.args[2:4],
                                             ("pack", "resonance") if locked else ("deep", "attack"))
                            self.assertEqual(solver.call_args.kwargs["expansion_budget"], 2 if allow_expansion else 0)
