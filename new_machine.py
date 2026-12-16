"""Create the current machine's development YAML or print its existing path."""

import argparse
import os
import sys

from app.dev_env import ROOT, machine_config


def owner():
    if sys.platform == "linux":
        import pwd

        return pwd.getpwuid(os.geteuid()).pw_name, os.uname().nodename
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        def read_name(function):
            buf = ctypes.create_unicode_buffer(257)
            size = wintypes.DWORD(len(buf))
            if not function(buf, ctypes.byref(size)):
                raise ctypes.WinError()
            return buf.value

        return (read_name(ctypes.windll.advapi32.GetUserNameW),
                read_name(ctypes.windll.kernel32.GetComputerNameW))
    raise RuntimeError(f"Unsupported platform: {sys.platform}")


def create_config(root=ROOT):
    config = machine_config(root)
    if not config.is_file():
        username, hostname = owner()
        template = (root / "environment.example.yaml").read_text(encoding="utf-8-sig")
        config.parent.mkdir(parents=True, exist_ok=True)
        try:
            with config.open("x", encoding="utf-8", newline="\n") as output:
                output.write(f"# {username}@{hostname}\n{template}")
        except FileExistsError:
            if not config.is_file():
                raise
    return config.relative_to(root)


if __name__ == "__main__":
    try:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--import-qq", action="store_true", help="导入旧 .local/qq-bot.json，保留原件")
        args = parser.parse_args()
        path = create_config()
        if args.import_qq:
            from app.qqbot.config import import_legacy
            import_legacy(ROOT / ".local/qq-bot.json", ROOT / path)
        print(path.as_posix())
    except (RuntimeError, OSError, ValueError) as exc:
        sys.exit(str(exc))
