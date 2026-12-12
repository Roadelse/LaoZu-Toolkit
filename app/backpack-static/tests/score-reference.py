"""导出原生组件的计分基准，供浏览器 JavaScript 对照。"""

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

import cv2

from component.common.catalog import Catalog, DEFAULT_CATALOG
from component.common.io import read_image
from component.optimizer.scoring import OBJECTIVES, EquipmentAddition, board_cell_states, compile_scoring, load_scene
from component.optimizer.solver import layout_report
from component.workflow import recognize


def main():
    cv2.setNumThreads(1)
    catalog = Catalog(DEFAULT_CATALOG)
    document = json.loads(DEFAULT_CATALOG.read_bytes())
    encoder = lambda matrix: [[str(value) for value in row] for row in matrix]
    for filename in sys.argv[1:]:
        recognition = recognize(cv2.cvtColor(read_image(filename), cv2.COLOR_BGR2RGB), catalog)
        states = board_cell_states(recognition).values()
        locked = sum(state == "unavailable" for state in states)
        original = recognition["inside"]["equipment"]
        single = next((item for item in original if len(item["cells"]) == 1), None)
        variants = [({}, {})]
        if original:
            item = original[0]
            variants.append(({"hidden": [item["instance_id"]]}, {"hidden": [item["instance_id"]]}))
        if single:
            identifier, level = single["equipment_id"], single["awakening"]["level"]
            variants.append((
                {"additions": [{"id": "A1", "equipment_id": identifier, "source_id": single["instance_id"]}],
                 "expansionBudget": locked},
                {"additions": [EquipmentAddition("A1", identifier, level)], "expansion_budget": locked},
            ))
        cases = []
        for js, py in variants:
            scene = load_scene(recognition, document, **py)
            scoring = {objective: compile_scoring(scene, objective) for objective in OBJECTIVES}
            cases.append({"options": js,
                          "masks": [[[str(p.mask), str(p.neighbors), p.cells] for p in i.placements]
                                    for i in scene.items],
                          "scoring": {key: {"base": list(map(str, rules.base)), "adjacent": encoder(rules.adjacent),
                                            "bag": encoder(rules.bag)}
                                      for key, rules in scoring.items()},
                          "before": layout_report(scene, scoring, tuple(i.original for i in scene.items)),
                          "teacher_star_estimates": scene.teachers, "warnings": scene.warnings})
        print(json.dumps({"filename": filename, "recognition": recognition, "cases": cases}, ensure_ascii=False))


if __name__ == "__main__":
    main()
