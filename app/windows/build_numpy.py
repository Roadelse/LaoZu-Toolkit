"""生成 Windows x64 发布用的 NumPy wheel，不安装到当前环境。"""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile


SOURCE = "numpy-2.5.3"
SHA256 = "df2d5874ff183595a4ba404edd04f6bd9b5505c1d7708573f6a6c17489a67563"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("-j", type=int, default=8)
    args = parser.parse_args()
    if sys.platform != "win32" or sys.version_info[:2] != (3, 13) or sys.maxsize < 2**32 or not shutil.which("cl"):
        parser.error("请使用 MSVC x64 开发者终端和独立的 Python 3.13 x64 环境")
    with args.archive.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != SHA256:
            parser.error(f"请核对 {SOURCE}.tar.gz 的 SHA256")
    out = args.output.resolve()
    if out.exists():
        parser.error("请选择新的输出目录")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        with tarfile.open(args.archive) as archive:
            archive.extractall(work, filter="data")
        src = work / SOURCE
        # MSVC 14.51 的内建函数探测会通过，但生成的浮点分类结果不可靠。
        meson = src / "numpy/_core/meson.build"
        text = meson.read_text(encoding="utf-8")
        for name in ("isnan", "isinf", "isfinite"):
            line = f"  ['__builtin_{name}', '5.', [], []],\n"
            if text.count(line) != 1:
                raise ValueError(f"请核对 NumPy 的 {name} 探测")
            text = text.replace(line, "")
        meson.write_text(text, encoding="utf-8")
        env = dict(os.environ, PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
        options = ("blas=none", "lapack=none", "allow-noblas=true", "cpu-dispatch=none", "optimization=s")
        subprocess.run([sys.executable, "-I", "-X", "utf8", "-m", "build", "--no-isolation", "--wheel",
                        *(f"-Csetup-args=-D{s}" for s in options), f"-Ccompile-args=-j{args.j}"],
                       cwd=src, env=env, check=True)
        wheel, = (src / "dist").glob("*.whl")
        with ZipFile(wheel) as archive:
            archive.extractall(work / "check")
        subprocess.run([sys.executable, "-I", "-Werror", "-c", """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import numpy as np
assert Path(np.__file__).is_relative_to(sys.argv[1])
for dtype in (np.float16, np.float32, np.float64):
    values = np.array([0, 1, -1, np.inf, -np.inf, np.nan], dtype=dtype)
    assert np.isfinite(values).tolist() == [True, True, True, False, False, False]
    assert np.isinf(values).tolist() == [False, False, False, True, True, False]
    assert np.isnan(values).tolist() == [False] * 5 + [True]
assert np.allclose(np.linalg.lstsq([[1., 0], [1, 1], [1, 2]], [2., 5, 8], rcond=None)[0], [2, 3])
""", work / "check"], cwd=work, check=True)
        out.mkdir(parents=True)
        shutil.copyfile(wheel, out / wheel.name)
        print(out / wheel.name)


if __name__ == "__main__":
    main()
