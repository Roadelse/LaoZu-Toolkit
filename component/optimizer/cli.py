"""从单张背包截图或识别 JSON 计算优化布局。

< Last Update @ 2026-11-30 16:34:55 >

CHANGELOG
    - 2026-11-29 复用独立优化入口。
    - 2026-11-29 提供快速和深度优化 CLI，输出前后布局、分数和证明状态。
"""

import argparse
import json
import math
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from .scoring import DEFAULT_CATALOG, OBJECTIVES, read_json
from .solver import optimize


def configure(parser):
    parser.add_argument("--input", type=Path, required=True, help="截图 PNG / JPEG 或 recognition.json")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--mode", choices=("quick", "deep"), default="quick")
    parser.add_argument("--objective", choices=OBJECTIVES, default="resonance")
    parser.add_argument("--time-limit", type=float, metavar="SECONDS", help="搜索预算，默认快速 0.4 秒，深度 5 秒")
    parser.add_argument("--seed", type=int, default=1, help="启发式构造随机种子")
    parser.add_argument("--output", type=Path, help="输出 JSON，省略则输出到标准输出")
    parser.add_argument("--image-output", type=Path, metavar="PATH.png", help="导出最终摆放 PNG")
    parser.add_argument("--source-image", type=Path, help="以 recognition.json 出图时指定对应的原截图")
    parser.set_defaults(run=run, parser=parser)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m component.optimizer", description=__doc__.splitlines()[0])
    configure(parser)
    args = parser.parse_args(argv)
    return args.run(args)


def run(args):
    """读取截图或识别 JSON，保存布局与可选的摆放 PNG。"""
    parser = args.parser
    from_json = args.input.suffix.lower() == ".json"
    if args.mode == "quick" and args.objective != "resonance":
        parser.error("快速模式仅支持 resonance，请使用 --mode deep 切换优化目标")
    output, image_output = (path.resolve() if path else None for path in (args.output, args.image_output))
    if {output, image_output} & {args.input.resolve(), args.catalog.resolve()}:
        parser.error("输出路径不能覆盖输入截图、识别 JSON 或 APK 清单")
    if image_output is not None:
        if image_output == output:
            parser.error("JSON 和 PNG 需要不同的输出路径")
        if image_output.suffix.lower() != ".png":
            parser.error("--image-output 的文件名需要以 .png 结尾")
    if args.source_image is not None and (not from_json or image_output is None):
        parser.error("--source-image 用于以 recognition.json 输入并导出 PNG 的情况")
    default = .4 if args.mode == "quick" else 5
    seconds = default if args.time_limit is None else args.time_limit
    if not math.isfinite(seconds) or not .01 <= seconds <= 3600:
        parser.error("搜索预算应为 0.01～3600 秒")
    try:
        catalog = read_json(args.catalog)
        if not from_json or image_output is not None:
            from ..common.catalog import Catalog

            templates = Catalog(args.catalog)
        if from_json:
            recognition = read_json(args.input)
        else:
            import cv2
            from ..board_recognition.awakening_notice import blocked_message
            from ..common.io import read_image
            from ..workflow import recognize
            from ..common.screenshot_archive import archive_screenshot

            cv2.setNumThreads(1)
            rgb = cv2.cvtColor(read_image(args.input), cv2.COLOR_BGR2RGB)
            recognition = recognize(rgb, templates)
            illegal = bool(blocked_message(recognition["board"].get("awakening_notice")))
            digest = archive_screenshot(args.input.read_bytes(), args.input, illegal=illegal)
            recognition["image"].update(path=str(args.input.resolve()), sha256=digest)
        if image_output is not None:
            from PIL import Image

            from .rendering import load_screenshot, write_layout_png

            if from_json:
                recorded = recognition["image"].get("path")
                source_path = args.source_image or (args.input.parent / recorded if recorded else None)
                if source_path is None:
                    raise ValueError("识别 JSON 未记录截图路径，请用 --source-image 指定原截图")
                if source_path.resolve() in (output, image_output):
                    parser.error("输出路径不能覆盖原截图")
                source_image = load_screenshot(source_path, recognition["image"])
            else:
                source_image = Image.fromarray(rgb)
        result = optimize(recognition, catalog, args.mode, args.objective, seconds, args.seed)
        if image_output is not None:
            empty_tile = Image.fromarray(templates.empty["available_empty"].round().astype("uint8"))
            write_layout_png(image_output, result, recognition, source_image, empty_tile=empty_tile)
        payload = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if output is None:
            sys.stdout.write(payload)
        else:
            output.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=output.parent, delete=False) as temporary:
                path = Path(temporary.name)
                try:
                    temporary.write(payload.encode())
                    temporary.close()
                    path.replace(output)
                finally:
                    path.unlink(missing_ok=True)
        return 0
    except (OSError, ValueError, KeyError, TypeError, ImportError) as error:
        print(f"优化失败：{error}", file=sys.stderr)
        return 1

