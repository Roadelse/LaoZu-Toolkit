"""单阶段调试入口共用的截图读取与 JSON 输出。"""

from argparse import ArgumentParser
import json
from pathlib import Path
import sys

import cv2

from .catalog import Catalog, DEFAULT_CATALOG
from .io import read_image, write_json


def configure_stage(parser):
    parser.add_argument("--input", required=True, type=Path, help="原始背包截图")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG, help="APK 素材清单")
    parser.add_argument("--output", type=Path, help="阶段 JSON，省略则输出到标准输出")


def load_stage(path, stage):
    """读取单阶段 JSON 或完整识别 JSON 中的相应阶段。"""
    document = json.loads(path.read_bytes())
    if not isinstance(document, dict):
        raise ValueError(f"阶段 JSON 必须是对象：{path}")
    if document.get("schema_version") == 1 and "verification" in document:
        document = document.get(stage)
    required = ("board", "cells") if stage == "board" else ("equipment",)
    if not isinstance(document, dict) or not all(key in document for key in (*required, "status")):
        raise ValueError(f"缺少 {stage} 阶段结果：{path}")
    return document


def run_stage(args, recognize):
    try:
        if args.output is not None:
            inputs = (args.input, args.catalog, getattr(args, "board", None), getattr(args, "inside", None))
            if any(path is not None and path.resolve() == args.output.resolve() for path in inputs):
                raise ValueError("输出路径不能覆盖截图、素材清单或阶段输入")
        cv2.setNumThreads(1)
        image = cv2.cvtColor(read_image(args.input), cv2.COLOR_BGR2RGB)
        result = recognize(args, image, Catalog(args.catalog))
        if args.output is None:
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            write_json(args.output, result)
        return 0 if result["status"] == "ok" else 2
    except (OSError, ValueError, KeyError, TypeError, cv2.error) as error:
        print(str(error), file=sys.stderr)
        return 1


def standalone(configure, description, argv, *, prog):
    parser = ArgumentParser(prog=prog, description=description)
    configure(parser)
    args = parser.parse_args(argv)
    return args.run(args)
