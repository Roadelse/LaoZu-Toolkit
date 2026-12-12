#!/usr/bin/env bash
# 在本机启动前辈机缘图谱的静态站点。
# < Last Update @ 2026-12-07 22:26:03 >
#
# CHANGELOG
#   - 2026-12-07  使用 Python 标准库提供页面和录屏解码资源。

set -euo pipefail

app_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
port="${1:-8783}"

if ! command -v python3 >/dev/null 2>&1; then
    printf '%s\n' '启动前辈机缘图谱需要 Python 3。' >&2
    exit 1
fi

bash "$app_dir/prepare-assets.sh"
exec python3 -u -m http.server "$port" --bind 127.0.0.1 --directory "$app_dir"
