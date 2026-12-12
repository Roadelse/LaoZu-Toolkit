"""独立识别棋盘上方待摆放装备。"""

from pathlib import Path

from .core import identify
from ..board_recognition.cli import board_input
from ..common.stage_cli import configure_stage, load_stage, run_stage, standalone


def configure(parser):
    configure_stage(parser)
    parser.add_argument("--board", type=Path, help="复用棋盘阶段或完整识别 JSON，省略则定位棋盘")
    parser.add_argument("--inside", type=Path, help="复用盘内阶段或完整识别 JSON，省略则按需识别盘内装备")
    parser.set_defaults(run=run)


def run(args):
    return run_stage(args, detect)


def detect(args, image, catalog):
    inside = load_stage(args.inside, "inside") if args.inside is not None else None
    return identify(image, board_input(args.board, image, catalog), catalog, inside)


def main(argv=None):
    return standalone(configure, __doc__, argv, prog=f"python -m {__package__}")
