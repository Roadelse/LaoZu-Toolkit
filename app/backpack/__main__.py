"""启动独立的背包工作台。"""

import argparse
from http.server import ThreadingHTTPServer
from pathlib import Path

import cv2

from component.optimizer.scoring import DEFAULT_CATALOG

from .server import Handler, Workspace


def server_arguments(parser, port):
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=port)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)


def make_server(args, handler=Handler):
    cv2.setNumThreads(1)
    workspace = Workspace(args.catalog)
    server = ThreadingHTTPServer((args.host, args.port), handler)
    server.workspace = workspace
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    server_arguments(parser, 8781)
    args = parser.parse_args(argv)
    try:
        with make_server(args) as server:
            print(f"老祖背包 · http://{args.host}:{server.server_port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"启动失败：{error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
