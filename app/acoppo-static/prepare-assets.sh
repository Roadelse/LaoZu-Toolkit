#!/usr/bin/env bash
# 准备机缘录屏依赖，并从统一素材清单复制底图和角标。
set -euo pipefail

app_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd -- "$app_dir/../.."
node "$app_dir/vendor-build/prepare.mjs"
exec "${LAOZU_PYTHON:-python3}" -m app.acoppo_assets --output "$app_dir"
