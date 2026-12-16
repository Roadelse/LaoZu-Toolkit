"""Windows 试包仅在默认端口不可用时改用系统分配的端口。"""

from http.server import ThreadingHTTPServer
import sys


def listen(host, port, handler):
    if port is not None:
        return ThreadingHTTPServer((host, port), handler)
    try:
        return ThreadingHTTPServer((host, 8780), handler)
    except OSError as error:
        if getattr(error, "winerror", None) not in (10013, 10048):
            raise
        print(f"默认端口 8780 不可用（WinError {error.winerror}），正在自动选择端口。", file=sys.stderr)
    return ThreadingHTTPServer((host, 0), handler)
