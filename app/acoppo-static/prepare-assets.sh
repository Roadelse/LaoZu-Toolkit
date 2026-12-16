#!/usr/bin/env bash
# 准备机缘录屏依赖，并从统一素材清单复制底图和角标。
set -euo pipefail

app_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ "${LAOZU_ENV_LOADED:-}" != linux && "$OSTYPE" == linux* && -d "$app_dir/../../.local/environment/linux" ]]; then
    exec bash "$app_dir/../with-env.sh" bash "$0" "$@"
fi
cd -- "$app_dir/../.."
node "$app_dir/vendor-build/prepare.mjs"
exec "${LAOZU_PYTHON:-python3}" -m app.acoppo_assets --output "$app_dir"
