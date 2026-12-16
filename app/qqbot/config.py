"""工作台和独立 Bot 共用本机 YAML，凭据不导出给其他工具。"""

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml

from app.dev_env import machine_config
from component.common import REPOSITORY, USER_DATA


def config_path():
    override = os.environ.get("QQ_BOT_CONFIG")
    if override:
        return Path(override).expanduser()
    return USER_DATA / "config/environment.yaml" if USER_DATA else machine_config()


def read_yaml(text):
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        raise ValueError("QQ 配置 YAML 格式错误") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError("QQ 配置应为 YAML 映射")
    return data


def save_credentials(path, app_id, secret):
    """仅改写两个标量，保留机器模板、路径和注释。"""
    if path.suffix.lower() == ".json":
        raise ValueError("旧 JSON 只供导入，请指定 YAML 文件")
    if path.is_file():
        text = path.read_text(encoding="utf-8-sig")
    elif not USER_DATA and not os.environ.get("QQ_BOT_CONFIG") and path == machine_config():
        text = (REPOSITORY / "environment.example.yaml").read_text(encoding="utf-8-sig")
    else:
        text = ""
    data = read_yaml(text)
    changes = {"qq_bot_app_id": app_id, "qq_bot_app_secret": secret}
    node = yaml.compose(text, Loader=yaml.SafeLoader)
    if node is None or (isinstance(node, yaml.MappingNode) and not node.flow_style):
        edits = []
        for key, value in (node.value if node else []):
            if key.value in changes:
                if not isinstance(value, yaml.ScalarNode) or value.start_mark.index < key.end_mark.index:
                    raise ValueError("QQ 配置请使用普通文本字段")
                edits.append((value.start_mark.index, value.end_mark.index,
                              json.dumps(changes[key.value], ensure_ascii=False)))
        for start, end, replacement in reversed(edits):
            text = text[:start] + (" " if text[:start].endswith(":") else "") + replacement + text[end:]
        for key, value in changes.items():
            if key not in data:
                text = text.rstrip() + ("\n" if text.strip() else "") + key + ": " + json.dumps(value) + "\n"
    else:
        text = yaml.safe_dump({**data, **changes}, allow_unicode=True, sort_keys=False)
    if read_yaml(text) != {**data, **changes}:
        raise ValueError("请检查 YAML 中的 QQ 配置")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(text)
            file.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def import_legacy(source, target):
    data = read_yaml(source.read_text(encoding="utf-8-sig"))
    app_id, secret = str(data.get("app_id", "")), data.get("app_secret")
    validate(app_id, secret)
    if target.exists():
        existing = read_yaml(target.read_text(encoding="utf-8-sig"))
        if any(existing.get(key) is not None for key in ("qq_bot_app_id", "qq_bot_app_secret")):
            raise ValueError("已有 QQ 凭据，已取消导入。")
    save_credentials(target, app_id, secret.strip())


def validate(app_id, secret):
    if (not isinstance(app_id, str) or not app_id.isascii() or not app_id.isdigit()
            or not isinstance(secret, str) or not secret.strip()):
        raise ValueError("请输入数字 AppID 和有效的 AppSecret。")


@dataclass(frozen=True)
class Config:
    app_id: str
    app_secret: str = field(repr=False)
    data_dir: Path
    lock_path: Path

    @classmethod
    def load(cls):
        path = config_path()
        if "QQ_BOT_APP_ID" in os.environ and "QQ_BOT_APP_SECRET" in os.environ and os.environ.get("QQ_BOT_CONFIG"):
            return cls.credentials(os.environ["QQ_BOT_APP_ID"], os.environ["QQ_BOT_APP_SECRET"], {})
        if USER_DATA and not os.environ.get("QQ_BOT_CONFIG") and not path.exists():
            legacy = path.with_name("qq-bot.json")
            if legacy.is_file():
                import_legacy(legacy, path)
        data = read_yaml(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
        app_id = data.get("qq_bot_app_id", data.get("app_id"))
        secret = data.get("qq_bot_app_secret", data.get("app_secret"))
        return cls.credentials(os.environ.get("QQ_BOT_APP_ID", str(app_id)),
                               os.environ.get("QQ_BOT_APP_SECRET", secret), data)

    @classmethod
    def available(cls):
        try:
            return cls.load()
        except (OSError, ValueError):
            return None

    @classmethod
    def credentials(cls, app_id, secret, data=None):
        validate(app_id, secret)
        if data is None:
            path = config_path()
            data = read_yaml(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
        custom_dir = os.environ.get("QQ_BOT_DATA_DIR")
        if custom_dir:
            data_dir = Path(custom_dir).expanduser()
        elif data.get("qq_bot_data_dir") is not None:
            folder = data["qq_bot_data_dir"]
            if not isinstance(folder, str) or not folder.strip():
                raise ValueError("qq_bot_data_dir 应为目录路径")
            data_dir = (USER_DATA or REPOSITORY) / Path(folder).expanduser()
        else:
            data_dir = (USER_DATA or REPOSITORY / ".local") / "qqbot"
        return cls(app_id, secret.strip(), data_dir, data_dir / "bot.lock")

    def save(self):
        save_credentials(config_path(), self.app_id, self.app_secret)
