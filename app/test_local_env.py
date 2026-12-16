from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import os
import sys
from unittest.mock import patch

import yaml
import unittest

from app.dev_env import QQ_FIELDS, ROOT, TOOLS, load_environment, machine_config, machine_hash
from new_machine import create_config


class LocalEnvironmentTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = machine_config(self.root)
        self.config.parent.mkdir(parents=True)

    def load(self, text, **env):
        self.config.write_text(text, encoding="utf8")
        load_environment(self.config, env, self.root)
        return env

    def test_platform_and_paths(self):
        env = self.load("""
python: 本机 tools/python.exe
cxx: clang++
tool_path: [tools, bin]
wsl_distro: Ubuntu
emcc: null
""", PATH="original")
        self.assertEqual(env["LAOZU_PYTHON"], str(self.root / "本机 tools/python.exe"))
        self.assertEqual(env["CXX"], "clang++")
        self.assertNotIn("LAOZU_WSL_DISTRO", env)
        self.assertNotIn("EMCC", env)
        self.assertEqual(env["PATH"].split(os.pathsep),
                         [str(self.root / "tools"), str(self.root / "bin"), "original"])

    def test_overrides(self):
        env = self.load("{python: venv, tool_path: [tools], sevenzip: zip}",
                        LAOZU_PYTHON="override", LAOZU_TOOL_PATH="first", PATH="original")
        self.assertEqual(env["LAOZU_PYTHON"], "override")
        self.assertEqual(env["PATH"], "first" + os.pathsep + "original")
        self.assertEqual(env["LAOZU_SEVENZIP"], str(self.root / "zip"))

    def test_invalid_config(self):
        for data in ("windows: {}", "pyhton: bad", "python: 123",
                     "tool_path: bin", "python: ["):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.load(data)

    def test_example(self):
        template = (ROOT / "environment.example.yaml").read_text(encoding="utf8")
        self.assertEqual(yaml.safe_load(template), dict.fromkeys(set(TOOLS) | QQ_FIELDS))
        self.assertEqual(self.load(template), {})

    def test_generation_preserves_edits(self):
        (self.root / "environment.example.yaml").write_text("python: null\n")
        path = create_config(self.root)
        self.assertEqual(path, self.config.relative_to(self.root))
        self.assertEqual(yaml.safe_load(self.config.read_text(encoding="utf8")), {"python": None})
        self.config.write_text("cxx: custom\n")
        self.assertEqual(create_config(self.root), path)
        self.assertEqual(self.config.read_text(), "cxx: custom\n")

    def test_no_fallback(self):
        for other in (self.root / ".local/environment.yaml", self.config.with_name("other.yaml"),
                      self.config.parent.parent / "other" / self.config.name):
            other.parent.mkdir(parents=True, exist_ok=True)
            other.write_text("cxx: wrong\n")
        env = {}
        load_environment(machine_config(self.root), env, self.root)
        self.assertEqual(env, {})

    def test_linux_raw_bytes(self):
        with patch.object(sys, "platform", "linux"), patch.object(Path, "read_bytes", return_value=b"id\n"):
            self.assertEqual(machine_hash(), hashlib.sha256(b"id\n").hexdigest()[:6])

    def test_unsupported(self):
        with patch.object(sys, "platform", "darwin"), self.assertRaises(RuntimeError):
            create_config(self.root)
