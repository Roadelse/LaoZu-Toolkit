"""在一次求解内复用截图、装备图像和棋盘 PNG。"""

from io import BytesIO
from PIL import Image

from ..common.catalog import GRADES
from .rendering import render_board


class BoardPreview:
    """一次求解共用截图和已解码素材，布局不变时复用 PNG。"""

    def __init__(self, content, recognition, catalog, *, copies=None, manual=None):
        self.content = content
        self.recognition = recognition
        self.catalog = catalog
        self.copies = copies or {}
        self.manual = manual or {}
        self.assets = {}
        self.image = None
        self.empty_tile = None
        self.grid = None
        self.board = None

    def render(self, result):
        layout = result["after"]
        if self.board is not None and layout["grid"] == self.grid:
            return self.board
        if self.image is None:
            with Image.open(BytesIO(self.content)) as original:
                self.image = original.convert("RGB")
            self.empty_tile = Image.fromarray(self.catalog.empty["available_empty"].round().astype("uint8"))
        for placement in layout["placements"]:
            instance = placement["instance_id"]
            if instance not in self.manual or instance in self.assets:
                continue
            _, grade = self.catalog.entries[self.manual[instance]]
            path = self.catalog.path.parent / grade["images"]["main"]["path"]
            with Image.open(path) as sprite:
                color = tuple(map(int, self.catalog.backgrounds[GRADES[grade["grade"] - 1]][32, 32]))
                self.assets[instance] = (sprite.convert("RGBA"), color)
        buffer = BytesIO()
        render_board(layout, self.recognition, self.image, copies=self.copies, added_art=self.assets,
                     empty_tile=self.empty_tile).save(buffer, "PNG")
        self.grid = layout["grid"]
        self.board = buffer.getvalue()
        return self.board
