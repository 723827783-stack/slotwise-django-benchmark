#!/usr/bin/env bash
# One-command reproduction: bootstrap the venv if needed, then run the full
# 10-case acceptance matrix (initial FAIL, reference PASS, 2 alternates PASS,
# 6 negative controls FAIL).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c 'import django, psycopg, pgserver' >/dev/null 2>&1; then
  bash scripts/setup.sh
fi

exec .venv/bin/python scripts/run_matrix.py "$@"
