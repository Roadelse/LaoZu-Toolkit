"""启动本地背包、机缘和 QQ Bot 工作台。"""

import argparse
import logging
import subprocess
from threading import Lock

from app.backpack.__main__ import make_server, server_arguments
from app.qqbot.config import Config
from app.qqbot.processor import Processor

from .feed import Feed
from .server import ACOPPO, Handler


log = logging.getLogger("qqbot")


def start_qq(server, config):
    """为工作台启用 QQ 接入与网页联动。"""
    from app.qqbot.service import Service

    workspace = server.workspace
    processor = Processor(workspace.catalog, workspace.catalog_document, workspace.archive)
    feed = Feed(workspace)
    service = Service(config, processor, feed.publish)
    service.start()
    server.qq_feed = feed
    server.qq_service = service


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    server_arguments(parser, 8780)
    parser.add_argument("--no-qq", action="store_true", help="只启动背包和机缘页面")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    log.setLevel(logging.INFO)
    try:
        if subprocess.run(["node", ACOPPO / "vendor-build/prepare.mjs"]).returncode:
            return 1
        with make_server(args, Handler) as server:
            server.qq_feed = None
            server.qq_service = None
            server.qq_setup = None
            if not args.no_qq:
                config = Config.available()
                if config is not None:
                    start_qq(server, config)
                else:
                    setup_lock = Lock()

                    def configure(app_id, secret):
                        with setup_lock:
                            if server.qq_service is None:
                                config = Config.credentials(app_id, secret)
                                config.save()
                                start_qq(server, config)
                                server.qq_setup = None

                    server.qq_setup = configure
            try:
                print(f"老祖工具箱 · http://{args.host}:{server.server_port}", flush=True)
                server.serve_forever()
            finally:
                if server.qq_service is not None:
                    server.qq_feed.close()
                    server.qq_service.close()
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"启动失败：{error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
