"""从统一素材清单读取和复制前辈机缘页面的图片。"""

import argparse
from functools import cache
import json
from pathlib import Path
import re
from shutil import copyfile

from component.common.asset_images import EXPORTED_IMAGE, read_asset_catalog


CATALOG = Path(__file__).resolve().parents[1] / "assets" / "catalog.json"
ACOPPO_IMAGE = re.compile(r"img/(?:citiaodi_(?:lan|zi|cheng|none)|badges/[^./\\]+)\.png")


@cache
def acoppo_images():
    document = json.loads(read_asset_catalog(CATALOG))
    entries = document.get("acoppo", {}).get("images", {})
    if not entries:
        raise ValueError("素材清单缺少前辈机缘的底图和角标。")
    images = {}
    for destination, source in entries.items():
        if not ACOPPO_IMAGE.fullmatch(destination) or not EXPORTED_IMAGE.fullmatch(source):
            raise ValueError(f"无效的前辈机缘图片引用：{destination}")
        images[destination] = CATALOG.parent / source
    images["img/icon-laozu-toolbox.png"] = CATALOG.parent / "icon-laozu-toolbox.png"
    return images


def copy_acoppo_images(output):
    for relative, source in acoppo_images().items():
        destination = output / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        copyfile(source, destination)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="前辈机缘页面的根目录")
    args = parser.parse_args(argv)
    copy_acoppo_images(args.output)


if __name__ == "__main__":
    main()
