"""从独立的 Windows 打包环境构建控制台目录版和 7z。"""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
NAME = "LaoZu-Toolkit"
OCR = Path("app/acoppo-static/vendor/nickname-ocr")


def copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def assets(work, target, single):
    # 复用静态版的 WebP 参数及判别格选择，不运行 Emscripten，不改正式素材缓存。
    sys.path.insert(0, str(ROOT / "app/backpack-static/scripts"))
    script = runpy.run_path(str(ROOT / "app/backpack-static/scripts/build.py"))
    for name in ("catalog.json", "images.zip"):
        copy(ROOT / "assets" / name, work / name)
    script["build_catalog"](work, work / "catalog.json")
    from component.common.asset_images import image_paths
    from component.common.equipment_groups import similar_red_groups

    data = work / "data"
    doc = json.loads((work / "catalog.json").read_bytes())
    with ZipFile(data / "cells.zip") as archive:
        keep = set(archive.namelist())
    entries = {g["id"]: (f, g) for f in doc["equipment"] for g in f["grades"]}
    groups = similar_red_groups(entries)
    mapping = {}
    (target / "images").mkdir(parents=True)
    for family in doc["equipment"]:
        for grade in family["grades"]:
            images = grade["images"]
            if single:
                main = images["main"]
                main["cells"] = [c for c in main["cells"] if c["path"] in keep]
            for key, folder in (("main", "images"), ("thumbnail", "thumbs")):
                old = images[key]["path"]
                content = (data / folder / Path(old).with_suffix(".webp").name).read_bytes()
                new = f"images/{hashlib.sha256(content).hexdigest()}.webp"
                mapping[key, old] = images[key]["path"] = new
                (target / new).write_bytes(content)
        for variant in family["art_variants"]:
            for key in ("main", "thumbnail"):
                variant[key] = mapping[key, variant[key]]
    if single:
        for group in groups:
            cells = [entries[i][1]["images"]["main"]["cells"] for i in group]
            if (len(group) != 2 or any(len(c) != 1 for c in cells)
                    or len({(c[0]["row"], c[0]["col"]) for c in cells}) != 1):
                raise ValueError("红装判别组发生变化，请复核或使用 --all-cells")
    for path in set(image_paths(doc)) - set(mapping.values()):
        copy(work / path, target / path)
    (target / "catalog.json").write_text(
        json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def resources(work, dest, args):
    assets(work, dest / "assets", not args.all_cells)
    for pattern in (
        "assets/icon-laozu-toolbox.png", "Screenshot/example/20260917a.jpg",
        "component/board_recognition/awakening_notice_glyphs.json", "app/tool-nav.css",
        "app/backpack/static/index.html", "app/backpack/static/app.js", "app/backpack/static/app.css",
        "app/acoppo-static/index.html", "app/acoppo-static/*.js", "app/acoppo-static/*.css",
        "app/acoppo-static/img/*.woff2",
    ):
        paths = [p for p in ROOT.glob(pattern) if p.is_file() and not p.name.startswith(".")]
        if not paths:
            raise FileNotFoundError(pattern)
        for source in paths:
            copy(source, dest / source.relative_to(ROOT))
    vendor = OCR.parent
    manifest = json.loads((ROOT / vendor / ".prepared.json").read_bytes())["files"]
    for name, size in manifest.items():
        path = Path(name)
        if (path.parent not in (Path("video"), Path("nickname-ocr"))
                or (ROOT / vendor / path).stat().st_size != size):
            raise ValueError(f"请重新准备机缘资源 {name}")
        copy(ROOT / vendor / path, dest / vendor / path)
    for name in ("ort-wasm-simd-threaded.wasm.gz", "pp-ocrv6-tiny-rec.onnx.gz"):
        path = dest / OCR / name
        raw = gzip.decompress(path.read_bytes())
        path.write_bytes(gzip.compress(raw, compresslevel=0, mtime=0))
    from component.optimizer.search import native_binary
    copy(native_binary(), dest / "bitboard.exe")
    licenses = dest / "licenses"
    site = Path(sys.prefix) / "Lib/site-packages"
    for pattern in ("*.dist-info/licenses/**/*", "*.dist-info/LICENSE*"):
        for path in site.glob(pattern):
            if path.is_file():
                copy(path, licenses / path.relative_to(site))
    copy(Path(sys.base_prefix) / "LICENSE.txt", licenses / "Python.txt")
    for path in ("LICENSE", "3rdparty/libpng/LICENSE", "3rdparty/zlib/LICENSE", "3rdparty/zlib-ng/LICENSE.md"):
        copy(args.opencv_src / path, licenses / "opencv" / path)


def stage_sources(src, single):
    # 只适配临时构建副本。上游入口变化时中止，避免误打包开发期构建逻辑。
    for folder in ("component", "app/web", "app/backpack", "app/qqbot"):
        for base, dirs, files in os.walk(ROOT / folder):
            dirs[:] = [d for d in dirs if d not in {"tests", ".local", "node_modules", "__pycache__"}]
            for path in (Path(base) / name for name in files if name.endswith(".py")):
                copy(path, src / path.relative_to(ROOT))
    for path in (ROOT / "app").glob("*.py"):
        copy(path, src / "app" / path.name)

    def adapt(name, old, new):
        path = src / name
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise ValueError(f"请复核 Windows 发布适配入口 {name}")
        path.write_text(text.replace(old, new), encoding="utf-8")

    copy(ROOT / "app/windows/listener.py", src / "app/backpack/windows_listener.py")
    adapt("app/web/__main__.py", "server_arguments(parser, 8780)", "server_arguments(parser, None)")
    adapt("app/backpack/__main__.py", "server = ThreadingHTTPServer((args.host, args.port), handler)",
          "from .windows_listener import listen\n    server = listen(args.host, args.port, handler)")
    adapt("app/web/__main__.py",
          'if subprocess.run(["node", ACOPPO / "vendor-build/prepare.mjs"]).returncode:\n            return 1',
          'if not (ACOPPO / "vendor/video/decoder.mjs").is_file():\n'
          '            raise FileNotFoundError("缺少 decoder.mjs，请重新解压完整发布包")')
    adapt("component/optimizer/search.py", 'source = Path(__file__).with_name("bitboard.cpp")',
          'return Path(sys._MEIPASS) / "bitboard.exe"')
    if single:
        adapt("component/equipment_identify/field_grouping.py",
              "for key in tiles:\n        patches =",
              "for key in tiles:\n        if any(key not in art for art in templates.values()):\n"
              "            continue\n        patches =")
    copy(ROOT / "app/windows/launcher.py", src / "launcher.py")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="新的输出目录")
    parser.add_argument("--opencv-src", type=Path, default=os.environ.get("LAOZU_OPENCV_SRC"), help="裁剪 OpenCV 源码根目录，用于收集许可")
    parser.add_argument("--all-cells", action="store_true", help="保留全部红装裁片和原始回退逻辑")
    parser.add_argument("--bundle-ucrt", action="store_true", help="保留 PyInstaller 收集的系统运行库")
    parser.add_argument("--sevenzip", default=os.environ.get("LAOZU_SEVENZIP") or shutil.which("7z") or
                        str(Path(os.environ.get("ProgramFiles", "")) / "7-Zip/7z.exe"))
    args = parser.parse_args()
    if not args.opencv_src:
        parser.error("请配置 opencv_src 或传入 --opencv-src")
    out = args.output.resolve()
    sys.path.insert(0, str(ROOT))
    import cv2
    if sys.platform != "win32" or Path(cv2.__file__).suffix != ".pyd" or hasattr(cv2, "Canny"):
        parser.error("请使用带裁剪版 OpenCV 的 Windows 打包环境")
    if out.exists():
        parser.error(f"输出目录已存在，请指定新目录 {out}")
    if not shutil.which(args.sevenzip):
        parser.error("找不到 7-Zip，请设置 PATH 或传入 --sevenzip")
    out.mkdir(parents=True)
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        src = work / "src"
        stage_sources(src, not args.all_cells)
        env = dict(os.environ, PYINSTALLER_ZLIB_COMPRESSION_LEVEL="0")
        excludes = ("numpy.fft", "numpy.random", "PIL.AvifImagePlugin", "PIL._avif",
                    "tkinter", "unittest", "pydoc", "doctest")
        subprocess.run([sys.executable, "-I", "-m", "PyInstaller", "--onedir", "--noupx",
                        "--optimize", "2", "--name", NAME, "--distpath", out, "--paths", src,
                        "--icon", ROOT / "assets/icon-laozu-toolbox.png",
                        "--hidden-import", "pystray", "--hidden-import", "websockets.asyncio.client",
                        *(f"--exclude-module={m}" for m in excludes), src / "launcher.py"],
                       cwd=work, env=env, check=True)
        dest = out / NAME / "_internal"
        if any(dest.rglob("*openblas*.dll")):
            raise ValueError("请使用无 OpenBLAS 的 NumPy wheel")
        if not args.bundle_ucrt:
            for pattern in ("ucrtbase.dll", "api-ms-win-crt-*.dll", "api-ms-win-core-*.dll"):
                for dll in dest.glob(pattern):
                    dll.unlink()
        resources(work, dest, args)
    archive = out / f"{NAME}-windows-x64.7z"
    subprocess.run([args.sevenzip, "a", "-t7z", "-mx=9", "-m0=lzma2:fb=273:mc=10000:d=128m",
                    "-mqs=on", "-mmt=1", archive, NAME], cwd=out, check=True)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".7z.sha256").write_text(f"{digest}  {archive.name}\n", encoding="ascii")
    print(f"{archive}  {archive.stat().st_size / 2**20:.2f} MiB")


if __name__ == "__main__":
    main()
