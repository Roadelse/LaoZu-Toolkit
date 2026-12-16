"""All credential fixtures live in an isolated temporary directory."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import yaml

from app.dev_env import load_environment
from app.qqbot import config
from app.qqbot.config import Config, import_legacy


class ConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "machine.yaml"
        for mock in (patch.dict(os.environ, {}, clear=True),
                     patch.object(config, "USER_DATA", None),
                     patch.object(config, "machine_config", return_value=self.path)):
            mock.start()
            self.addCleanup(mock.stop)

    def test_first_save(self):
        self.assertIsNone(Config.available())
        Config.credentials("00123", "fake: true # test").save()
        self.assertEqual(Config.load().app_id, "00123")
        self.assertEqual(Config.load().app_secret, "fake: true # test")
        self.assertNotIn("fake", repr(Config.load()))
        self.assertIn("vcvars: null", self.path.read_text(encoding="utf8"))
        self.assertFalse(list(self.root.glob("*.json")))
        env = {}
        load_environment(self.path, env)
        self.assertEqual(env, {})

    def test_preserve_settings_and_env(self):
        self.path.write_text("cxx: clang++ # local\nqq_bot_data_dir: work\nqq_bot_app_id: null # bot\n")
        Config.credentials("123", "secret").save()
        Config.credentials("456", "new").save()
        self.assertIn("cxx: clang++ # local", self.path.read_text())
        self.assertIn('"456" # bot', self.path.read_text())
        self.assertEqual(Config.load().data_dir, config.REPOSITORY / "work")
        os.environ.update(QQ_BOT_APP_SECRET="temporary", QQ_BOT_DATA_DIR=str(self.root))
        self.assertEqual(Config.load().app_secret, "temporary")
        self.assertEqual(Config.load().lock_path, self.root / "bot.lock")
        self.assertNotIn("temporary", self.path.read_text())

    def test_bad_yaml(self):
        original = "qq_bot_app_secret: [fake-secret\n"
        self.path.write_text(original)
        with self.assertRaises(ValueError) as error:
            load_environment(self.path, {})
        self.assertNotIn("fake-secret", str(error.exception))
        with self.assertRaises(ValueError):
            Config.credentials("123", "test").save()
        self.assertEqual(self.path.read_text(), original)

    def test_legacy_import(self):
        old = self.root / "qq-bot.json"
        old.write_text('{"app_id":"123","app_secret":"mock"}')
        import_legacy(old, self.path)
        self.assertEqual(Config.load().app_secret, "mock")
        with self.assertRaises(ValueError):
            import_legacy(old, self.path)
        self.assertTrue(old.is_file())

    def test_exe_upgrade(self):
        target = self.root / "config"
        target.mkdir()
        (target / "qq-bot.json").write_text('{"app_id":"123","app_secret":"mock"}')
        with patch.object(config, "USER_DATA", self.root):
            self.assertEqual(Config.load().app_id, "123")
            Config.credentials("456", "new").save()
            self.assertEqual(Config.load().app_id, "456")
            self.assertTrue((target / "environment.yaml").is_file())
            self.assertFalse(self.path.exists())

    def test_override(self):
        override = self.root / "override.yaml"
        os.environ["QQ_BOT_CONFIG"] = str(override)
        Config.credentials("123", "test").save()
        self.assertEqual(yaml.safe_load(override.read_text())["qq_bot_app_id"], "123")
        self.assertFalse(self.path.exists())
