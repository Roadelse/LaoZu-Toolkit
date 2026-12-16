"""构建浏览器本地识别、求解及素材包。

< Last Update @ 2026-12-12 12:00:12 >

CHANGELOG
    - 2026-12-12 输出独立的背包优化站点。
    - 2026-12-03 主图与缩略图的展示素材体积各缩减约八成。
    - 2026-12-03 只打包同字段红装的最佳判别格。
    - 2026-12-02 将展示图缩放后转为有透明通道的 WebP。
    - 2026-12-02 静态产物包含 JavaScript 识别与独立 WASM。
"""

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import subprocess
from tempfile import TemporaryDirectory
import zlib
from zipfile import ZIP_STORED, ZipFile

from build_kernels import build_kernels


APP = Path(__file__).resolve().parents[1]
ROOT = APP.parents[1]
DEFAULT_CATALOG = ROOT / "assets/catalog.json"
GRADES = ("green", "blue", "purple", "gold", "red", "rainbow")


def build_solver(target, compiler):
    """用独立适配器编译当前 C++ 位板源码。"""
    source = (ROOT / "component/optimizer/bitboard.cpp").read_text(encoding="utf-8").rstrip()
    if not source.endswith("}") or "int main()" not in source:
        raise ValueError("位板入口变更，需要更新浏览器适配器")
    with TemporaryDirectory(dir=target.parent) as folder:
        # 普通函数与 main 的返回规则不同，给改名后的入口补上显式返回。
        (Path(folder) / "bitboard_browser.inc").write_text(source[:-1] + "    return 0;\n}\n", encoding="utf-8")
        subprocess.run([compiler, "-std=c++20", "-O3", str(APP / "src/bitboard_wasm.cpp"),
                        "-I", folder, "-sMODULARIZE=1", "-sEXPORT_ES6=1",
                        "-sENVIRONMENT=worker", "-sALLOW_MEMORY_GROWTH=1", "-sFILESYSTEM=0", "-sSTACK_SIZE=1048576",
                        "-sEXPORTED_RUNTIME_METHODS=ccall,UTF8ToString", "--no-entry",
                        "-o", str(target / "bitboard.mjs")], check=True)


def recognition_cells(catalog_path):
    """按正式组件的单格区分算法为各同字段红装挑选裁片。

    < Last Update @ 2026-12-03 01:48:00 >

    CHANGELOG
        - 2026-12-03 构建时比较原画模板，浏览器直接使用选定的一格。
    """
    import numpy as np

    sys.path.insert(0, str(ROOT))
    from component.common.catalog import Catalog, similar_red_groups
    from component.common.evidence import art_weight

    catalog = Catalog(catalog_path)
    related = defaultdict(set)
    for members in similar_red_groups(catalog.entries):
        for identifier in members:
            related[identifier].update(members - {identifier})

    cells = {}
    remaining = set(related)
    while remaining:
        seed = min(remaining)
        component = {seed}
        visit = [seed]
        while visit:
            for other in related[visit.pop()] - component:
                visit.append(other)
                component.add(other)
        remaining -= component
        identifiers = sorted(component)
        family, _ = catalog.entries[seed]
        shape = tuple(sorted(map(tuple, family["cells"])))
        pairs = [(a, b) for a, b in combinations(identifiers, 2) if b in related[a]]
        art = {identifier: catalog._compose_art(catalog.entries[identifier][1]) for identifier in identifiers}
        distances = {}
        for key in shape:
            if any(key not in art[identifier] for identifier in identifiers):
                continue
            patches = {identifier: (rgb, art_weight(alpha, key, shape[0], shape[-1], .25))
                       for identifier in identifiers for rgb, alpha in (art[identifier][key],)}
            if not all(weight.sum() >= 6 for _, weight in patches.values()):
                continue
            distances[key] = min(float(np.sum(np.maximum(patches[a][1], patches[b][1])
                                 * np.mean((patches[a][0] - patches[b][0])**2, axis=2))) for a, b in pairs)
        if not distances:
            raise ValueError(f"同字段红装缺少共用判别格 {identifiers}")
        row, col = max(distances, key=distances.get)
        for identifier in identifiers:
            _, grade = catalog.entries[identifier]
            cells[identifier] = next(cell for cell in grade["images"]["main"]["cells"]
                                     if (cell["row"], cell["col"]) == (row, col))
    return cells


def build_catalog(target, catalog_path):
    """分别发布识别精灵、逐格模板及按需加载的展示图。

    < Last Update @ 2026-12-03 13:32:45 >

    CHANGELOG
        - 2026-12-03 将原生组件的可觉醒字形写入静态识别目录。
        - 2026-12-03 降低展示图的尺寸、色彩及透明度编码质量。
    """
    try:
        from PIL import Image, features
    except ImportError:
        raise SystemExit("构建展示图需要 Pillow，请安装 app/backpack-static/requirements-build.txt。") from None
    if not features.check("webp"):
        raise SystemExit("当前 Pillow 缺少 WebP 支持。")
    doc = json.loads(catalog_path.read_bytes())
    doc["recognition_cells"] = recognition_cells(catalog_path)
    doc["awakening_notice_glyphs"] = json.loads((ROOT / "component/board_recognition/awakening_notice_glyphs.json").read_bytes())
    catalog_content = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()
    board = doc["board"]

    def paths(data):
        if isinstance(data, dict):
            value = data.get("path")
            if isinstance(value, str):
                yield value
            for part in data.values():
                yield from paths(part)
        elif isinstance(data, list):
            for part in data:
                yield from paths(part)

    directory = target / "data"
    directory.mkdir()
    (directory / "catalog.bin").write_bytes(struct.pack("<I", len(catalog_content)) + zlib.compress(catalog_content, 9))
    board_images = set(paths(board))
    cells = {cell["path"] for cell in doc["recognition_cells"].values()}
    equipment = []
    display_images = {}
    for family in doc["equipment"]:
        for grade in family["grades"]:
            art, thumbnail = (grade["images"][key] for key in ("main", "thumbnail"))
            main = Path(art["path"]).with_suffix(".webp").as_posix()
            thumb = f"thumbs/{Path(thumbnail['path']).stem}.webp"
            display_images[main] = (art["path"], 164, 58, 70)
            display_images[thumb] = (thumbnail["path"], 40, 34, 35)
            equipment.append({
                "equipment_id": grade["id"], "family_id": family["id"], "name": family["name"],
                "grade": grade["grade"], "copy_limit": 2 if family["kind"] == "red" else None,
                "element": family["element"], "types": family["types"], "resonance": grade["resonance"],
                "stats": grade["stats"], "description": grade["description"], "cell_count": len(family["cells"]),
                "art": "data/" + thumb, "main": main,
            })
    icons = {kind: {name: "data/" + value["path"] for name, value in entries.items()}
             for kind, entries in ((key, board["markers"][key]) for key in ("element", "type"))}
    icons["grade"] = {str(i): "data/" + board["equipment_backgrounds"][grade]["path"]
                      for i, grade in enumerate(GRADES, 1)}
    for file, entries in (("equipment.json", equipment), ("icons.json", icons)):
        (directory / file).write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    for filename, images in (("board.zip", board_images), ("cells.zip", cells)):
        with ZipFile(directory / filename, "w", ZIP_STORED) as archive:
            for image in sorted(images):
                archive.write(catalog_path.parent / image, image)
    (directory / "images").mkdir()
    for image in sorted(board_images):
        shutil.copyfile(catalog_path.parent / image, directory / image)
    (directory / "thumbs").mkdir()

    def write_display(entry):
        """保留原图比例与透明通道，编码用于静态页面的 WebP。

        < Last Update @ 2026-12-03 02:12:37 >

        CHANGELOG
            - 2026-12-03 分开配置 RGB 和 Alpha 压缩质量。
        """
        destination, (source, max_size, quality, alpha_quality) = entry
        with Image.open(catalog_path.parent / source) as original:
            image = original.convert("RGBA")
            image.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
            image.save(directory / destination, "WEBP", quality=quality, method=4, alpha_quality=alpha_quality)

    with ThreadPoolExecutor(max_workers=6) as pool:
        for _ in pool.map(write_display, display_images.items()):
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--catalog", default=DEFAULT_CATALOG, type=Path)
    driver = "em++.bat" if os.name == "nt" else "em++"
    parser.add_argument("--emcc", default=os.environ.get("EMCC") or shutil.which(driver))
    args = parser.parse_args()
    if os.name == "nt":
        os.environ.setdefault("EMSDK_PYTHON", sys.executable)
        if not args.emcc or not shutil.which(args.emcc):
            parser.error("请加载 Windows emsdk_env.bat，或在本机 YAML 中设置 emcc 为 em++.bat 的路径。")
        for tool in ("cmake.exe", "ninja.exe"):
            if not shutil.which(tool):
                parser.error(f"找不到 {tool}，请将它所在的目录加入本机 YAML 的 tool_path。")
    if not args.emcc:
        parser.error("请激活 Emscripten SDK，或使用 --emcc 指定 em++ 路径")
    target = APP / "dist"
    with TemporaryDirectory(prefix=".local-build-", dir=APP) as folder:
        staging = Path(folder) / "site"
        staging.mkdir()
        for name in ("index.html", "app.css", "app.js", "engine.js", "worker.js"):
            shutil.copyfile(APP / "src" / name, staging / name)
        shutil.copyfile(APP.parent / "acoppo-static" / "tool-shell.css", staging / "tool-shell.css")
        shutil.copytree(APP / "src" / "optimizer", staging / "optimizer")
        shutil.copytree(APP / "src" / "recognition", staging / "recognition")
        (staging / "img").mkdir()
        shutil.copyfile(ROOT / "assets/icon-laozu-toolbox.png", staging / "img/icon-laozu-toolbox.png")
        build_catalog(staging, args.catalog.resolve())
        build_solver(staging, args.emcc)
        build_kernels(APP, staging, args.emcc)
        (staging / ".nojekyll").touch()
        if target.exists():
            # 将上一版保留到新产物完整通过构建后，再替换发布目录。
            target.rename(Path(folder) / "previous")
        staging.rename(target)
    size = sum(p.stat().st_size for p in target.rglob("*") if p.is_file()) / 2**20
    print(f"{target}  {size:.1f} MiB")


if __name__ == "__main__":
    main()
