"""读取服务端 QQ 机器人配置。

< Last Update @ 2026-12-02 17:25:44 >

CHANGELOG
    - 2026-12-12 从独立应用目录定位仓库根目录。
"""

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


ROOT = Path(__file__).resolve().parents[2]
LOCAL_CONFIG = ROOT / ".local" / "qq-bot.json"


@dataclass(frozen=True)
class Config:
    app_id: str
    app_secret: str = field(repr=False)
    data_dir: Path
    lock_path: Path

    @classmethod
    def load(cls):
        """读取环境变量和本地账号配置。"""
        app_id = os.environ.get("QQ_BOT_APP_ID")
        secret = os.environ.get("QQ_BOT_APP_SECRET")
        if app_id is not None and secret is not None:
            return cls.credentials(app_id, secret)
        override = os.environ.get("QQ_BOT_CONFIG")
        path = Path(override) if override else LOCAL_CONFIG
        data = json.loads(path.read_text(encoding="utf-8")) if override or path.is_file() else {}
        if not isinstance(data, dict):
            raise ValueError("QQ 配置应为 JSON 对象")
        return cls.credentials(app_id if app_id is not None else str(data.get("app_id", "")),
                               secret if secret is not None else data.get("app_secret", ""))

    @classmethod
    def available(cls):
        try:
            return cls.load()
        except (OSError, ValueError):
            return None

    @classmethod
    def credentials(cls, app_id, secret):
        if (not isinstance(app_id, str) or not app_id.isascii() or not app_id.isdigit()
                or not isinstance(secret, str) or not secret.strip()):
            raise ValueError("请输入数字 AppID 和有效的 AppSecret。")
        custom_dir = os.environ.get("QQ_BOT_DATA_DIR")
        data_dir = Path(custom_dir) if custom_dir else ROOT / ".local" / "qqbot"
        return cls(app_id, secret.strip(), data_dir, data_dir / "bot.lock")

    def save(self):
        LOCAL_CONFIG.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=LOCAL_CONFIG.parent, delete=False) as file:
            temporary = Path(file.name)
            try:
                json.dump({"app_id": self.app_id, "app_secret": self.app_secret}, file, indent=2)
                file.write("\n")
                file.close()
                temporary.replace(LOCAL_CONFIG)
            finally:
                temporary.unlink(missing_ok=True)
