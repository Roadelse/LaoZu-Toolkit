"""统一入口，按命令选择识别与优化功能。"""

from argparse import ArgumentParser

from .board_recognition import cli as board
from .equipment_identify import cli as inside
from .equipment_outside import cli as outside
from .optimizer import cli as optimizer
from .workflow import cli as recognition


def main(argv=None):
    parser = ArgumentParser(prog="python -m component", description="识别背包截图并优化装备摆放")
    commands = parser.add_subparsers(dest="command", required=True)
    board.configure(commands.add_parser("board", help="定位棋盘并判断单元格状态"))
    inside.configure(commands.add_parser("inside", help="识别棋盘内装备"))
    outside.configure(commands.add_parser("outside", help="识别棋盘上方装备"))
    recognition.configure(commands.add_parser("recognize", help="完整识别单张截图"))
    recognition.configure(commands.add_parser("batch", help="完整识别一组截图"), batch=True)
    optimizer.configure(commands.add_parser("optimize", help="从截图或识别结果优化摆放"))
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
