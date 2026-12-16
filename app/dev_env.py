"""Load development tool paths for one command and its children."""

import hashlib
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
QQ_FIELDS = {"qq_bot_app_id", "qq_bot_app_secret", "qq_bot_data_dir"}
TOOLS = {
    "python": "LAOZU_PYTHON",
    "vcvars": "LAOZU_VCVARS",
    "cxx": "CXX",
    "pack_python": "LAOZU_PACK_PYTHON",
    "opencv_src": "LAOZU_OPENCV_SRC",
    "sevenzip": "LAOZU_SEVENZIP",
    "emcc": "EMCC",
    "em_config": "EM_CONFIG",
    "java_home": "JAVA_HOME",
    "android_home": "ANDROID_HOME",
    "chromium": "LAOZU_CHROMIUM",
    "tool_path": "LAOZU_TOOL_PATH",
}


def machine_hash():
    if sys.platform == "linux":
        machine_id = Path("/etc/machine-id").read_bytes()
    elif sys.platform == "win32":
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography",
                            0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            machine_id = winreg.QueryValueEx(key, "MachineGuid")[0].encode("utf-8")
    else:
        raise RuntimeError(f"Unsupported platform: {sys.platform}")
    return hashlib.sha256(machine_id).hexdigest()[:6]


def machine_config(root=ROOT):
    return root / ".local" / "environment" / sys.platform / f"{machine_hash()}.yaml"


def load_environment(config, env, root=ROOT):
    if not config.is_file():
        return
    import yaml

    try:
        data = yaml.safe_load(config.read_text(encoding="utf-8-sig"))
    except yaml.YAMLError as exc:
        line = getattr(exc, "problem_mark", None)
        raise ValueError(f"Invalid YAML at line {line.line + 1}" if line else "Invalid YAML") from None
    if data is None:
        return
    if not isinstance(data, dict):
        raise ValueError("expected a mapping of tool names to paths")

    def path(value):
        return str((root / Path(value).expanduser()).absolute())

    # Older generated templates contain this retired option.
    data.pop("wsl_distro", None)
    for key, value in data.items():
        # The Bot reads these itself. Never export credentials to build tools.
        if key in QQ_FIELDS:
            continue
        if key not in TOOLS:
            raise ValueError("unknown setting, see environment.example.yaml")
        if value is None:
            continue
        values = value if key == "tool_path" else [value]
        if not isinstance(values, list) or any(
            not isinstance(v, str) or not v.strip() or any(c in v for c in '\0\r\n"')
            for v in values
        ):
            raise ValueError(f"invalid value: {key}")
        if env.get(TOOLS[key]):
            continue
        if key == "tool_path":
            value = os.pathsep.join(map(path, values))
        elif not (key == "cxx" and "/" not in value and "\\" not in value):
            value = path(value)
        env[TOOLS[key]] = value
    if env.get("LAOZU_TOOL_PATH"):
        env["PATH"] = env["LAOZU_TOOL_PATH"] + os.pathsep + env.get("PATH", "")


def main():
    if len(sys.argv) < 2:
        sys.exit("Usage: with-env COMMAND [ARGS...]")
    if os.environ.get("LAOZU_ENV_LOADED") != sys.platform:
        try:
            config = machine_config()
        except (RuntimeError, OSError) as exc:
            sys.exit(f"Cannot identify machine: {exc}")
        try:
            load_environment(config, os.environ)
        except ImportError:
            sys.exit("Install PyYAML in the bootstrap Python or set LAOZU_PYTHON.")
        except (ValueError, OSError) as exc:
            sys.exit(f"{config}: {exc}")
        os.environ["LAOZU_ENV_LOADED"] = sys.platform
    args = sys.argv[1:]
    if os.name != "nt":
        os.execvp(args[0], args)
    return subprocess.call(args)


if __name__ == "__main__":
    sys.exit(main())
