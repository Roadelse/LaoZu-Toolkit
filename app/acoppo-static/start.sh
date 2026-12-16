#!/usr/bin/env bash
# 在本机启动前辈机缘图谱的静态站点。
# < Last Update @ 2026-12-07 22:26:03 >
#
# CHANGELOG
#   - 2026-12-07  使用 Python 标准库提供页面和录屏解码资源。

set -euo pipefail

app_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ "${LAOZU_ENV_LOADED:-}" != linux && "$OSTYPE" == linux* && -d "$app_dir/../../.local/environment/linux" ]]; then
    exec bash "$app_dir/../with-env.sh" bash "$0" "$@"
fi
port="${1:-8783}"

python_bin="${LAOZU_PYTHON:-python3}"
if ! command -v "$python_bin" >/dev/null 2>&1; then
    printf '%s\n' '启动前辈机缘图谱需要 Python 3。' >&2
    exit 1
fi

bash "$app_dir/prepare-assets.sh"
exec "$python_bin" -u -m http.server "$port" --bind 127.0.0.1 --directory "$app_dir"
