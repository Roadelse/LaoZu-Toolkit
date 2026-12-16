#!/usr/bin/env bash
# 组装两个静态应用并预览发布目录。
set -euo pipefail

app_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ "${LAOZU_ENV_LOADED:-}" != linux && "$OSTYPE" == linux* && -d "$app_dir/../../.local/environment/linux" ]]; then
    exec bash "$app_dir/../with-env.sh" bash "$0" "$@"
fi
node "$app_dir/scripts/assemble.mjs" --ensure-backpack --if-changed
exec node "$app_dir/scripts/serve.mjs" "${1:-8782}"
