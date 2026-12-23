#!/usr/bin/env bash
# Create the local virtualenv and install the pinned dependencies.
# Requires Python >= 3.10: Django 5.2 does not support Python 3.9.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

check_python() {
  "$1" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1
}

PYTHON_BIN=""
if [ -x .venv/bin/python ] && check_python .venv/bin/python; then
  PYTHON_BIN=.venv/bin/python
else
  candidates=()
  if [ -n "${PYTHON:-}" ]; then candidates+=("$PYTHON"); fi
  candidates+=(
    "$HOME/.local/bin/python3.12"
    "$HOME/.local/bin/python3.11"
    "$(command -v python3.12 || true)"
    "$(command -v python3.11 || true)"
    "$(command -v python3.10 || true)"
    "$(command -v python3 || true)"
  )
  for candidate in "${candidates[@]}"; do
    [ -n "$candidate" ] || continue
    [ -x "$candidate" ] || continue
    if check_python "$candidate"; then PYTHON_BIN="$candidate"; break; fi
  done
  if [ -z "$PYTHON_BIN" ]; then
    echo "ERROR: no Python >= 3.10 found. Django 5.2 requires Python >= 3.10." >&2
    echo "       system python3: $($(command -v python3 || echo true) --version 2>&1 || true)" >&2
    echo "       Install Python 3.12 (e.g. into ~/.local) and set PYTHON=/path/to/python3.12, then re-run." >&2
    exit 1
  fi
  echo "creating .venv with $("$PYTHON_BIN" --version 2>&1) ($PYTHON_BIN)"
  rm -rf .venv
  "$PYTHON_BIN" -m venv .venv
  PYTHON_BIN=.venv/bin/python
fi

"$PYTHON_BIN" -m pip install -q --upgrade pip
"$PYTHON_BIN" -m pip install -q -r initial/requirements-dev.txt
echo "venv ready: $("$PYTHON_BIN" --version) / Django $("$PYTHON_BIN" -c 'import django; print(django.get_version())') / pgserver ok"
