"""独立识别棋盘位置和单元格状态。"""

from .core import recognize
from ..common.stage_cli import configure_stage, load_stage, run_stage, standalone


def configure(parser):
    configure_stage(parser)
    parser.set_defaults(run=run)


def board_input(path, image, catalog):
    return load_stage(path, "board") if path is not None else recognize(image, catalog)


def run(args):
    return run_stage(args, detect)


def detect(args, image, catalog):
    return recognize(image, catalog)


def main(argv=None):
    return standalone(configure, __doc__, argv, prog=f"python -m {__package__}")
