#!/usr/bin/env bash
# 选择装有对应组件依赖的 Python，并启动服务端应用。
set -euo pipefail

repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "${LAOZU_ENV_LOADED:-}" != linux && "$OSTYPE" == linux* && -d "$repo_dir/.local/environment/linux" ]]; then
    exec bash "$repo_dir/app/with-env.sh" bash "$0" "$@"
fi
module="$1"
shift
requirements=("$repo_dir/component/requirements.txt")
imports=(cv2 numpy PIL yaml)
case "$module" in
    app.backpack) ;;
    app.web|app.qqbot)
        requirements+=("$repo_dir/app/qqbot/requirements.txt")
        imports+=(httpx websockets)
        ;;
    *) printf '未知应用：%s\n' "$module" >&2; exit 1 ;;
esac
cd -- "$repo_dir"

python_ready() {
    [[ -x "$1" ]] && "$1" -I - "${#requirements[@]}" "${requirements[@]}" "${imports[@]}" >/dev/null 2>&1 <<'PY'
from importlib import import_module
from importlib.metadata import version
from pathlib import Path
import sys

if sys.version_info[:2] != (3, 13):
    raise SystemExit(1)
import_offset = 2 + int(sys.argv[1])
for requirement_file in sys.argv[2:import_offset]:
    for line in Path(requirement_file).read_text().splitlines():
        requirement = line.partition("#")[0].strip()
        if requirement:
            package, pinned = requirement.split("==", 1)
            if version(package.strip()) != pinned.strip():
                raise SystemExit(1)

for module_name in sys.argv[import_offset:]:
    import_module(module_name)
PY
}

if [[ -n "${LAOZU_PYTHON:-}" ]]; then
    if ! python_ready "$LAOZU_PYTHON"; then
        printf 'LAOZU_PYTHON 需要指向装有项目依赖的 Python 3.13。\n' >&2
        exit 1
    fi
    exec "$LAOZU_PYTHON" -E -s -m "$module" "$@"
fi

for candidate in \
    "$repo_dir/.venv/bin/python" \
    "${MAMBA_ROOT_PREFIX:+$MAMBA_ROOT_PREFIX/envs/laozu/bin/python}" \
    "${CONDA_PREFIX:+$CONDA_PREFIX/bin/python}" \
    "$(command -v python3.13 || true)"; do
    if python_ready "$candidate"; then
        exec "$candidate" -E -s -m "$module" "$@"
    fi
done

if command -v uv >/dev/null 2>&1; then
    uv_requirements=()
    for file in "${requirements[@]}"; do
        uv_requirements+=(--with-requirements "$file")
    done
    exec uv run --no-project --isolated --python 3.13 "${uv_requirements[@]}" \
        python -E -s -m "$module" "$@"
fi

printf '请安装 uv 以自动准备 Python 3.13，或在仓库根目录运行 python3 new_machine.py，在输出的 YAML 中设置 python。\n' >&2
exit 1
