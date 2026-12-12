"""QQ 图片任务的识别和快速优化。"""

from component.optimizer.scoring import board_cell_states
from component.optimizer.solver import optimize
from component.workflow.diagnostics import recognition_issue
from component.optimizer.preview import BoardPreview
from component.workflow.screenshot import analyze_screenshot


QUICK_SECONDS = 10


class Processor:
    def __init__(self, catalog, catalog_document, archive):
        self.catalog = catalog
        self.catalog_document = catalog_document
        self.archive = archive

    def analyze(self, content):
        analysis = analyze_screenshot(content, self.catalog, self.archive)
        return analysis, recognition_issue(analysis.document, self.catalog_document)

    def solve(self, content, analysis, *, on_progress=None):
        document = analysis.document
        states = board_cell_states(document)
        mode = "pack" if "unavailable" in states.values() else "quick"
        preview = BoardPreview(content, document, self.catalog)

        def publish(result):
            on_progress(result, preview.render(result))

        result = optimize(document, self.catalog_document, mode, "resonance", QUICK_SECONDS, 1,
                          on_progress=publish if on_progress is not None else None)
        return result, preview.render(result)
