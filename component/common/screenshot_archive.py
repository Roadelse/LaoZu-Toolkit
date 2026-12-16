"""按原始字节去重归档进入识别的截图。

< Last Update @ 2026-12-05 02:49:36 >

CHANGELOG
    - 2026-12-05 用单个持久化哈希索引完成截图去重。
    - 2026-11-30 归档通过解码的原始截图。
"""

from hashlib import sha256
from pathlib import Path
import os
import re
from functools import cache
from tempfile import NamedTemporaryFile
from threading import Lock

from . import REPOSITORY, USER_DATA

SCREENSHOTS = (USER_DATA or REPOSITORY) / "Screenshot"
ILLEGAL_SCREENSHOTS_DIR = "illegal"
EXAMPLE_SCREENSHOTS_DIR = "example"
IMAGE_EXTENSIONS = frozenset((".jpg", ".jpeg", ".png"))
INDEX_FILENAME = ".archive-sha256"
SHA256_LINE = re.compile(rb"[0-9a-f]{64}")

if os.name == "nt":
    import msvcrt

    def lock_index(file):
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_LOCK, 1)
else:
    from fcntl import LOCK_EX, flock

    def lock_index(file):
        flock(file.fileno(), LOCK_EX)


class ScreenshotArchive:
    """在内存查询已归档哈希，并将新增记录持久化到一个文本文件。

    < Last Update @ 2026-12-05 02:49:36 >

    CHANGELOG
        - 2026-12-05 启动时载入索引，新图按需读取其他进程更新的记录。
    """

    def __init__(self, directory):
        self.directory = directory.resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.index = self.directory / INDEX_FILENAME
        self.digests = set()
        self.terminated = True
        self.lock = Lock()
        with self.index.open("a+b") as file:
            lock_index(file)
            self.read_digests(file)

    def read_digests(self, file):
        file.seek(0)
        content = file.read()
        records = [line for line in content.splitlines() if SHA256_LINE.fullmatch(line)]
        self.digests = set(records)
        self.terminated = not content or content.endswith(b"\n")
        return records

    def reconcile(self):
        """Web 启动时核对截图数量，索引每个文件各保留一行。

        < Last Update @ 2026-12-05 >

        CHANGELOG
            - 2026-12-05 只在有效记录的数量与截图文件数不符时重算哈希。
        """
        with self.lock, self.index.open("r+b") as file:
            lock_index(file)
            records = self.read_digests(file)
            paths = sorted(path for path in self.directory.rglob("*")
                           if path.suffix.lower() in IMAGE_EXTENSIONS and path.is_file())
            if len(records) == len(paths):
                return
            records = [sha256(path.read_bytes()).hexdigest().encode("ascii") for path in paths]
            file.seek(0)
            file.write(b"".join(record + b"\n" for record in records))
            file.truncate()
            file.flush()
            self.digests = set(records)
            self.terminated = True

    def add(self, content, source=None, *, illegal=False):
        """将新截图原样归档，成功后追加哈希。

        < Last Update @ 2026-12-05 02:49:36 >

        CHANGELOG
            - 2026-12-05 命中直接返回，未命中时持有索引锁完成归档和登记。
        """
        digest = sha256(content).hexdigest()
        record = digest.encode("ascii")
        with self.lock:
            if record in self.digests:
                return digest
            with self.index.open("a+b") as file:
                lock_index(file)
                self.read_digests(file)
                if record in self.digests:
                    return digest
                if not (source is not None and source.suffix.lower() in IMAGE_EXTENSIONS
                        and source.resolve().is_relative_to(self.directory)):
                    self.write_original(content, digest, illegal)
                # 追加前补齐中断留下的行尾，重启后可继续读取完整记录。
                file.write((b"" if self.terminated else b"\n") + record + b"\n")
                file.flush()
                self.terminated = True
                self.digests.add(record)
        return digest

    def write_original(self, content, digest, illegal):
        extension = ".png" if content.startswith(b"\x89PNG\r\n\x1a\n") else ".jpg"
        name = f"capture-{digest}{extension}"
        illegal_dir = self.directory / ILLEGAL_SCREENSHOTS_DIR
        # 归档写成而索引未写成时，只检查两个可能的目标文件。
        for folder in (self.directory, illegal_dir):
            try:
                if (folder / name).read_bytes() == content:
                    return
            except FileNotFoundError:
                pass
        archive_dir = illegal_dir if illegal else self.directory
        if illegal:
            archive_dir.mkdir(exist_ok=True)
        with NamedTemporaryFile(dir=archive_dir, delete=False) as file:
            temporary = Path(file.name)
            try:
                file.write(content)
                file.close()
                temporary.replace(archive_dir / name)
            finally:
                temporary.unlink(missing_ok=True)


@cache
def get_archive(directory=SCREENSHOTS):
    """在当前进程中共享同一截图库的归档索引。"""
    return ScreenshotArchive(directory)


def archive_screenshot(content, source=None, *, directory=SCREENSHOTS, illegal=False):
    """将截图归档并返回 SHA-256，供命令行处理复用。"""
    return get_archive(directory).add(content, source, illegal=illegal)
