"""QQ 图片任务的识别和优化。"""

from component.optimizer.scoring import board_cell_states
from component.optimizer.solver import optimize
from component.workflow.diagnostics import recognition_issue
from component.optimizer.preview import BoardPreview
from component.workflow.screenshot import analyze_screenshot


QUICK_SECONDS = 10
DEEP_SECONDS = 60


class Processor:
    def __init__(self, catalog, catalog_document, archive):
        self.catalog = catalog
        self.catalog_document = catalog_document
        self.archive = archive

    def analyze(self, content):
        analysis = analyze_screenshot(content, self.catalog, self.archive)
        return analysis, recognition_issue(analysis.document, self.catalog_document)

    def solve(self, content, analysis, *, allow_expansion=False, best_resonance=False, on_progress=None):
        document = analysis.document
        states = board_cell_states(document)
        locked = sum(state == "unavailable" for state in states.values())
        mode = "deep" if best_resonance else "quick"
        if locked:
            mode = "pack"
        seconds = DEEP_SECONDS if mode == "deep" else QUICK_SECONDS
        preview = BoardPreview(content, document, self.catalog)

        def publish(result):
            on_progress(result, preview.render(result))

        result = optimize(document, self.catalog_document, mode, "resonance", seconds, 1,
                          expansion_budget=locked if allow_expansion else 0, fill_first=mode == "deep",
                          on_progress=publish if on_progress is not None else None)
        return result, preview.render(result)
