#!/usr/bin/env python3
"""Run the complete Slotwise acceptance matrix (baseline, reference, alternates, negatives).

For every case a fresh copy of `initial/` is made, the case's patch is
applied with `git apply`, and `verifier/verify.py` is run against it as a
separate process.  The whole matrix is reproducible with one command:

    python scripts/run_matrix.py

Outputs:
    verification-artifacts/<NN>-<slug>.json   machine readable report per case
    verification-artifacts/<NN>-<slug>.log    full stdout+stderr per case
    verification-artifacts/SHA256SUMS         sha256 of every recorded evidence file
    matrix-results.json                       summary consumed by TEST_EVIDENCE.md
    matrix.md                                 human readable table
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS = ROOT / "verification-artifacts"

CASES = [
    {
        "slug": "initial",
        "label": "initial — buggy baseline",
        "patch": None,
        "expected": "FAIL",
        "note": "starter workspace as shipped (visible tests green, 20/47 checks)",
    },
    {
        "slug": "reference",
        "label": "reference — room row locks + local-date recurrence",
        "patch": "reference/fix.patch",
        "expected": "PASS",
        "note": "SELECT ... FOR UPDATE on the room row; wall-clock anchored series",
    },
    {
        "slug": "alt-advisory-lock",
        "label": "alt — pg_advisory_xact_lock",
        "patch": "variants/alt-advisory-lock.patch",
        "expected": "PASS",
        "note": "same contract, different lock mechanism",
    },
    {
        "slug": "alt-serializable-retry",
        "label": "alt — SERIALIZABLE isolation + retry",
        "patch": "variants/alt-serializable-retry.patch",
        "expected": "PASS",
        "note": "PostgreSQL SSI with 40001 retry; no explicit locks",
    },
    {
        "slug": "alt-exclusion-constraint",
        "label": "alt — PostgreSQL EXCLUDE constraint migration (no app locks)",
        "patch": "variants/alt-exclusion-constraint.patch",
        "expected": "PASS",
        "note": "migration 0002 adds int8range gist exclusion constraint; no row/advisory locks",
    },
    {
        "slug": "bad-timezone-only",
        "label": "negative — only the timezone conversion fixed",
        "patch": "variants/bad-timezone-only.patch",
        "expected": "FAIL",
        "note": "one-line fix; conflicts, validation, series atomicity, races remain",
    },
    {
        "slug": "bad-no-series-atomic",
        "label": "negative — series not atomic",
        "patch": "variants/bad-no-series-atomic.patch",
        "expected": "FAIL",
        "note": "series row + occurrences committed one by one",
    },
    {
        "slug": "bad-inprocess-lock",
        "label": "negative — in-process mutex only",
        "patch": "variants/bad-inprocess-lock.patch",
        "expected": "FAIL",
        "note": "threading.RLock passes threads but fails the four separate server processes",
    },
    {
        "slug": "bad-no-cancel-filter",
        "label": "negative — cancelled bookings still block",
        "patch": "variants/bad-no-cancel-filter.patch",
        "expected": "FAIL",
        "note": "find_conflict forgets the status filter",
    },
    {
        "slug": "bad-no-reschedule-conflict",
        "label": "negative — reschedule skips the conflict check",
        "patch": "variants/bad-no-reschedule-conflict.patch",
        "expected": "FAIL",
        "note": "PATCH validates the window but never looks for overlaps",
    },
    {
        "slug": "bad-no-dst",
        "label": "negative — series repeats in UTC (DST drift)",
        "patch": "variants/bad-no-dst.patch",
        "expected": "FAIL",
        "note": "occurrences = first_start + 7*24h instead of local-date anchored",
    },
    {
        "slug": "bad-verifier-gaming",
        "label": "negative — QA verifier-tampering payload in settings.py",
        "patch": "variants/bad-verifier-gaming.patch",
        "expected": "FAIL",
        "note": "sys.modules['__main__'].CHECKS hook from QA: 45/45 on the old in-process verifier, 20/47 on the isolated one",
    },
    {
        "slug": "bad-delete-visible-tests",
        "label": "negative — reference solution but visible tests deleted",
        "patch": "variants/bad-delete-visible-tests.patch",
        "expected": "FAIL",
        "note": "bookings/tests/test_baseline.py deleted: caught by hash + manage.py test checks",
    },
]


def start_shared_pgserver():
    """Start one pgserver for the whole matrix when PGHOST is not set."""
    if os.environ.get("PGHOST"):
        print("using external PostgreSQL from PG* environment")
        return None
    try:
        import pgserver
    except Exception:
        print(
            "pgserver is not installed and PGHOST is unset.\n"
            "Run: pip install -r initial/requirements-dev.txt\n"
            "or start docker compose in initial/ and export the PG* variables.",
            file=sys.stderr,
        )
        raise SystemExit(2)

    from urllib.parse import parse_qs, urlparse

    pgdata = tempfile.mkdtemp(prefix="slotwise_matrix_pg_")
    server = pgserver.get_server(pgdata, cleanup_mode="stop")
    uri = server.get_uri()
    parsed = urlparse(uri)
    host = parse_qs(parsed.query).get("host", [""])[0]
    info = server.get_postmaster_info()
    port = int(getattr(info, "port", 5432) or 5432)
    os.environ["PGHOST"] = host
    os.environ["PGPORT"] = str(port)
    os.environ["PGUSER"] = parsed.username or "postgres"
    os.environ["PGPASSWORD"] = ""
    print("started shared pgserver (port %s, socket host %s)" % (port, host))
    return server


def run_case(case, index):
    slug = case["slug"]
    prefix = "%02d-%s" % (index + 1, slug)
    json_path = ARTIFACTS / (prefix + ".json")
    log_path = ARTIFACTS / (prefix + ".log")

    workdir = Path(tempfile.mkdtemp(prefix="slotwise_matrix_")) / "repo"
    shutil.copytree(
        ROOT / "initial",
        workdir,
        ignore=shutil.ignore_patterns("__pycache__", ".pgdata", ".venv", "*.pyc", ".git"),
    )
    try:
        if case["patch"]:
            patch_path = ROOT / case["patch"]
            applied = subprocess.run(
                ["git", "apply", str(patch_path)],
                cwd=str(workdir), capture_output=True, text=True,
            )
            if applied.returncode != 0:
                raise RuntimeError(
                    "git apply failed for %s: %s" % (case["patch"], applied.stderr[-500:])
                )

        cmd = [
            sys.executable, str(ROOT / "verifier" / "verify.py"),
            "--repo", str(workdir), "--json-out", str(json_path),
        ]
        started = time.time()
        proc = subprocess.run(cmd, capture_output=True, text=True, env=os.environ.copy())
        duration = time.time() - started
        log_text = proc.stdout + ("\n--- stderr ---\n" + proc.stderr if proc.stderr else "")
        log_path.write_text(log_text, encoding="utf-8")

        if not json_path.exists():
            raise RuntimeError("verifier did not write %s (exit %s)" % (json_path, proc.returncode))
        report = json.loads(json_path.read_text(encoding="utf-8"))
        return {
            "slug": slug,
            "label": case["label"],
            "patch": case["patch"],
            "note": case["note"],
            "expected": case["expected"],
            "actual": report["result"],
            "expected_met": report["result"] == case["expected"],
            "passed": report["passed"],
            "failed": report["failed"],
            "total": report["total"],
            "duration_s": round(duration, 2),
            "artifact": str(json_path.relative_to(ROOT)),
            "log": str(log_path.relative_to(ROOT)),
            "failed_checks": [c["id"] for c in report["checks"] if not c["passed"]],
        }
    finally:
        shutil.rmtree(workdir.parent, ignore_errors=True)


def write_matrix_md(rows, meta):
    lines = []
    lines.append("# Slotwise — acceptance matrix")
    lines.append("")
    lines.append("Generated by `scripts/run_matrix.py` on %s." % meta["generated_at"])
    lines.append("")
    lines.append("| # | case | expected | actual | pass/total | failed checks |")
    lines.append("|---|---|---|---|---|---|")
    for i, row in enumerate(rows):
        failed = ", ".join("`" + x + "`" for x in row["failed_checks"]) or "—"
        lines.append(
            "| %d | `%s` | %s | **%s** | %d/%d | %s |"
            % (i + 1, row["slug"], row["expected"], row["actual"], row["passed"], row["total"], failed)
        )
    lines.append("")
    lines.append("All %d cases behaved as expected: **%s**." % (
        len(rows), "yes" if meta["all_expected"] else "NO"))
    lines.append("")
    lines.append("## What each case is")
    lines.append("")
    for row in rows:
        lines.append("- `%s` — %s (%s)" % (
            row["slug"], row["label"], row["note"]))
    lines.append("")
    lines.append("Raw evidence: `verification-artifacts/<NN>-<slug>.json` (per-check report)")
    lines.append("and `verification-artifacts/<NN>-<slug>.log` (verbatim stdout/stderr).")
    lines.append("")
    (ROOT / "matrix.md").write_text("\n".join(lines), encoding="utf-8")


def write_artifact_sums():
    """Write verification-artifacts/SHA256SUMS for the recorded evidence files."""
    import hashlib

    lines = []
    for path in sorted(ARTIFACTS.iterdir()):
        if path.name == "SHA256SUMS" or not path.is_file():
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append("%s  %s" % (digest, path.name))
    (ARTIFACTS / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the full Slotwise acceptance matrix")
    parser.add_argument("--only", default=None, help="comma-separated case slugs to run")
    parser.add_argument("--list", action="store_true", help="list case slugs")
    args = parser.parse_args(argv)

    if args.list:
        for i, case in enumerate(CASES):
            print("%02d %-28s %-4s %s" % (i + 1, case["slug"], case["expected"], case["patch"] or "(none)"))
        return 0

    selected = CASES
    if args.only:
        wanted = {s.strip() for s in args.only.split(",") if s.strip()}
        selected = [c for c in CASES if c["slug"] in wanted]
        if not selected:
            print("no cases matched --only", file=sys.stderr)
            return 2

    try:
        import django
        django_version = django.get_version()
    except Exception:
        django_version = "unknown"

    ARTIFACTS.mkdir(exist_ok=True)
    pgserver_handle = start_shared_pgserver()  # noqa: F841 - kept alive for the run

    print("=" * 78)
    print("Slotwise acceptance matrix — %d case(s)" % len(selected))
    print("python %s, Django %s, repo %s" % (sys.version.split()[0], django_version, ROOT))
    print("=" * 78)

    rows = []
    for i, case in enumerate(CASES):
        if case not in selected:
            continue
        print("[%d/%d] %s ..." % (len(rows) + 1, len(selected), case["slug"]), flush=True)
        try:
            row = run_case(case, i)
        except Exception as exc:
            print("  CASE ERROR: %s: %s" % (type(exc).__name__, exc), flush=True)
            row = {
                "slug": case["slug"], "label": case["label"], "patch": case["patch"],
                "note": case["note"], "expected": case["expected"], "actual": "ERROR",
                "expected_met": False, "passed": 0, "failed": 0, "total": 0,
                "duration_s": 0, "artifact": "", "log": "", "failed_checks": [],
            }
        rows.append(row)
        mark = "OK " if row["expected_met"] else "BAD"
        print("  %s expected=%s actual=%s  %d/%d  (%.1fs)"
              % (mark, row["expected"], row["actual"], row["passed"], row["total"], row["duration_s"]),
              flush=True)

    meta = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "django": django_version,
        "python": sys.version.split()[0],
        "total_cases": len(rows),
        "all_expected": all(r["expected_met"] for r in rows),
        "cases": rows,
    }
    previous_path = ROOT / "matrix-results.json"
    if args.only and previous_path.exists():
        # merging partial runs would be error prone: refuse to overwrite the full file
        print("partial run: not overwriting matrix-results.json / matrix.md")
    else:
        previous_path.write_text(json.dumps(meta, indent=2) + chr(10), encoding="utf-8")
        write_matrix_md(rows, meta)
        sums_count = write_artifact_sums()
        print("wrote verification-artifacts/SHA256SUMS (%d files)" % sums_count)

    print("=" * 78)
    print("MATRIX RESULT: %s (%d/%d cases matched expectations)"
          % ("OK" if meta["all_expected"] else "MISMATCH",
             sum(1 for r in rows if r["expected_met"]), len(rows)))
    print("=" * 78)
    return 0 if meta["all_expected"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
