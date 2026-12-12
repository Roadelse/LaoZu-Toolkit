"""按 APK 自带清单获取当前版本的官方按需资源包。

< Last Update @ 2026-11-27 21:35:00 >

CHANGELOG
    - 2026-11-27 支持版本目录、字节数和 Unity 包头核验。
"""

from base64 import b64encode
from hashlib import md5, sha256
from pathlib import Path
import re
from struct import unpack_from
from tempfile import NamedTemporaryFile
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen
from xml.etree import ElementTree


def bundle_sizes(manifest: bytes, names: set[str]) -> tuple[str, dict[str, int]]:
    """从 XGame 的二进制清单读取版本目录和指定包的字节数。

    < Last Update @ 2026-11-27 21:35:00 >

    CHANGELOG
        - 2026-11-27 读取字符串记录和 ResItem 的大小字段。
    """
    if b"XGame.Asset.Load.WebLoadInfoConfig" not in manifest or b"lastModifiedTime" not in manifest:
        raise ValueError("webinfocfg.bin 的资源清单格式不匹配")
    dirs = re.findall(rb"\x06.{4}\x0e(web_[0-9]{10})", manifest, flags=re.S)
    if len(dirs) != 1:
        raise ValueError("webinfocfg.bin 中未找到唯一版本目录")

    sizes = {}
    for name in sorted(names):
        key = name.encode("ascii")
        # NRBF 字符串记录包含对象 ID 和短字符串长度，后接 ResItem.bytes。
        record = rb"\x06.{4}" + re.escape(bytes([len(key)]) + key)
        matches = list(re.finditer(record, manifest, flags=re.S))
        if len(matches) != 1 or matches[0].end() + 4 > len(manifest):
            raise ValueError(f"官方清单中未找到唯一资源包记录：{name}")
        size, = unpack_from("<I", manifest, matches[0].end())
        if size < 12 or size > 256 * 1024**2:
            raise ValueError(f"清单中的资源包大小无效：{name} {size}")
        sizes[name] = size
    return dirs[0].decode("ascii"), sizes


def bundle_header_ok(data: bytes) -> bool:
    """接受与 APK 离线读取器相同的两种 UnityFS 包封装。

    < Last Update @ 2026-11-27 21:35:00 >

    CHANGELOG
        - 2026-11-27 校验下载内容的包头。
    """
    return data.startswith((b"UnityFS\0", b"\x15-\x03\x04UnityFS\0"))


def read_bundle(url: str, size: int) -> bytes:
    """读取一个资源包并核对清单大小及 CDN 提供的内容摘要。

    < Last Update @ 2026-11-27 21:35:00 >

    CHANGELOG
        - 2026-11-27 限制读取长度并验证 Content-MD5。
    """
    with urlopen(url, timeout=25) as response:
        data = response.read(size + 1)
        expected_md5 = response.headers.get("Content-MD5")
    if len(data) != size or not bundle_header_ok(data):
        raise ValueError(f"资源大小或包头不符：{url}")
    if expected_md5 and b64encode(md5(data, usedforsecurity=False).digest()).decode("ascii") != expected_md5:
        raise ValueError(f"CDN 内容摘要不符：{url}")
    return data


def download_missing(apk, names: set[str], cache: Path) -> dict:
    """补齐装备精灵的资源包及依赖，记录官方清单与内容摘要。

    < Last Update @ 2026-11-27 21:35:00 >

    CHANGELOG
        - 2026-11-27 按当前 APK 版本补包并复用本地下载。
    """
    required = apk.dependency_bundles(sorted(names))
    missing = {name for name in required if apk.path(name) is None}
    if not missing:
        return {}

    data_dir = apk.index.parent
    manifest = (data_dir / "webinfocfg.bin").read_bytes()
    web_dir, sizes = bundle_sizes(manifest, missing)
    config = ElementTree.parse(data_dir.parent / "updateconfig.xml")
    project = config.getroot().find("project")
    local_version = project.find("local_version") if project is not None else None
    if local_version is None or local_version.get("ver") != web_dir.removeprefix("web_"):
        raise ValueError("APK 更新配置的版本和按需资源清单不一致")

    bases = []
    for tag in ("res_info", "res_info_backup"):
        node = project.find(tag)
        if node is not None and (url := node.get("url")):
            parsed = urlsplit(url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError(f"APK 更新配置中的 HTTPS 地址无效：{tag}")
            bases.append(url.rstrip("/") + "/")
    if not bases:
        raise ValueError("APK 更新配置没有资源下载地址")

    bundle_dir = cache / web_dir
    bundle_dir.mkdir(parents=True, exist_ok=True)
    entries = {}
    for name, size in sizes.items():
        target = bundle_dir / name
        content = target.read_bytes() if target.is_file() and target.stat().st_size == size else None
        urls = [urljoin(base, f"{web_dir}/{name}") for base in bases]
        used_url = None
        if content is None or not bundle_header_ok(content):
            errors = []
            for url in urls:
                try:
                    content = read_bundle(url, size)
                    used_url = url
                    break
                except (OSError, ValueError) as error:
                    errors.append(str(error))
            if used_url is None:
                raise ValueError(f"下载 {name} 失败：{' / '.join(errors)}")
            with NamedTemporaryFile(dir=bundle_dir, delete=False) as file:
                temporary = Path(file.name)
                try:
                    file.write(content)
                    file.close()
                    temporary.replace(target)
                finally:
                    temporary.unlink(missing_ok=True)
        apk.extra_files[name] = target
        entries[name] = {"size": size, "sha256": sha256(content).hexdigest(), "urls": urls}
    return {"directory": web_dir, "manifest_sha256": sha256(manifest).hexdigest(), "bundles": entries}
