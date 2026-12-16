"""为 Windows x64 发布包构建 OpenCV 扩展，不安装或替换开发环境的 cv2。"""

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

import numpy as np


VERSION = "5.0.0.93"
ARCHIVE = f"opencv_python_headless-{VERSION}"
SHA256 = "b82f9831daab90b725c7c1ee1b36cb5732c367096ac76d119e64e14eb70d5f3c"
FUNCTIONS = set("""
    circle connectedComponentsWithStats cvtColor dilate imencode integral matchTemplate
    minMaxLoc morphologyEx putText rectangle resize setNumThreads split
    getBuildInformation getNumThreads
""".split())
DISABLED = """
    BUILD_SHARED_LIBS BUILD_TESTS BUILD_PERF_TESTS BUILD_EXAMPLES BUILD_opencv_apps
    BUILD_JAVA BUILD_DOCS BUILD_PACKAGE ENABLE_PRECOMPILED_HEADERS
    WITH_UNIFONT WITH_IPP WITH_ITT WITH_OPENCL WITH_LAPACK WITH_EIGEN WITH_FFMPEG
    WITH_GSTREAMER WITH_MSMF WITH_DSHOW WITH_QUIRC WITH_JPEG WITH_WEBP WITH_OPENJPEG
    WITH_TIFF WITH_OPENEXR WITH_ADE WITH_PROTOBUF WITH_AVIF WITH_JASPER WITH_SPNG
    WITH_DIRECTX WITH_WIN32UI WITH_IMGCODEC_PXM WITH_IMGCODEC_PFM WITH_IMGCODEC_HDR
    WITH_IMGCODEC_SUNRASTER WITH_IMGCODEC_GIF
""".split()


def restrict_bindings(header):
    """只修改临时生成的 Python 函数注册表，让链接器剔除没有入口的实现。"""
    lines = header.read_text(encoding="utf-8").splitlines(keepends=True)
    found = set()
    kept = []
    for line in lines:
        match = re.match(r'\s*\{"(\w+)", CV_PY_FN_', line)
        if match:
            name = match[1]
            if name not in FUNCTIONS:
                continue
            found.add(name)
        kept.append(line)
    if found != FUNCTIONS or len(kept) == len(lines):
        raise RuntimeError(f"OpenCV 注册表格式变化或缺少接口：{sorted(FUNCTIONS - found)}")
    header.write_text("".join(kept), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help=f"PyPI 的 {ARCHIVE}.tar.gz 源码包")
    parser.add_argument("output", type=Path, help="尚不存在的独立构建目录")
    parser.add_argument("-j", type=int, default=8, help="并行编译数")
    args = parser.parse_args()
    if sys.platform != "win32" or sys.version_info[:2] != (3, 13) or sys.maxsize < 2**32:
        parser.error("请使用 Windows x64 Python 3.13")
    if not all(shutil.which(tool) for tool in ("cmake", "cl", "ninja")):
        parser.error("请在配置了 CMake 和 Ninja 的 MSVC x64 开发者终端运行")
    work = args.output.resolve()
    with args.archive.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != SHA256:
            parser.error("源码包 SHA256 不匹配")
    work.mkdir(parents=True, exist_ok=False)
    with tarfile.open(args.archive) as tar:
        prefix = f"{ARCHIVE}/opencv/"
        tar.extractall(work, members=(m for m in tar if m.name.startswith(prefix)), filter="data")
    src = work / ARCHIVE / "opencv"
    build = work / "build"
    python = Path(sys.base_prefix)
    flags = "/O1 /Gy /Gw /DNDEBUG"
    options = {
        "CMAKE_BUILD_TYPE": "Release", "CMAKE_POLICY_VERSION_MINIMUM": "3.5",
        "CMAKE_INSTALL_PREFIX": (work / "out").as_posix(),
        "CMAKE_C_FLAGS_RELEASE": flags, "CMAKE_CXX_FLAGS_RELEASE": flags,
        "CMAKE_MODULE_LINKER_FLAGS_RELEASE": "/OPT:REF /OPT:ICF /INCREMENTAL:NO",
        "BUILD_LIST": "core,imgproc,imgcodecs,python3",
        "BUILD_WITH_STATIC_CRT": "ON", "ENABLE_LTO": "ON",
        "CPU_BASELINE": "SSE3", "CPU_DISPATCH": "",
        "WITH_PNG": "ON", "BUILD_PNG": "ON",
        "BUILD_opencv_python3": "ON", "OPENCV_SKIP_PYTHON_LOADER": "ON",
        "PYTHON3_EXECUTABLE": Path(sys.executable).as_posix(),
        "PYTHON_DEFAULT_EXECUTABLE": Path(sys.executable).as_posix(),
        "PYTHON3_LIBRARY": (python / "libs/python313.lib").as_posix(),
        "PYTHON3_INCLUDE_DIR": (python / "include").as_posix(),
        "PYTHON3_NUMPY_INCLUDE_DIRS": Path(np.get_include()).as_posix(),
        "PYTHON3_PACKAGES_PATH": (work / "pkg").as_posix(),
    }
    # 生成注册表后再编译，避免复用之前的 cv2.cpp.obj。
    env = dict(os.environ, VSLANG="1033")
    subprocess.run(["cmake", "-S", src, "-B", build, "-G", "Ninja",
                    *(f"-D{k}=OFF" for k in DISABLED),
                    *(f"-D{k}={v}" for k, v in options.items())], env=env, check=True)
    command = ["cmake", "--build", build, "--parallel", str(args.j), "--target"]
    subprocess.run([*command, "gen_opencv_python_source"], env=env, check=True)
    restrict_bindings(build / "modules/python_bindings_generator/pyopencv_generated_modules_content.h")
    subprocess.run([*command, "opencv_python3"], env=env, check=True)
    extension, = (build / "lib/python3").glob("cv2*.pyd")
    subprocess.run([sys.executable, "-I", "-c", """
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).parent))
import cv2, numpy as np
assert Path(cv2.__file__).samefile(sys.argv[1])
assert all(hasattr(cv2, name) for name in sys.argv[2:]) and not hasattr(cv2, "Canny")
assert cv2.imencode(".png", np.zeros((2, 2, 3), np.uint8))[0]
""", extension, *sorted(FUNCTIONS)], check=True)
    print(f"{extension}  {extension.stat().st_size / 2**20:.3f} MiB")


if __name__ == "__main__":
    main()
