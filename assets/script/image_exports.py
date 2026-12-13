"""导出透明精灵，按其原始画布与棋盘格位生成逐格图。
< Last Update @ 2026-11-26 15:27:57 >

CHANGELOG
    - 2026-11-26 实现资源复用、切片和原子写入。
"""

from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
import json

from PIL import Image

from component.common.asset_images import EXPORTED_IMAGE, image_paths, pack_images


DISPLAY_WEBP = {"main": (320, 86), "thumbnail": (96, 86)}


class Output:
    """按像素寻址，成功后一次性更新目录清单。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 相同像素的图像只写一次。
    """

    def __init__(self, root: Path):
        """初始化内容寻址目录。
        < Last Update @ 2026-11-26 15:27:57 >

        CHANGELOG
            - 2026-11-26 初始化内容寻址目录。
        """
        self.root = root
        (root / "images").mkdir(parents=True, exist_ok=True)
        self.written = 0

    def launcher_icon(self, apk_dir: Path) -> str | None:
        """原样保留 APK 中最高密度的启动图标。"""
        source = apk_dir / "res/drawable-xxxhdpi/u8_app_icon.png"
        if not source.is_file():
            return None
        content = source.read_bytes()
        relative = f"images/{sha256(content).hexdigest()}.png"
        target = self.root / relative
        if not target.exists():
            target.write_bytes(content)
            self.written += 1
        return relative

    def image(self, image: Image.Image, *, display_role=None) -> str:
        """展示图使用透明 WebP，识别素材使用原像素 PNG。"""
        encoding = "PNG"
        settings = {}
        identity = ""
        if display_role is not None:
            size, quality = DISPLAY_WEBP[display_role]
            image = image.copy()
            image.thumbnail((size, size), Image.Resampling.LANCZOS)
            encoding = "WEBP"
            settings = {"quality": quality, "alpha_quality": 100, "method": 4}
            identity = f"webp:{quality}:100:4:"
        if image.mode == "RGBA":
            clean = Image.new("RGBA", image.size)
            clean.alpha_composite(image)
            image = clean
        digest = sha256(f"{identity}{image.mode}:{image.width}x{image.height}:".encode() + image.tobytes()).hexdigest()
        relative = f"images/{digest}.{encoding.lower()}"
        target = self.root / relative
        if not target.is_file():
            with NamedTemporaryFile(dir=target.parent, delete=False) as file:
                temporary = Path(file.name)
                try:
                    image.save(file, format=encoding, **settings)
                    file.close()
                    temporary.replace(target)
                    self.written += 1
                finally:
                    temporary.unlink(missing_ok=True)
        return relative

    def catalog(self, contents: dict, *, prune: bool) -> None:
        """生成图片包并发布清单，完整导出后清理过期图像。"""
        referenced = set(image_paths(contents))
        pack_images(self.root, referenced)
        target = self.root / "catalog.json"
        payload = (json.dumps(contents, ensure_ascii=False, indent=2) + "\n").encode()
        if not target.is_file() or target.read_bytes() != payload:
            with NamedTemporaryFile(dir=target.parent, delete=False) as file:
                temporary = Path(file.name)
                try:
                    file.write(payload)
                    file.close()
                    temporary.replace(target)
                finally:
                    temporary.unlink(missing_ok=True)

        if prune:
            for path in (self.root / "images").iterdir():
                relative = path.relative_to(self.root).as_posix()
                if EXPORTED_IMAGE.fullmatch(relative) and relative not in referenced and path.is_file():
                    path.unlink()


def sprite_reader(env, name: str):
    """通过 Unity 容器别名找到 Sprite，保留资源的区分大小写名称。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 通过 Unity 容器别名找到 Sprite，保留资源的区分大小写名称。
    """
    container = env.container
    key = name.casefold()
    if key not in container or not (pointer := container[key]).m_PathID:
        return None
    reader = pointer.deref()
    return reader if reader.type.name == "Sprite" else None


def sprite_canvas(sprite) -> Image.Image:
    """还原被图集裁边的精灵画布。offset 以原始画布的左下为原点。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 使用原始画布与图集裁边坐标。
    """
    image = sprite.image.convert("RGBA")
    width, height = round(sprite.m_Rect.width), round(sprite.m_Rect.height)
    offset = sprite.m_RD.textureRectOffset
    left, bottom = round(offset.x), round(offset.y)
    if left < 0 or bottom < 0 or left + image.width > width + 1 or bottom + image.height > height + 1:
        raise ValueError(f"精灵裁边数据超出原始画布：{sprite.m_Name}")
    canvas = Image.new("RGBA", (width, height))
    canvas.alpha_composite(image, (left, height - bottom - image.height))
    return canvas


def slice_cells(image: Image.Image, occupied: tuple[tuple[int, int], ...], pixels: int, spacing: int) -> list[tuple]:
    """将精灵画布映射到占格包围盒，裁出每个占用格的主体图。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 按棋盘间距切出占用格。
    """
    rows = 1 + max(row for row, _ in occupied)
    cols = 1 + max(col for _, col in occupied)
    step = pixels + spacing
    extent = (cols * step - spacing, rows * step - spacing)
    canvas = image.resize(extent, Image.Resampling.LANCZOS)
    return [(row, col, canvas.crop((col * step, row * step, col * step + pixels, row * step + pixels)))
            for row, col in occupied]


def equipment_images(apk, output: Output, equipment: list[dict], art_ids: set[int], pixels: int, spacing: int) -> None:
    """按包导出图像，记录缺包或缺少精灵的条目。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 按包导出图像，记录缺包或缺少精灵的条目。
    """
    requests = defaultdict(list)
    for item in equipment:
        for grade in item["grades"]:
            grade["images"] = {}
            for role, name in grade["sprite_names"].items():
                ref = apk.reference(name) if name else None
                entry = {"sprite": name, "bundle": ref.bundle if ref else None}
                grade["images"][role] = entry
                if ref is None:
                    entry["status"] = "unindexed"
                elif not apk.path(ref.bundle):
                    entry["status"] = "missing_bundle"
                else:
                    cut = tuple(map(tuple, item["cells"])) if role == "main" and grade["id"] in art_ids else ()
                    requests[ref.bundle].append((ref.name, role, cut, entry))

    for bundle, items in sorted(requests.items()):
        env = apk.load({bundle} | apk.dependency_bundles([name for name, *_ in items]))
        exported = {}
        for name, role, cells, entry in items:
            key = (name, role, cells)
            if key not in exported:
                reader = sprite_reader(env, name)
                if reader is None:
                    exported[key] = {"status": "missing_sprite"}
                else:
                    art = sprite_canvas(reader.parse_as_object())
                    artifact = {"status": "ok", "path": output.image(art, display_role=role),
                                "source_size": list(art.size)}
                    if role == "main":
                        artifact["cells"] = [
                            {"row": y, "col": x, "path": output.image(image)}
                            for y, x, image in (slice_cells(art, cells, pixels, spacing) if cells else ())
                        ]
                    exported[key] = artifact
            entry.update(exported[key])

    for item in equipment:
        variants = {}
        for grade in item["grades"]:
            available = {role: entry["path"] for role, entry in grade["images"].items() if entry["status"] == "ok"}
            if available:
                key = tuple(sorted(available.items()))
                if key not in variants:
                    variants[key] = {"grade": grade["grade"], "grades": [], **available}
                variants[key]["grades"].append(grade["grade"])
        item["art_variants"] = list(variants.values())
        item["default_art_grade"] = item["art_variants"][0]["grade"] if item["art_variants"] else None
