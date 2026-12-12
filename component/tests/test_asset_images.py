"""背包图片包的生成和本地缓存回归。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from component.common.asset_images import IMAGE_ARCHIVE, pack_images, read_asset_catalog


IMAGE = f"images/{'0' * 64}.png"


class AssetImagesTest(unittest.TestCase):
    def test_cold_restore_warm_reuse_and_refresh(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = root / "catalog.json"
            catalog.write_text(json.dumps({"path": IMAGE}))
            image = root / IMAGE
            image.parent.mkdir()
            image.write_bytes(b"first")
            pack_images(root, {IMAGE})
            bundle = root / IMAGE_ARCHIVE
            original_zip = bundle.read_bytes()
            pack_images(root, {IMAGE})
            self.assertEqual(bundle.read_bytes(), original_zip)

            image.unlink()
            image.parent.rmdir()
            self.assertEqual(read_asset_catalog(catalog), catalog.read_bytes())
            self.assertEqual(image.read_bytes(), b"first")
            with patch("component.common.asset_images.ZipFile", side_effect=AssertionError("无需重复解包")):
                self.assertEqual(read_asset_catalog(catalog), catalog.read_bytes())
            image.unlink()
            read_asset_catalog(catalog)
            self.assertEqual(image.read_bytes(), b"first")

            image.write_bytes(b"second")
            pack_images(root, {IMAGE})
            image.write_bytes(b"stale")
            read_asset_catalog(catalog)
            self.assertEqual(image.read_bytes(), b"second")

    def test_archive_rejects_unexpected_file_paths(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = root / "catalog.json"
            catalog.write_text(json.dumps({"path": IMAGE}))
            with ZipFile(root / IMAGE_ARCHIVE, "w") as bundle:
                bundle.writestr(IMAGE, b"valid name")
                bundle.writestr("images/../unexpected.png", b"invalid name")
            with self.assertRaisesRegex(ValueError, "无效路径"):
                read_asset_catalog(catalog)
            self.assertFalse((root / "images").exists())
            self.assertFalse((root / "unexpected.png").exists())
