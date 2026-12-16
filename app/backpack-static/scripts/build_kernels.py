"""将静态识别所用的 OpenCV 像素操作编译为独立 WASM。

< Last Update @ 2026-12-12 12:00:12 >

CHANGELOG
    - 2026-12-12 项目移动后重新生成带有绝对路径的 CMake 配置。
    - 2026-12-12 缓存缺少 CMake 配置时重新配置。
"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.request import urlopen


VERSION = "4.11.0"
SHA256 = "9a7c11f924eff5f8d8070e297b322ee68b9227e003fd600d4b8122198091665f"


def source_tree(cache):
    """按固定版本及校验和缓存上游源码。"""
    source = cache / f"opencv-{VERSION}"
    if (source / "CMakeLists.txt").is_file():
        return source
    url = f"https://codeload.github.com/opencv/opencv/tar.gz/refs/tags/{VERSION}"
    with NamedTemporaryFile(dir=cache) as archive, TemporaryDirectory(dir=cache) as directory:
        with urlopen(url, timeout=90) as response:
            shutil.copyfileobj(response, archive)
        archive.flush()
        archive.seek(0)
        if hashlib.file_digest(archive, "sha256").hexdigest() != SHA256:
            raise ValueError(f"OpenCV 源码校验失败 {VERSION}")
        archive.seek(0)
        with tarfile.open(fileobj=archive, mode="r:gz") as tar:
            tar.extractall(directory, filter="data")
        (Path(directory) / source.name).rename(source)
    return source


def run_logged(args, log_file):
    """保留编译诊断，失败时给出日志位置与尾部错误。"""
    with log_file.open("w") as log:
        process = subprocess.run(args, stdout=log, stderr=subprocess.STDOUT, check=False)
    if process.returncode:
        lines = log_file.read_text(errors="replace").splitlines()
        raise RuntimeError(f"WASM 像素库编译失败，见 {log_file}\n" + "\n".join(lines[-24:]))


def build_kernels(app, target, compiler):
    """仅引入 core 和 imgproc，再链接浏览器实际调用的操作。"""
    emcc = Path(shutil.which(compiler) or compiler).resolve()
    emcmake = emcc.with_name("emcmake.py" if os.name == "nt" else "emcmake")
    if not emcmake.is_file():
        raise ValueError(f"未找到 Emscripten 的 emcmake，请检查 em++ 路径 {emcc}")
    cache = app / ".local"
    cache.mkdir(exist_ok=True)
    source = source_tree(cache)
    build = cache / (f"opencv-{VERSION}-wasm-win32" if os.name == "nt" else f"opencv-{VERSION}-wasm")
    disabled = ("BUILD_SHARED_LIBS", "BUILD_TESTS", "BUILD_PERF_TESTS", "BUILD_EXAMPLES", "BUILD_opencv_apps",
                "BUILD_JAVA", "BUILD_opencv_python2", "BUILD_opencv_python3", "WITH_IPP", "WITH_ITT",
                "WITH_OPENCL", "WITH_PTHREADS_PF", "WITH_ZLIB", "WITH_QUIRC", "WITH_JPEG", "WITH_PNG",
                "WITH_WEBP", "WITH_OPENJPEG", "WITH_TIFF", "WITH_OPENEXR", "WITH_GSTREAMER", "WITH_FFMPEG",
                "WITH_ADE")
    configuration = [
        str(emcmake), "cmake", "-S", str(source), "-B", str(build), "-G", "Ninja",
        "-DBUILD_LIST=core,imgproc", "-DCMAKE_BUILD_TYPE=Release", "-DWITH_LAPACK=OFF",
        "-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY", "-DCMAKE_CXX_FLAGS=-msimd128",
        "-DCMAKE_C_FLAGS=-msimd128", "-DCPU_BASELINE=", "-DCPU_DISPATCH=",
        *(f"-D{name}=OFF" for name in disabled),
    ]
    stamp = build / "laozu-build.json"
    tool_version = subprocess.check_output([str(emcc), "--version"], text=True)
    signature = json.dumps([configuration, tool_version])
    configured = all((build / name).is_file() for name in ("build.ninja", "CMakeCache.txt"))
    # CMake may lowercase only the drive letter in CMAKE_CACHEFILE_DIR.
    cache_lines = set()
    if configured:
        lines = (build / "CMakeCache.txt").read_text(encoding="utf-8").splitlines()
        cache_lines = {os.path.normcase(line) for line in lines}
    relocated = configured and not all(
        os.path.normcase(f"{key}:INTERNAL={directory}") in cache_lines
        for key, directory in (("CMAKE_CACHEFILE_DIR", build), ("CMAKE_HOME_DIRECTORY", source))
    )
    if relocated:
        configuration.insert(2, "--fresh")
    if relocated or not configured or not stamp.is_file() or stamp.read_text() != signature:
        command = [sys.executable, *configuration] if os.name == "nt" else configuration
        run_logged(command, cache / "opencv-configure.log")
        stamp.write_text(signature, encoding="utf-8")
    run_logged(["cmake", "--build", str(build), "--target", "opencv_imgproc", "--parallel",
                str(min(os.cpu_count() or 2, 10))], cache / "opencv-compile.log")
    subprocess.run([str(emcc), "-std=c++17", "-O3", "-msimd128", str(app / "src/image_kernels.cpp"),
                    "-I", str(source / "modules/core/include"), "-I", str(source / "modules/imgproc/include"),
                    "-I", str(build), "-I", str(source / "3rdparty/zlib"), "-I", str(build / "3rdparty/zlib"),
                    str(build / "lib/libopencv_imgproc.a"), str(build / "lib/libopencv_core.a"),
                    str(build / "3rdparty/lib/libzlib.a"), "-sMODULARIZE=1", "-sEXPORT_ES6=1",
                    "-sENVIRONMENT=worker", "-sALLOW_MEMORY_GROWTH=1", "-sFILESYSTEM=0", "-sSTACK_SIZE=1048576",
                    "-sEXPORTED_FUNCTIONS=_malloc,_free", "-sEXPORTED_RUNTIME_METHODS=HEAPU8", "--no-entry", "-o", str(target / "image-kernels.mjs")],
                   check=True)
    shutil.copyfile(source / "LICENSE", target / "opencv-LICENSE.txt")
