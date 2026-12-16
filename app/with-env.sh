#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
if [[ "$OSTYPE" != linux* || ! -d "$root/.local/environment/linux" ]]; then exec "$@"; fi
for py in "${LAOZU_PYTHON:-}" "$root/.venv/bin/python" python3; do
    if [[ -n "$py" ]] && "$py" -I -c 'import yaml' 2>/dev/null; then
        exec "$py" -I "$root/app/dev_env.py" "$@"
    fi
done
if command -v uv >/dev/null; then
    exec uv run --no-project --with PyYAML python -I "$root/app/dev_env.py" "$@"
fi
echo 'Install PyYAML in the bootstrap Python or set LAOZU_PYTHON.' >&2
exit 1
