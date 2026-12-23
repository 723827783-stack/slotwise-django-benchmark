#!/usr/bin/env python
"""Start a throwaway local PostgreSQL server for development (no Docker needed).

Uses the optional pgserver package (pip install -r requirements-dev.txt), which
bundles PostgreSQL 16 server binaries.  Its data directory defaults to
<repo>/.pgdata and the server listens on a unix-domain socket.

Usage:
    eval "$(python scripts/dev_postgres.py --export)"   # set PG* env vars
    python scripts/dev_postgres.py --start              # human-readable info
    python scripts/dev_postgres.py --stop               # stop + delete .pgdata
"""
from __future__ import annotations

import argparse
import os
import shlex
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PGDATA = ROOT / ".pgdata"
DEFAULT_DB = "slotwise"


def _connect(host: str, port: int, user: str, dbname: str):
    import psycopg

    return psycopg.connect(host=host, port=port, user=user, dbname=dbname, autocommit=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", action="store_true", help="print shell export lines")
    parser.add_argument("--start", action="store_true", help="start and print details")
    parser.add_argument("--stop", action="store_true", help="stop and delete the data dir")
    parser.add_argument("--pgdata", default=str(DEFAULT_PGDATA))
    parser.add_argument("--database", default=DEFAULT_DB)
    args = parser.parse_args()

    try:
        import pgserver
    except ImportError:
        print("pgserver is not installed. Run: pip install -r requirements-dev.txt", file=sys.stderr)
        return 2

    if args.stop:
        server = pgserver.get_server(args.pgdata, cleanup_mode=None)
        server.cleanup()
        print("stopped and removed %s" % args.pgdata)
        return 0

    server = pgserver.get_server(args.pgdata, cleanup_mode=None)
    uri = server.get_uri()
    parsed = urlparse(uri)
    host = parse_qs(parsed.query).get("host", [""])[0]
    info = server.get_postmaster_info()
    port = int(getattr(info, "port", 5432) or 5432)
    user = parsed.username or "postgres"

    with _connect(host, port, user, "postgres") as conn:
        row = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (args.database,)).fetchone()
        if row is None:
            conn.execute('CREATE DATABASE "' + args.database + '"')

    exports = {
        "PGHOST": host,
        "PGPORT": str(port),
        "PGUSER": user,
        "PGPASSWORD": "",
        "PGDATABASE": args.database,
    }
    if args.export:
        for key, value in exports.items():
            print("export %s=%s" % (key, shlex.quote(value)))
        return 0

    print("Slotwise dev PostgreSQL is running.")
    print("  data directory: %s" % args.pgdata)
    print("  socket host:    %s" % host)
    print("  user:           %s" % user)
    print("  database:       %s" % args.database)
    print()
    print('Activate the environment with: eval "$(python scripts/dev_postgres.py --export)"')
    print("Then: python manage.py migrate && python manage.py seed_demo")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
