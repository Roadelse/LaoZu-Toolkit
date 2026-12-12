#!/usr/bin/env bash
# 组装两个静态应用并预览发布目录。
set -euo pipefail

app_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ ! -f "$app_dir/../backpack-static/dist/index.html" ]]; then
    printf '%s\n' '请先运行 bash app/backpack-static/start.sh --build，生成背包发布产物。' >&2
    exit 1
fi
node "$app_dir/scripts/assemble.mjs" --if-changed
exec node "$app_dir/scripts/serve.mjs" "${1:-8782}"
