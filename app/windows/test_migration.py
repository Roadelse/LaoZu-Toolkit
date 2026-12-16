"""使用临时目录和模拟配置验证旧试包升级。"""

from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import yaml

from app.windows import launcher


class MigrationTest(unittest.TestCase):
    def test_deferred_import_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            old = base / "旧版 目录"
            internal = old / "_internal"
            data = internal / ".local"
            bot = data / "qqbot"
            bot.mkdir(parents=True)
            (bot / "bot.lock").touch()
            (data / "qq-bot.json").write_bytes(b'{"app_id":"123","app_secret":"test"}')
            for folder in ("", "example", "illegal", "houtian"):
                path = internal / "Screenshot" / folder
                path.mkdir(exist_ok=True)
                (path / "test.png").write_bytes(b"mock")
            target = base / "LaoZu-Toolkit"
            with patch.object(launcher, "USER_DATA", target), \
                    patch("sys.argv", ["tool.exe", "--migrate-from", str(old)]), \
                    patch("app.qqbot.service.try_lock_bot", return_value=False):
                self.assertEqual(launcher.main(), 0)
                self.assertFalse(target.exists())
            with closing(sqlite3.connect(bot / "web-jobs.sqlite3")) as db:
                db.execute("CREATE TABLE preferences AS SELECT 42 AS value")
                db.commit()
            with patch.object(launcher, "USER_DATA", target), patch("sys.argv", ["tool.exe"]), \
                    patch("app.web.__main__.main", return_value=0):
                self.assertEqual(launcher.main(), 0)
            self.assertFalse(target.with_suffix(".pending-import").exists())
            self.assertEqual(yaml.safe_load((target / "config/environment.yaml").read_text()),
                             {"qq_bot_app_id": "123", "qq_bot_app_secret": "test"})
            self.assertFalse((target / "config/qq-bot.json").exists())
            self.assertFalse((target / "qqbot/bot.lock").exists())
            with closing(sqlite3.connect(target / "qqbot/web-jobs.sqlite3")) as db:
                self.assertEqual(db.execute("SELECT value FROM preferences").fetchone(), (42,))
            for folder in ("", "illegal", "houtian"):
                self.assertTrue((target / "Screenshot" / folder / "test.png").is_file())
            self.assertFalse((target / "Screenshot/example").exists())
            with self.assertRaises(FileExistsError):
                launcher.migrate(old, target)
