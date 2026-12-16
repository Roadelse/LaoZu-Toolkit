#!/usr/bin/env bash
# 预览静态产物，需要时先构建。2026-12-02
set -euo pipefail

app_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ "${LAOZU_ENV_LOADED:-}" != linux && "$OSTYPE" == linux* && -d "$app_dir/../../.local/environment/linux" ]]; then
    exec bash "$app_dir/../with-env.sh" bash "$0" "$@"
fi
mode="${1:-}"
if [[ "$mode" == "--build" || "$mode" == "--build-only" ]]; then
    shift
    if [[ -z "${EMCC:-}" ]] && ! command -v em++ >/dev/null 2>&1; then
        sdk_dir="$app_dir/.local/emsdk-4.0.15"
        if [[ -f "$sdk_dir/.emscripten" ]]; then
            export EM_CONFIG="${EM_CONFIG:-$sdk_dir/.emscripten}"
            export EMCC="$sdk_dir/upstream/emscripten/em++"
        fi
    fi
    if [[ -n "${LAOZU_PYTHON:-}" ]]; then
        "$LAOZU_PYTHON" "$app_dir/scripts/build.py"
    elif python3 -c 'import cv2, numpy; from PIL import features; raise SystemExit(not features.check("webp"))' 2>/dev/null; then
        python3 "$app_dir/scripts/build.py"
    elif command -v uv >/dev/null 2>&1; then
        uv run --no-project --isolated --with-requirements "$app_dir/requirements-build.txt" \
            python "$app_dir/scripts/build.py"
    else
        printf '%s\n' '请安装 requirements-build.txt 中的构建依赖，或通过 LAOZU_PYTHON 指定构建解释器。' >&2
        exit 1
    fi
fi
if [[ "$mode" == "--build-only" ]]; then exit 0; fi
if [[ ! -f "$app_dir/dist/index.html" ]]; then
    printf '%s\n' '请先运行 bash app/backpack-static/start.sh --build。' >&2
    exit 1
fi
exec "${LAOZU_PYTHON:-python3}" -u -m http.server "${1:-8784}" --bind 127.0.0.1 --directory "$app_dir/dist"
