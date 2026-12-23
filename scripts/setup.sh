#!/usr/bin/env bash
# Create the local virtualenv and install the pinned dependencies.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -x .venv/bin/python ]; then
  PYTHON="${PYTHON:-python3}"
  if [ -x "$HOME/.local/bin/python3.12" ]; then
    PYTHON="$HOME/.local/bin/python3.12"
  fi
  echo "creating .venv with $PYTHON"
  "$PYTHON" -m venv .venv
fi

.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -r initial/requirements-dev.txt
echo "venv ready: $(.venv/bin/python --version) / Django $(.venv/bin/python -c 'import django; print(django.get_version())') / pgserver $(.venv/bin/python -c 'import pgserver; print("ok")' 2>/dev/null || true)"
