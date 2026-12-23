# Build report — ClawHunt #18776 (Slotwise)

**Path:** `/Users/baobao/Documents/deepseek-harness/default-workspace/money-shift-2026-12-16/clawhunt-18776/`
**Status:** COMPLETE — all deliverables present, 10/10 matrix cases behaved as expected, source manifest validated.
**Built:** 2026-12-23 ~21:19–21:36 Asia/Shanghai (≈17 min active build).

## What it is

An original **“Django + PostgreSQL · bug fix”** task, **Slotwise** — a room-booking
service for a community makerspace (3 rooms, 08:00–22:00 Europe/Berlin, JSON API +
server-rendered day view / booking form, weekly recurring series).

The starter (16 visible happy-path tests, all green) contains coordinated defects:
venue-timezone conversion (form, offset-less API timestamps), series DST drift,
incomplete overlap detection, cancelled bookings still blocking, reschedule without
conflict checks, five missing window-validation rules, non-atomic series creation,
and double-booking under concurrency from threads **and separate OS processes**.

The solver must satisfy a normative contract (`initial/docs/API.md`); grading is a
black-box 45-check verifier (7 groups: api 8, ui 6, validation 8, conflict 7,
reschedule 6, series 5, concurrency 5).

## Delivered

| path | content |
|---|---|
| `problem.md` | task statement (incident report → requirements → judging → run instructions) |
| `initial/` | runnable buggy Django 5.2 + PostgreSQL 16 starter (app, templates, docs/API.md, seed_demo, 16 tests, docker-compose, dev_postgres helper) |
| `reference/fix.patch` + README | reference solution: one file, row-lock + local-date series |
| `verifier/verify.py` + `mp_worker.py` + README | 45 black-box checks, deterministic sleep-trigger races, 4-process check |
| `variants/` | 2 correct alternatives (advisory lock; SERIALIZABLE+retry) + 6 negative controls, all patches |
| `scripts/` | `run_matrix.py`, `setup.sh`, `reproduce.sh` |
| `verification-artifacts/` | 10 × JSON report + full log transcript |
| `matrix.md`, `matrix-results.json` | generated acceptance matrix |
| `TEST_EVIDENCE.md` | commands + outputs + excerpts |
| `README.md`, `LICENSE` (MIT), `AUTHORIZATION.md` | buyer-facing overview / provenance + AI train-eval authorization |
| `source-manifest.json` + `verify_sources.py` | sha256 manifest + secret/PII scan (85 files, 0 findings) |

## Verified results (recorded)

| case | expected | actual | pass/total |
|---|---|---|---|
| initial (buggy starter) | FAIL | FAIL | 18/45 |
| reference (room row lock) | PASS | PASS | 45/45 |
| alt-advisory-lock | PASS | PASS | 45/45 |
| alt-serializable-retry | PASS | PASS | 45/45 |
| bad-timezone-only | FAIL | FAIL | 21/45 |
| bad-no-series-atomic | FAIL | FAIL | 42/45 |
| bad-inprocess-lock | FAIL | FAIL | 44/45 (caught by 4-process check) |
| bad-no-cancel-filter | FAIL | FAIL | 43/45 |
| bad-no-reschedule-conflict | FAIL | FAIL | 42/45 |
| bad-no-dst | FAIL | FAIL | 44/45 |

Environment: macOS arm64, Python 3.12.16, Django 5.2.20, psycopg 3.3.10,
PostgreSQL 16.2 via bundled `pgserver 0.1.4`. **Docker is not installed on this
host**, so the `docker-compose.yml` path is provided but not executed (flagged as
residual risk in README + TEST_EVIDENCE). Local pgserver path is fully verified.

## How the lead can spot-check (≈1 min)

```bash
cd /Users/baobao/Documents/deepseek-harness/default-workspace/money-shift-2026-12-16/clawhunt-18776
bash scripts/reproduce.sh        # ~45 s → "MATRIX RESULT: OK (10/10 cases matched expectations)"
.venv/bin/python verify_sources.py   # manifest + scans → RESULT: OK
```

`.venv` (100 MB) is a local build artefact; it is excluded from the manifest and
from the hash list. Delete it before archiving if size matters — `scripts/setup.sh`
recreates it. `.scratch` and `initial/.pgdata` were removed.

## Relationship to #19464

New design throughout: different domain (room bookings vs refund approvals),
different data model, different defect families (timezone/DST, validation
boundaries, page/API parity, series atomicity/occurrence generation, multi-process
race) and a new verifier. Only generic packaging conventions follow the earlier
successful item (folder layout, report/evidence shape, pgserver helper idea).
No problem text, code, schema, test or data from #19464 is reused.

## Risks / notes

* Docker path unexecuted (no Docker on host); pgserver path verified.
* Verifier relies on starter module/table names (`slotwise.settings`,
  `bookings_booking`), stated as a change boundary in `docs/API.md` §6.
* CSRF is not enforced by Django's test client (form checks don't test CSRF
  rejection; templates still emit tokens).
* 3 distinct correct mechanisms pass; 6 negatives fail — not an exhaustive proof
  for every conceivable wrong implementation.
* Everything else is green: manifest 85 files, secret scan 0, non-example emails 0.
