#!/usr/bin/env python3
"""One-shot HTTP worker for the Slotwise verifier's multi-process race check.

The parent starts several copies of this file, waits until every copy has
finished Django startup and is waiting on a common "go" file, then releases
them at the same instant.  Each worker posts one booking request via Django's
test client and writes the HTTP status / JSON body to its result file.

Usage:
    python mp_worker.py <repo> <go-file> <out-file> <ready-file> <payload-file>
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path


def main() -> int:
    repo, go_file, out_file, ready_file, payload_file = sys.argv[1:6]
    sys.path.insert(0, repo)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "slotwise.settings")

    import django

    django.setup()

    from django.test import Client

    payload = json.loads(Path(payload_file).read_text(encoding="utf-8"))
    Path(ready_file).write_text("ready", encoding="utf-8")

    deadline = time.time() + 90
    while not Path(go_file).exists():
        if time.time() > deadline:
            return 3
        time.sleep(0.002)

    response = Client().post(
        "/api/bookings/", data=json.dumps(payload), content_type="application/json"
    )
    try:
        body = response.json()
    except Exception:
        body = None
    Path(out_file).write_text(
        json.dumps({"status": response.status_code, "body": body}), encoding="utf-8"
    )

    from django.db import connections

    connections.close_all()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
