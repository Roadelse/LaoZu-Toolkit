"""读取 APK 清单并预处理识别所需的像素与目录索引。

< Last Update @ 2026-12-05 02:26:22 >

CHANGELOG
    - 2026-11-28 使用底板精灵提取的色值合成官方模板。
    - 2026-11-27 接入空格、底色、角标、字体及逐格装备主图。
"""
from collections import defaultdict
from functools import cache
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from threading import Lock

import cv2
import numpy as np
from PIL import Image

from . import USER_DATA
from .asset_images import read_asset_catalog
from .equipment_groups import similar_red_groups

DEFAULT_CATALOG = Path(__file__).resolve().parents[2] / "assets/catalog.json"
GRADES = ("green", "blue", "purple", "gold", "red", "rainbow")
TILE = 64
ART_CACHE_VERSION = 2
ART_PIXEL_PATH = re.compile(r"images/[0-9a-f]{64}\.png")
ART_CELL_DTYPE = np.dtype([("rgb", np.float32, (TILE, TILE, 3)), ("alpha", np.float32, (TILE, TILE))])


def rgba_resize(pixels, size):
    """重采样预乘透明度，避免透明区的 RGB 污染边缘。

    < Last Update @ 2026-11-27 19:44:32 >

    CHANGELOG
        - 2026-11-27 保持透明边缘在缩放后的混合比例。
    """
    pixels = pixels.astype(np.float32)
    alpha = pixels[:, :, 3:] / 255
    return cv2.resize(pixels[:, :, :3] * alpha, size, interpolation=cv2.INTER_AREA), cv2.resize(
        alpha[:, :, 0], size, interpolation=cv2.INTER_AREA
    )[:, :, None]


def composite(layer, size, background):
    """合成底图与半透明资源。

    < Last Update @ 2026-11-27 19:44:32 >

    CHANGELOG
        - 2026-11-27 提供与游戏 UI 一致的图层混合。
    """
    rgb, alpha = rgba_resize(layer, size)
    return rgb + (1 - alpha) * background


def tight_mask(mask):
    """去掉字形外侧空白，保留内部留白及原比例。

    < Last Update @ 2026-11-27 19:44:32 >

    CHANGELOG
        - 2026-11-27 统一导出字形与截图字形的裁切方式。
    """
    rows, cols = np.nonzero(mask)
    return mask[rows.min():rows.max()+1, cols.min():cols.max()+1] if len(rows) else None


class Catalog:
    """共享 APK 资源，索引同形状的全部阶级记录。

    < Last Update @ 2026-11-30 16:03:26 >

    CHANGELOG
        - 2026-11-27 缺失主图的装备仍可通过配置检索。
    """

    def __init__(self, path=DEFAULT_CATALOG):
        """加载清单，建立形状、ID、空格和固定角标索引。

        < Last Update @ 2026-11-30 16:03:26 >

        CHANGELOG
            - 2026-11-30 记录可安全复用的内容寻址品阶底板。
            - 2026-11-30 兼容空格与锁格精灵映射互换的旧版 APK 清单。
            - 2026-11-28 从清单读取官方底板色。
            - 2026-11-27 保留清单哈希及原始词条供下游核对。
        """
        self.path = Path(path).resolve()
        content = read_asset_catalog(self.path)
        self.sha256 = hashlib.sha256(content).hexdigest()
        document = json.loads(content)
        if document.get("schema_version") != 1:
            raise ValueError("APK 清单版本不受支持")
        self.terms = document["terms"]
        self.entries = {}
        self.shapes = defaultdict(list)
        for family in document["equipment"]:
            shape = tuple(sorted(map(tuple, family["cells"])))
            for grade in family["grades"]:
                identifier = grade["id"]
                if identifier in self.entries:
                    raise ValueError(f"APK 清单中装备 ID 重复 {identifier}")
                self.entries[identifier] = (family, grade)
                self.shapes[shape].append(identifier)
        board = document["board"]
        self.layout = board["layout"]
        if "background" not in board:
            raise ValueError("APK 清单缺少官方棋盘底板色，请重新提取")
        self.board_rgb = tuple(board["background"]["rgb"])
        background = np.array(self.board_rgb, dtype=np.float32)
        empty_cells = dict(board["empty_cells"])
        available, locked = empty_cells["available_empty"], empty_cells["unavailable"]
        # 旧导出的清单把预制体背景当成了可用格，用 APK 精灵名校正这两项。
        if available.get("sprite") == "ui_ylgz_null" and locked.get("sprite") == "ui_ylgz_hui":
            empty_cells.update(available_empty=locked, unavailable=available)
        self.empty = {key: composite(self.read(value["path"]), (TILE, TILE), background)
                      for key, value in empty_cells.items()}
        self.backgrounds = {key: composite(self.read(value["path"]), (TILE, TILE), background)
                            for key, value in board["equipment_backgrounds"].items()}
        self._recognition_art_ids = set().union(*similar_red_groups(self.entries))
        self._art_templates = None
        self._art_lock = Lock()
        self._content_addressed_backgrounds = all(
            ART_PIXEL_PATH.fullmatch(value["path"]) for value in board["equipment_backgrounds"].values()
        )
        self.markers = {key: {label: self.read(value["path"]) for label, value in board["markers"][key].items()}
                        for key in ("element", "type")}
        resonance = board["markers"]["resonance"]
        self.badges = [self.read(resonance["background"]["path"])]
        self.awakening = {key: self.read(value["path"]) for key, value in board["markers"]["awakening"]["flames"].items()}
        self.values = {name: {str(grade["resonance"]) for _, grade in self.entries.values()}
                       if name == "resonance" else set("12345") for name in ("resonance", "awakening")}
        self.digits = {}
        for name, values in self.values.items():
            font = board["markers"][name]["digits"]
            glyphs = {key: tight_mask(self.read(value["path"], "L") >= 123) for key, value in font.items()}
            self.digits[name] = {}
            for value in sorted(values):
                parts = [glyphs[digit] for digit in value]
                height = max(part.shape[0] for part in parts)
                spacing = 2
                width = sum(part.shape[1] for part in parts) + spacing * (len(parts) - 1)
                mask = np.zeros((height, width), dtype=np.float32)
                left = 0
                for part in parts:
                    mask[-part.shape[0]:, left:left+part.shape[1]] = part
                    left += part.shape[1] + spacing
                self.digits[name][value] = mask

    @cache
    def read(self, path, mode="RGBA"):
        """按相对路径读取像素，避免重复解码同一资源。

        < Last Update @ 2026-11-27 19:44:32 >

        CHANGELOG
            - 2026-11-27 读取按像素散列去重的导出资源。
        """
        with Image.open(self.path.parent / path) as image:
            return np.asarray(image.convert(mode))

    @cache
    def art(self, identifier):
        """按真实占格预合成该阶级的 APK 主图。

        < Last Update @ 2026-12-05 02:26:22 >

        CHANGELOG
            - 2026-12-05 识别缓存仅预合成同字段红装。独立素材调用按 ID 加载。
            - 2026-11-30 在进程之间复用已合成的装备模板。
            - 2026-11-27 以透明度记录参与验证的主体像素。
        """
        if identifier not in self._recognition_art_ids:
            return self._compose_art(self.entries[identifier][1])
        if self._art_templates is None:
            with self._art_lock:
                if self._art_templates is None:
                    self._art_templates = self._load_art_templates()
        if self._art_templates:
            return self._art_templates[identifier]
        return self._compose_art(self.entries[identifier][1])

    def _load_art_templates(self):
        """共享以清单哈希寻址的逐格 RGB 和透明度缓存。

        < Last Update @ 2026-12-05 02:26:22 >

        CHANGELOG
            - 2026-12-05 缓存只包含需要原画裁决的红装配置。
            - 2026-11-30 按清单哈希原子创建 NumPy 模板，重启时直接映射。
        """
        if not self._content_addressed_backgrounds:
            return {}
        offsets = {}
        count = 0
        for identifier in sorted(self._recognition_art_ids):
            _, grade = self.entries[identifier]
            main = grade["images"]["main"]
            cells = {}
            if main["status"] == "ok":
                for cell in main["cells"]:
                    if not ART_PIXEL_PATH.fullmatch(cell["path"]):
                        return {}
                    cells[cell["row"], cell["col"]] = count
                    count += 1
            offsets[identifier] = cells
        if not count:
            return {}

        # APK 导出文件名包含像素哈希。更换素材会同时改变清单和缓存路径。
        cache_dir = USER_DATA / "cache" if USER_DATA else self.path.parent / ".local"
        target = cache_dir / f"art-v{ART_CACHE_VERSION}-t{TILE}-cv{cv2.__version__}-{self.sha256}.npy"
        try:
            # Windows 上长期持有文件映射会阻止其他实例替换损坏的缓存。
            if os.name == "nt":
                with target.open("rb") as file:
                    packed = np.lib.format.read_array(file, allow_pickle=False)
            else:
                packed = np.lib.format.open_memmap(target, mode="r")
            if packed.shape != (count,) or packed.dtype != ART_CELL_DTYPE:
                packed = None
        except (OSError, ValueError, EOFError):
            packed = None

        if packed is None:
            try:
                cache_dir.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(dir=cache_dir, delete=False) as file:
                    temporary = Path(file.name)
                    try:
                        packed = np.zeros(count, dtype=ART_CELL_DTYPE)
                        for identifier, cells in offsets.items():
                            _, grade = self.entries[identifier]
                            for key, (rgb, alpha) in self._compose_art(grade).items():
                                packed[cells[key]] = rgb, alpha
                        np.save(file, packed, allow_pickle=False)
                        file.close()
                        temporary.replace(target)
                    finally:
                        temporary.unlink(missing_ok=True)
            except OSError:
                # 缓存目录不可写或未用到的素材缺失时，仍可按需读取所请求的装备。
                return {}
        rgb, alpha = packed["rgb"], packed["alpha"]
        return {identifier: {key: (rgb[index], alpha[index]) for key, index in cells.items()}
                for identifier, cells in offsets.items()}

    def _compose_art(self, grade):
        """将一个品阶的 APK 裁片缩放并合成底板。

        < Last Update @ 2026-11-30 16:03:26 >

        CHANGELOG
            - 2026-11-30 由逐格 PNG 生成与磁盘缓存格式一致的 RGB 和透明度。
        """
        artwork = grade["images"]["main"]
        if artwork["status"] != "ok":
            return {}
        background = self.backgrounds[GRADES[grade["grade"] - 1]]
        result = {}
        for cell in artwork["cells"]:
            with Image.open(self.path.parent / cell["path"]) as image:
                sprite, alpha = rgba_resize(np.asarray(image.convert("RGBA")), (TILE, TILE))
            result[(cell["row"], cell["col"])] = (sprite + (1-alpha)*background, alpha[:, :, 0])
        return result

    def metadata(self, identifier):
        """返回装备阶级属性、技能及可关联的觉醒和术语记录。

        < Last Update @ 2026-11-27 19:44:32 >

        CHANGELOG
            - 2026-11-27 用配置主键返回攻击、防御和生命等原始数据。
        """
        family, grade = self.entries[identifier]
        return {**{key: value for key, value in family.items() if key not in ("grades", "id")},
                **grade, "family_id": family["id"],
                "term_details": {str(term["id"]): self.terms[str(term["id"])] for term in grade["terms"]}}
