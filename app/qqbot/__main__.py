"""启动独立的 QQ 背包机器人。"""

import argparse
from getpass import getpass
import sys
import logging
from pathlib import Path

import cv2

from component.common.catalog import Catalog
from component.optimizer.scoring import DEFAULT_CATALOG, read_json
from component.common.screenshot_archive import get_archive

from .config import Config, config_path
from .processor import Processor


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        config = Config.available()
        if config is None:
            if not sys.stdin.isatty():
                parser.exit(1, "缺少可用的 QQ Bot 配置。请在终端启动以输入 AppID 和 AppSecret。\n")
            print(f"请输入 QQ Bot 凭据，将保存到 {config_path()}。")
            while config is None:
                try:
                    config = Config.credentials(input("AppID: ").strip(), getpass("AppSecret: "))
                except ValueError as error:
                    print(error)
            config.save()
        from .service import Service
        cv2.setNumThreads(1)
        archive = get_archive()
        archive.reconcile()
        processor = Processor(Catalog(args.catalog), read_json(args.catalog), archive)
        return Service(config, processor).run()
    except (KeyboardInterrupt, EOFError):
        return 0
    except (OSError, ValueError, KeyError, ImportError) as error:
        parser.exit(1, f"QQ Bot 启动失败（{type(error).__name__}）。\n")


if __name__ == "__main__":
    raise SystemExit(main())
