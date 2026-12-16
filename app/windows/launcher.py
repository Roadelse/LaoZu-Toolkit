"""Windows 目录版入口。迁移旧试包的数据，不启动第二个 QQ 会话。"""

from contextlib import closing, ExitStack
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory

from component.common import USER_DATA


def migrate(source, target):
    """首次导入旧 EXE 目录，原件保留。锁、缓存和截图索引由新版重建。"""
    internal = source.resolve() / "_internal"
    config = internal / ".local/qq-bot.json"
    queue = internal / ".local/qqbot/web-jobs.sqlite3"
    photos = internal / "Screenshot"
    if not internal.is_dir() or not (config.is_file() or queue.is_file() or photos.is_dir()):
        raise ValueError("请选择旧版 LaoZu-Toolkit.exe 所在的目录")
    if target.exists():
        raise FileExistsError(f"已有用户数据，不会覆盖：{target}")
    from app.qqbot.service import try_lock_bot

    with ExitStack() as stack:
        lock = queue.with_name("bot.lock")
        if lock.is_file() and not try_lock_bot(stack.enter_context(lock.open("rb"))):
            raise BlockingIOError("请先退出旧版 QQ Bot，再重新启动新版")
        with TemporaryDirectory(dir=target.parent) as tmp:
            staging = Path(tmp) / "data"
            staging.mkdir()
            if config.is_file():
                from app.qqbot.config import import_legacy
                import_legacy(config, staging / "config/environment.yaml")
            if queue.is_file():
                (staging / "qqbot").mkdir()
                with closing(sqlite3.connect(queue.as_uri() + "?mode=ro", uri=True)) as original, \
                        closing(sqlite3.connect(staging / "qqbot" / queue.name)) as backup:
                    original.backup(backup)
            for folder in ("", "illegal", "houtian"):
                for image in (photos / folder).glob("*"):
                    if image.is_file() and image.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
                        dest = staging / "Screenshot" / folder / image.name
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(image, dest)
            # Windows 上同卷重命名，若有其他实例先创建目标则失败，不覆盖。
            staging.rename(target)


def main():
    if USER_DATA is None:
        raise SystemExit("请使用打包后的 EXE，源码工作台使用 app/web/start.bat")
    pending = USER_DATA.with_suffix(".pending-import")
    try:
        if sys.argv[1:2] == ["--migrate-from"]:
            if len(sys.argv) != 3:
                raise ValueError("请指定旧版 EXE 所在目录")
            source = Path(sys.argv[2]).resolve()
            try:
                migrate(source, USER_DATA)
            except BlockingIOError:
                with pending.open("x", encoding="utf-8") as file:
                    file.write(str(source))
                print("旧版正在使用 QQ 队列。已登记迁移，退出旧版后首次启动时将自动导入。")
                return 0
            pending.unlink(missing_ok=True)
            print(f"已导入用户数据：{USER_DATA}")
            return 0
        if not USER_DATA.exists():
            old = Path(sys.executable).parent
            if pending.is_file():
                migrate(Path(pending.read_text(encoding="utf-8")), USER_DATA)
                pending.unlink()
            elif (old / "_internal/.local/qq-bot.json").is_file() or (old / "_internal/Screenshot/.archive-sha256").is_file():
                migrate(old, USER_DATA)
    except (OSError, ValueError, sqlite3.Error) as error:
        raise SystemExit(f"用户数据迁移失败：{error}") from error
    from app.web.__main__ import main as run
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
