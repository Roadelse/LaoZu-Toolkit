"""独立识别棋盘内装备。"""

from pathlib import Path

from .core import identify
from ..board_recognition.cli import board_input
from ..common.stage_cli import configure_stage, run_stage, standalone


def configure(parser):
    configure_stage(parser)
    parser.add_argument("--board", type=Path, help="复用棋盘阶段或完整识别 JSON，省略则定位棋盘")
    parser.set_defaults(run=run)


def run(args):
    return run_stage(args, detect)


def detect(args, image, catalog):
    return identify(image, board_input(args.board, image, catalog), catalog)


def main(argv=None):
    return standalone(configure, __doc__, argv, prog=f"python -m {__package__}")
