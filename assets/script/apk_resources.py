"""读取解包后的资源索引、Unity 资源包和游戏配置表。
< Last Update @ 2026-11-26 15:27:57 >

CHANGELOG
    - 2026-11-26 初始化离线资源读取。
"""

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import struct

import UnityPy


@dataclass(frozen=True)
class AssetRef:
    """资源索引里的短资源名、包名和依赖哈希。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 记录资源来源。
    """

    name: str
    bundle: str
    dependencies: tuple[int, ...]


class ApkResources:
    """使用 APK 索引定位资源，允许补充同版本的本地资源包。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 实现索引解析及分组加载。
    """

    def __init__(self, apk_dir: Path, extra_dirs: list[Path]):
        """读取索引并建立资源名与哈希查找表。
        < Last Update @ 2026-11-26 15:27:57 >

        CHANGELOG
            - 2026-11-26 读取索引并建立资源名与哈希查找表。
        """
        data_dirs = (apk_dir / "assets" / "data", apk_dir)
        self.index = next((p / "asset2bundlerecords.bin" for p in data_dirs
                           if (p / "asset2bundlerecords.bin").is_file()), None)
        if self.index is None:
            raise ValueError(f"找不到 asset2bundlerecords.bin：{apk_dir}")

        self.extra_files = {}
        for directory in extra_dirs:
            if not directory.is_dir():
                raise ValueError(f"补充资源目录不存在：{directory}")
            for path in sorted(directory.rglob("*.bin")):
                if path.name in self.extra_files and path != self.extra_files[path.name]:
                    if path.read_bytes() != self.extra_files[path.name].read_bytes():
                        raise ValueError(f"补充目录含有不同内容的同名资源包：{path.name}")
                self.extra_files[path.name] = path

        raw = self.index.read_bytes()
        bundle_bytes, lookup_bytes = struct.unpack_from("<QQ", raw)
        lookup = 16 + bundle_bytes
        records = lookup + lookup_bytes
        if lookup + 4 > len(raw) or records > len(raw):
            raise ValueError("资源索引的查找区超出文件长度")
        (expected_count,) = struct.unpack_from("<I", raw, lookup)
        if lookup_bytes != 4 + expected_count * 8:
            raise ValueError("资源索引的查找区长度不匹配")

        self.by_hash = {}
        self.by_name = defaultdict(list)
        for key, offset in struct.iter_unpack("<II", raw[lookup + 4:records]):
            pos = records + offset
            (length,) = struct.unpack_from("<H", raw, pos)
            start = pos + 2
            end = start + length
            name = raw[start:end].decode()
            bundle_offset, count = struct.unpack_from("<IH", raw, end)
            bundle_start = 16 + bundle_offset
            (bundle_length,) = struct.unpack_from("<H", raw, bundle_start)
            bundle_end = bundle_start + 2 + bundle_length
            bundle = raw[bundle_start + 2:bundle_end].decode()
            if Path(bundle).name != bundle or not bundle.endswith(".bin") or bundle_end > lookup:
                raise ValueError(f"索引中的资源包名称无效：{bundle!r}")
            dependencies = struct.unpack_from(f"<{count}I", raw, end + 6)
            ref = AssetRef(name, bundle, dependencies)
            self.by_hash[key] = ref
            self.by_name[name.casefold()].append(ref)

    def path(self, bundle: str) -> Path | None:
        """查找 APK 自带或补充的资源包。
        < Last Update @ 2026-11-26 15:27:57 >

        CHANGELOG
            - 2026-11-26 查找 APK 自带或补充的资源包。
        """
        local = self.index.parent / bundle
        return local if local.is_file() else self.extra_files.get(bundle)

    def reference(self, name: str) -> AssetRef | None:
        """在索引中解析短资源名，优先选择可用包。
        < Last Update @ 2026-11-26 15:27:57 >

        CHANGELOG
            - 2026-11-26 在索引中解析短资源名，优先选择可用包。
        """
        choices = self.by_name.get(name.casefold(), ())
        return next((ref for ref in choices if self.path(ref.bundle)),
                    choices[0] if choices else None)

    def dependency_bundles(self, names: list[str]) -> set[str]:
        """沿资源依赖查找全部所需包。
        < Last Update @ 2026-11-26 15:27:57 >

        CHANGELOG
            - 2026-11-26 沿资源依赖查找全部所需包。
        """
        refs = [ref for name in names if (ref := self.reference(name))]
        visited = set()
        bundles = set()
        while refs:
            ref = refs.pop()
            if ref in visited:
                continue
            visited.add(ref)
            bundles.add(ref.bundle)
            refs.extend(self.by_hash[key] for key in ref.dependencies if key in self.by_hash)
        return bundles

    def load(self, bundles) -> UnityPy.Environment:
        """去掉外层标记，加载成 Unity 环境。
        < Last Update @ 2026-11-26 15:27:57 >

        CHANGELOG
            - 2026-11-26 去掉外层标记，加载成 Unity 环境。
        """
        env = UnityPy.Environment()
        for bundle in sorted(set(bundles)):
            path = self.path(bundle)
            if path is None:
                continue
            raw = path.read_bytes()
            if raw[:4] == b"\x15-\x03\x04" and raw[4:12] == b"UnityFS\0":
                raw = raw[4:]
            if not raw.startswith(b"UnityFS\0"):
                raise ValueError(f"不支持的 Unity 包头：{path}")
            env.load_file(raw, name=bundle)
        return env

    def tables(self, required: set[str], optional: set[str]) -> dict:
        """按资源索引加载所需的配置 TextAsset。
        < Last Update @ 2026-11-26 15:27:57 >

        CHANGELOG
            - 2026-11-26 按资源索引加载所需的配置 TextAsset。
        """
        env = self.load(self.dependency_bundles(sorted(required | optional)))
        tables = {}
        for reader in env.objects:
            if reader.type.name != "TextAsset" or reader.peek_name() not in required | optional:
                continue
            asset = reader.parse_as_object()
            tables[asset.m_Name] = GameTable(asset.m_Name, asset.m_Script.encode("utf-8", "surrogateescape"))
        if missing := required - tables.keys():
            raise ValueError(f"缺少必需配置表：{', '.join(sorted(missing))}")
        return tables


class GameTable:
    """解析固定宽度记录、主索引和附在记录区后的变量数据。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 支持字符串、数组和复合索引表。
    """

    def __init__(self, name: str, raw: bytes):
        """检查并拆解配置表的索引、记录和变量数据。
        < Last Update @ 2026-11-26 15:27:57 >

        CHANGELOG
            - 2026-11-26 检查并拆解配置表的索引、记录和变量数据。
        """
        self.name = name
        magic, size, stride, count, index_count = struct.unpack_from("<4IH", raw)
        if magic != 0xFFEEDDBB or size != len(raw) or not stride or stride % 4 or not index_count:
            raise ValueError(f"{name} 的配置表格式不匹配")
        index_start = 56 + 16 * index_count
        indexes = list(struct.iter_unpack("<4I", raw[56:index_start]))
        rows_start = index_start + max(offset + size for offset, size, _, _ in indexes)
        rows_end = rows_start + count * stride
        if rows_end > len(raw):
            raise ValueError(f"{name} 的记录区不完整")
        self.columns = stride // 4
        self.rows = list(struct.iter_unpack(f"<{stride // 4}I", raw[rows_start:rows_end]))
        self.pool = raw[rows_end:]
        offset, size, step, _ = indexes[0]
        self.by_id = {}
        if step == 8:
            for key, pos in struct.iter_unpack("<II", raw[index_start + offset:index_start + offset + size]):
                if pos % stride or pos // stride >= count:
                    raise ValueError(f"{name} 的记录索引无效：{key}")
                self.by_id[key] = self.rows[pos // stride]

    def text(self, offset: int) -> str:
        """读取以零结尾的 UTF-8 字符串。
        < Last Update @ 2026-11-26 15:27:57 >

        CHANGELOG
            - 2026-11-26 读取以零结尾的 UTF-8 字符串。
        """
        return self.pool[offset:self.pool.index(b"\0", offset)].decode()

    def integers(self, offset: int) -> tuple[int, ...]:
        """读取带长度的有符号整数数组。
        < Last Update @ 2026-11-26 15:27:57 >

        CHANGELOG
            - 2026-11-26 读取带长度的有符号整数数组。
        """
        (count,) = struct.unpack_from("<I", self.pool, offset)
        if count > (len(self.pool) - offset - 4) // 4:
            raise ValueError(f"{self.name} 的数组长度无效：{offset}")
        return struct.unpack_from(f"<{count}i", self.pool, offset + 4)
