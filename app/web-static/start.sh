#!/usr/bin/env bash
# 组装两个静态应用并预览发布目录。
set -euo pipefail

app_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
backpack="$app_dir/../backpack-static"
root="$app_dir/../.."

# 页面文件由组装脚本直接复制。仅素材、编译输入过期或产物缺失时重建背包。
needs_build() {
    local file
    for file in data/{catalog.bin,board.zip,cells.zip,equipment.json,icons.json,images,thumbs}                 {bitboard,image-kernels}.{mjs,wasm} opencv-LICENSE.txt; do
        [[ -e "$backpack/dist/$file" ]] || return 0
    done
    for file in "$root"/assets/{catalog.json,images.zip}                 "$root"/component/common/{catalog,asset_images,equipment_groups,evidence}.py                 "$root/component/board_recognition/awakening_notice_glyphs.json"                 "$root/component/optimizer/bitboard.cpp" "$backpack"/src/*.cpp                 "$backpack"/scripts/*.py "$backpack/requirements-build.txt"; do
        [[ "$file" -nt "$backpack/dist/data/catalog.bin" ]] && return 0
    done
    return 1
}

if needs_build; then
    bash "$backpack/start.sh" --build-only
fi
node "$app_dir/scripts/assemble.mjs" --if-changed
exec node "$app_dir/scripts/serve.mjs" "${1:-8782}"
