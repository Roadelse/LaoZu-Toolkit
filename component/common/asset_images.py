"""打包和按需还原 APK 清单对应的图片。"""

from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re
from shutil import copyfileobj
from tempfile import NamedTemporaryFile, TemporaryDirectory
from zipfile import BadZipFile, ZipFile, ZipInfo

from .screenshot_archive import lock_index

IMAGE_ARCHIVE = "images.zip"
EXPORTED_IMAGE = re.compile(r"images/[0-9a-f]{64}\.(?:png|webp)")
CACHE_STAMP = ".archive-sha256"


def image_paths(value):
    """枚举清单引用的内容寻址图片。"""
    if isinstance(value, dict):
        for part in value.values():
            yield from image_paths(part)
    elif isinstance(value, list):
        for part in value:
            yield from image_paths(part)
    elif isinstance(value, str) and EXPORTED_IMAGE.fullmatch(value):
        yield value


@contextmanager
def asset_lock(root):
    cache = root / ".local"
    cache.mkdir(parents=True, exist_ok=True)
    with (cache / "asset-export.lock").open("a+b") as lock:
        lock_index(lock)
        yield


def pack_images(root, paths):
    """以固定顺序和时间戳写入普通 ZIP，再原子发布。"""
    target = root / IMAGE_ARCHIVE
    with NamedTemporaryFile(dir=root, delete=False) as file:
        staging = Path(file.name)
        try:
            with ZipFile(file, "w") as archive:
                for path in sorted(paths):
                    archive.writestr(ZipInfo(path), (root / path).read_bytes())
            file.close()
            if not target.is_file() or target.read_bytes() != staging.read_bytes():
                staging.replace(target)
        finally:
            staging.unlink(missing_ok=True)


def _is_materialized(images, digest, paths):
    try:
        if (images / CACHE_STAMP).read_text(encoding="ascii").strip() != digest:
            return False
        present = {path.name for path in images.iterdir() if path.is_file()}
    except (FileNotFoundError, NotADirectoryError, UnicodeError):
        return False
    return all(Path(path).name in present for path in paths)


def _unpack(root, bundle, digest, paths):
    images = root / "images"
    if images.is_symlink():
        raise ValueError(f"图片缓存不能写入符号链接：{images}")
    try:
        with ZipFile(bundle) as archive, TemporaryDirectory(prefix=".local-images-", dir=root) as directory:
            members = archive.namelist()
            if len(set(members)) != len(members) or any(not EXPORTED_IMAGE.fullmatch(name) for name in members):
                raise ValueError(f"图片包包含无效路径：{bundle}")
            if missing := paths.difference(members):
                raise ValueError(f"图片包缺少 {len(missing)} 项清单引用：{bundle}")
            staging = Path(directory)
            for name in members:
                with archive.open(name) as source, (staging / Path(name).name).open("wb") as target:
                    copyfileobj(source, target)
            images.mkdir(exist_ok=True)
            for name in members:
                filename = Path(name).name
                (staging / filename).replace(images / filename)
            stamp = staging / CACHE_STAMP
            stamp.write_text(digest + "\n", encoding="ascii")
            stamp.replace(images / CACHE_STAMP)
    except BadZipFile as error:
        raise ValueError(f"无法读取图片包：{bundle}") from error


def read_asset_catalog(path):
    """读清单，有 ZIP 时自动还原缺失或过期的图片目录。"""
    content = path.read_bytes()
    bundle = path.with_name(IMAGE_ARCHIVE)
    if not bundle.is_file():
        return content

    paths = set(image_paths(json.loads(content)))
    digest = sha256(bundle.read_bytes()).hexdigest()
    images = path.parent / "images"
    if _is_materialized(images, digest, paths):
        return content

    with asset_lock(path.parent):
        content = path.read_bytes()
        paths = set(image_paths(json.loads(content)))
        digest = sha256(bundle.read_bytes()).hexdigest()
        if not _is_materialized(images, digest, paths):
            _unpack(path.parent, bundle, digest, paths)
    return content
