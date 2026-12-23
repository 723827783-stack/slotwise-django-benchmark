#!/usr/bin/env python3
"""Recompute the Slotwise source manifest and run a small secret / data scan.

Usage:
    python verify_sources.py --write    # (re)generate source-manifest.json
    python verify_sources.py            # validate hashes + scan + print summary

The manifest covers the authored files of the package (task statement, starter
workspace, docs, verifier, variants, scripts, evidence).  Generated evidence
(`verification-artifacts/`, `matrix.md`, `matrix-results.json`, this manifest
itself) and local environment artefacts (`.venv`, `.scratch`, `.pgdata`,
`__pycache__`) are excluded; they are reproducible with `scripts/run_matrix.py`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "source-manifest.json"

AUTHOR = "空青 (DSH)"
FILE_LICENSE = "MIT"
FILE_ORIGIN = "original-authored-for-clawhunt-18776"

EXCLUDED_DIR_PARTS = {
    ".venv", ".scratch", ".pgdata", "__pycache__", ".git", "verification-artifacts",
}
EXCLUDED_REL = {"source-manifest.json", "matrix.md", "matrix-results.json"}


def _excluded(rel: str) -> bool:
    parts = rel.split("/")
    if any(part in EXCLUDED_DIR_PARTS or part.startswith(".venv") for part in parts):
        return True
    return rel in EXCLUDED_REL


def iter_files():
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT).as_posix()
        if _excluded(rel) or path.suffix == ".pyc":
            continue
        yield path, rel


def role_for(rel: str) -> str:
    if rel == "problem.md":
        return "task-statement"
    if rel in ("README.md", "TEST_EVIDENCE.md"):
        return "docs"
    if rel in ("LICENSE", "AUTHORIZATION.md"):
        return "legal"
    if rel == "verify_sources.py":
        return "tooling"
    if rel.startswith("initial/"):
        return "starter-workspace"
    if rel.startswith("reference/"):
        return "reference-solution"
    if rel.startswith("verifier/"):
        return "acceptance-verifier"
    if rel.startswith("variants/"):
        return "alternate-or-negative-variant"
    if rel.startswith("scripts/"):
        return "tooling"
    return "docs"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


SECRET_PATTERNS = [
    (r"AKIA[0-9A-Z]{16}", "AWS access key id"),
    (r"github_pat_[A-Za-z0-9_]{30,}", "GitHub fine-grained token"),
    (r"ghp_[A-Za-z0-9]{30,}", "GitHub token"),
    (r"xox[baprs]-[A-Za-z0-9-]{10,}", "Slack token"),
    (r"sk-[A-Za-z0-9_-]{20,}", "API secret key"),
    (r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----", "private key"),
]

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
ALLOWED_EMAIL_SUFFIXES = ("@example.test", "@example.com", "@example.org")


def build_manifest():
    files = []
    total = 0
    for path, rel in iter_files():
        size = path.stat().st_size
        files.append({
            "path": rel,
            "sha256": sha256(path),
            "size": size,
            "role": role_for(rel),
            "origin": FILE_ORIGIN,
            "license": FILE_LICENSE,
            "author": AUTHOR,
        })
        total += size
    return {
        "schema": "slotwise-source-manifest/1",
        "project": "clawhunt-18776-slotwise",
        "problem": "ClawHunt #18776 — Django + PostgreSQL room-booking bug fix",
        "origin": "original-synthetic",
        "license": "MIT",
        "license_file": "LICENSE",
        "copyright": "Copyright (c) 2026 空青 (DSH)",
        "author": AUTHOR,
        "contact": "ClawHunt #18776 order conversation thread; DSH workspace owner 空青 (DSH)",
        "ai_assistance": (
            "Drafted with a DeepSeek Harness coding agent (django-task-builder) under "
            "the direction and review of 空青 (DSH); see AUTHORIZATION.md section 6."
        ),
        "prior_item_19464": (
            "Only generic packaging conventions were reused from our earlier ClawHunt "
            "#19464 item; no problem text, code, data model, schema, tests or prose "
            "were reused."
        ),
        "provenance": (
            "All source code, documentation, tests and synthetic data in this package "
            "were written from scratch for ClawHunt #18776. No third-party code, data "
            "or benchmark content was copied or vendored. No real production data, "
            "personal data, credentials or private information is included. Released "
            "under the MIT License; buyer grant (including AI training/evaluation) "
            "is in AUTHORIZATION.md."
        ),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "file_count": len(files),
        "total_bytes": total,
        "files": files,
    }


def scan():
    secret_hits = []
    email_hits = []
    scanned = 0
    for path, rel in iter_files():
        if path.suffix.lower() not in (".py", ".md", ".txt", ".yml", ".yaml", ".cfg", ".toml", ".json", ".sh", "") and path.name not in (".gitignore", ".env.example"):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        scanned += 1
        for pattern, label in SECRET_PATTERNS:
            if re.search(pattern, text):
                secret_hits.append((rel, label))
        for match in EMAIL_RE.findall(text):
            if not match.lower().endswith(ALLOWED_EMAIL_SUFFIXES):
                email_hits.append((rel, match))
    return scanned, secret_hits, email_hits


def validate():
    if not MANIFEST.exists():
        print("source-manifest.json is missing; run: python verify_sources.py --write")
        return 1
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    listed = {entry["path"]: entry for entry in manifest.get("files", [])}
    current = build_manifest()
    current_by_path = {entry["path"]: entry for entry in current["files"]}

    missing = sorted(set(listed) - set(current_by_path))
    extra = sorted(set(current_by_path) - set(listed))
    changed = sorted(
        path for path in set(listed) & set(current_by_path)
        if listed[path]["sha256"] != current_by_path[path]["sha256"]
    )

    scanned, secret_hits, email_hits = scan()

    print("manifest files: %d (listed %d, current %d)" % (len(current["files"]), len(listed), len(current["files"])))
    print("  missing: %d  extra: %d  changed: %d" % (len(missing), len(extra), len(changed)))
    for path in missing[:10]:
        print("   missing:", path)
    for path in extra[:10]:
        print("   extra:  ", path)
    for path in changed[:10]:
        print("   changed:", path)
    print("secret scan: %d text files scanned, %d findings" % (scanned, len(secret_hits)))
    for rel, label in secret_hits[:10]:
        print("   secret:", rel, "->", label)
    print("non-example email scan: %d findings" % len(email_hits))
    for rel, value in email_hits[:10]:
        print("   email:", rel, "->", value)

    ok = not (missing or extra or changed or secret_hits or email_hits)
    if ok:
        print("RESULT: OK — source-manifest.json matches; no secrets, no non-synthetic emails")
    else:
        print("RESULT: FAIL — fix the differences above (or re-run --write after intentional edits)")
    return 0 if ok else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description="Slotwise source manifest + scan")
    parser.add_argument("--write", action="store_true", help="(re)generate source-manifest.json")
    args = parser.parse_args(argv)

    if args.write:
        manifest = build_manifest()
        MANIFEST.write_text(json.dumps(manifest, indent=2) + chr(10), encoding="utf-8")
        print("wrote %s: %d files, %d bytes" % (MANIFEST.name, manifest["file_count"], manifest["total_bytes"]))
        return 0
    return validate()


if __name__ == "__main__":
    raise SystemExit(main())
