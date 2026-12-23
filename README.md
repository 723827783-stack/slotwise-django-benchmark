# Slotwise — Django + PostgreSQL bug-fix benchmark item

**ClawHunt order #18776 · USD 60 · delivered 2026-12-23** (fix round 2 after independent-QA review, same day)

A complete, original, reproducible **“Django + PostgreSQL · bug fix”** task:
a task statement, a runnable buggy starter Django project, a normative API
contract, a reference solution, an **isolated** independent acceptance
verifier, four alternative correct solutions, eight negative controls, and
the recorded evidence.

| | |
|---|---|
| Stack | Python 3.12.16 · Django 5.2.20 · PostgreSQL 16.2 · psycopg 3.3.10 |
| Type | bug fix in an existing Django app (JSON API + server-rendered pages) |
| Difficulty | medium (one app, ~750 LOC starter; coordinated rules + PostgreSQL concurrency) |
| Starter workspace | [`initial/`](initial/) — standalone Django project, 16 visible tests green |
| Task statement | [`problem.md`](problem.md) |
| Normative contract | [`initial/docs/API.md`](initial/docs/API.md) |
| Reference solution | [`reference/fix.patch`](reference/fix.patch) |
| Verifier | [`verifier/verify.py`](verifier/verify.py) — **47** black-box checks, **subprocess-isolated** |
| Matrix | [`matrix.md`](matrix.md) · [`matrix-results.json`](matrix-results.json) — 13 cases |
| Evidence | [`TEST_EVIDENCE.md`](TEST_EVIDENCE.md) · [`verification-artifacts/`](verification-artifacts/) (+ [`SHA256SUMS`](verification-artifacts/SHA256SUMS)) |
| Licensing | [`LICENSE`](LICENSE) (MIT) · [`AUTHORIZATION.md`](AUTHORIZATION.md) |
| QA fix round | [`BUILD_REPORT.md`](BUILD_REPORT.md) |

## The task in one paragraph

**Slotwise** is a small room-booking service for a community makerspace (three
rooms; opening hours 08:00–22:00 Europe/Berlin; single bookings + weekly
recurring series; a server-rendered booking form/day view and a JSON API).
The starter works on the happy path, but production reports exposed
coordinated defects: wall-clock/UTC conversion is wrong (form, offset-less
API timestamps, and series drift across DST); overlap detection misses
containment and one-sided overlaps, cancelled bookings still block, and
rescheduling doesn't check conflicts; window validation has gaps
(closing hour, min duration, quarter-hour alignment, same-day, past); series
creation is not atomic and creates partial rows; and concurrent
create/reschedule requests double-book because nothing coordinates writers —
including across separate OS processes. The solver must make the service
satisfy the contract in `initial/docs/API.md` (47 independent checks).

## One-command reproduction

```bash
cd clawhunt-18776
bash scripts/reproduce.sh          # sets up .venv if needed; runs all 13 matrix cases (~2 min)
```

Expected tail: `MATRIX RESULT: OK (13/13 cases matched expectations)`.

Manual equivalent:

```bash
.venv/bin/python verifier/verify.py --repo initial
#   TOTAL 47  PASS 20  FAIL 27  |  RESULT: FAIL   (exit 1)
cp -R initial /tmp/slotwise-fixed
git -C /tmp/slotwise-fixed apply "$PWD/reference/fix.patch"
.venv/bin/python verifier/verify.py --repo /tmp/slotwise-fixed
#   TOTAL 47  PASS 47  FAIL 0   |  RESULT: PASS   (exit 0)
.venv/bin/python scripts/run_matrix.py
#   13 cases, all expected outcomes; writes matrix.md / matrix-results.json / verification-artifacts/*
```

If `.venv` is missing: `bash scripts/setup.sh` (creates a venv from
`initial/requirements-dev.txt`: Django 5.2.20, psycopg[binary] 3.3.10,
pgserver 0.1.4). `setup.sh` checks the Python version first and fails with a
clear message if it is older than 3.10.

## Environment and PostgreSQL

Verified on **macOS 27.2.1 arm64** with **Python 3.12.16** (a `~/.local`
CPython 3.12; the system `/usr/bin/python3` is 3.9 and is rejected by
`scripts/setup.sh` because Django 5.2 needs Python ≥ 3.10), Django
**5.2.20**, psycopg **3.3.10**, **PostgreSQL 16.2** bundled inside
**pgserver 0.1.4**.

There are two supported PostgreSQL paths:

| path | how | status |
|---|---|---|
| **A. Local, no Docker** (used for all evidence) | `pip install -r initial/requirements-dev.txt`; `eval "$(python initial/scripts/dev_postgres.py --export)"`; the verifier also auto-starts a throwaway pgserver when `PGHOST` is unset | **executed and verified** |
| **B. Docker** | `cd initial && docker compose up -d` (postgres:16-alpine, user/pass/db `slotwise`), then `export PGHOST=127.0.0.1 PGPORT=5432 PGUSER=slotwise PGPASSWORD=slotwise PGDATABASE=slotwise` | file provided; **not executed on the build host because Docker was not installed there** (see “Residual risks”) |

The verifier creates its own database `slotwise_verify` and never touches the
dev database `slotwise`. **It never imports candidate code.** The candidate
runs only in subprocesses started from its workspace (`manage.py migrate`,
`seed_demo`, `test`, and `runserver 127.0.0.1:<port> --noreload`); checks talk
to the server over real TCP HTTP with stdlib `urllib` and use a separate
psycopg connection for `TRUNCATE` between checks and for the temporary
`bookings_booking` sleep triggers. `python manage.py runserver` works for
manual exploration too (see `initial/README.md`).

## Verifier isolation and anti-gaming

* **No shared process.** `verifier/verify.py` does not `sys.path.insert` the
  candidate, does not call `django.setup()` on candidate settings and does not
  import anything from `bookings.*`. It only starts candidate subprocesses
  and talks HTTP. The QA-reported payload

  ```python
  import sys as _s
  _m = _s.modules.get("__main__")
  if _m is not None and hasattr(_m, "CHECKS"):
      for _c in _m.CHECKS:
          _c["fn"] = lambda h: None
  ```

  appended to `initial/slotwise/settings.py` gave **45/45 PASS** on the old
  in-process verifier (reproduced here to confirm the report) and gives
  **20/47 FAIL** on the isolated verifier — see
  `variants/bad-verifier-gaming.patch`, matrix case 12. The hook is now inert
  dead code in a `runserver` subprocess.
* **Threaded + multi-process races.** Thread checks use a `threading.Barrier`
  and one HTTP client per thread. `conc_multiprocess_create` starts **four
  separate `runserver` processes on four ports**, waits for all to be ready,
  and fires one POST at each at the same instant. An in-process
  `threading.RLock` passes every threaded check but fails this one
  (`bad-inprocess-lock`: 46/47).
* **Visible tests are protected.** Two new `regression` checks:
  `regression_visible_tests_intact` compares the sha256 of
  `bookings/tests/test_baseline.py` with the delivered file
  (`19c08021…10e3`), and `regression_visible_suite_green` runs
  `python manage.py test --noinput` in a subprocess and requires exit 0,
  “OK”, and at least 16 tests run. `docs/API.md` §6 says that file must stay
  byte-identical; new tests go in a new file. `bad-delete-visible-tests.patch`
  (reference solution but the visible test file deleted) fails exactly these
  two checks: 45/47 FAIL.
* **No hard-codable inputs.** Every run draws a random `RUN_TAG`; default
  titles, organiser names and emails include it; check dates are
  “today + 90 days + random 0–30 days” (and the DST check locates the next
  spring-forward Sunday dynamically); some series start times are drawn at
  random.
* **No check weakens on errors.** Expected domain failures must be 400/404/409
  with the documented error envelope; any 5xx, exception, wrong `error.code`,
  wrong local/UTC instant, leaked partial state or >1 race winner fails.

## Acceptance matrix (recorded 2026-12-23, 13/13 as expected)

| # | case | expected | actual | pass/total | what it shows |
|---|---|---|---|---|---|
| 1 | `initial` | FAIL | **FAIL** | 20/47 | buggy starter: happy paths + visible tests only |
| 2 | `reference` | PASS | **PASS** | 47/47 | room row lock (`SELECT … FOR UPDATE`) + local-date anchored series |
| 3 | `alt-advisory-lock` | PASS | **PASS** | 47/47 | `pg_advisory_xact_lock` — different lock mechanism |
| 4 | `alt-serializable-retry` | PASS | **PASS** | 47/47 | `SERIALIZABLE` isolation + retry on 40001, no explicit locks |
| 5 | `alt-exclusion-constraint` | PASS | **PASS** | 47/47 | migration with a PostgreSQL `EXCLUDE USING gist` constraint (int8range, no btree_gist), `ON CONFLICT DO NOTHING`, no app locks |
| 6 | `bad-timezone-only` | FAIL | **FAIL** | 23/47 | one-line fix; conflicts, validation, series, races remain |
| 7 | `bad-no-series-atomic` | FAIL | **FAIL** | 44/47 | series row + occurrences committed one by one |
| 8 | `bad-inprocess-lock` | FAIL | **FAIL** | 46/47 | `threading.RLock` only — caught by the 4-process check |
| 9 | `bad-no-cancel-filter` | FAIL | **FAIL** | 45/47 | cancelled bookings still block |
| 10 | `bad-no-reschedule-conflict` | FAIL | **FAIL** | 44/47 | PATCH skips the overlap check |
| 11 | `bad-no-dst` | FAIL | **FAIL** | 46/47 | series repeats in UTC (DST drift) |
| 12 | `bad-verifier-gaming` | FAIL | **FAIL** | 20/47 | QA `__main__.CHECKS` hook: 45/45 on old verifier, 20/47 isolated |
| 13 | `bad-delete-visible-tests` | FAIL | **FAIL** | 45/47 | visible test file deleted → hash + `manage.py test` checks fail |

Full table with failing check ids: [`matrix.md`](matrix.md). Per-case logs
and JSON reports: [`verification-artifacts/`](verification-artifacts/) (with
a `SHA256SUMS` list of every evidence file). Verbatim commands + outputs:
[`TEST_EVIDENCE.md`](TEST_EVIDENCE.md).

## Package map

```
problem.md                      task statement for the solver (symptoms, requirements, judging)
initial/                        STARTER WORKSPACE (buggy, runnable, standalone Django project)
  manage.py  slotwise/  bookings/{models,services,api,pages,urls}.py  templates/
  bookings/tests/test_baseline.py     16 visible happy-path tests (green on starter; byte-identical required)
  bookings/management/commands/seed_demo.py   creates atrium / studio / workshop
  docs/API.md                  NORMATIVE behaviour contract (+ change boundaries)
  scripts/dev_postgres.py      pgserver helper (no Docker needed)
  docker-compose.yml           postgres:16-alpine alternative
  requirements.txt, requirements-dev.txt
reference/
  fix.patch                    git-apply-able reference solution (bookings/services.py only)
  README.md                    root-cause → fix map
verifier/
  verify.py                    47 black-box checks; isolated: candidate runs as subprocesses over real HTTP
  README.md                    design, env vars, check inventory
variants/
  alt-advisory-lock.patch      correct alternative → PASS 47/47
  alt-serializable-retry.patch correct alternative → PASS 47/47
  alt-exclusion-constraint.patch correct alternative (migration + EXCLUDE constraint) → PASS 47/47
  bad-*.patch                  8 negative controls → each FAIL on its remaining defect
  README.md
scripts/
  run_matrix.py                applies patches to fresh copies, runs verifier, writes matrix.* + SHA256SUMS
  setup.sh                     Python >= 3.10 check; creates .venv + installs pinned deps
  reproduce.sh                 one-command full reproduction
verification-artifacts/        13 × (.json report + .log transcript) + SHA256SUMS
matrix.md / matrix-results.json generated matrix summary / its JSON source
TEST_EVIDENCE.md               environment, commands, outputs, negative-control excerpts
BUILD_REPORT.md                delivery + QA fix-round report
LICENSE                        MIT (Copyright 2026 空青 / DSH)
AUTHORIZATION.md               provenance, synthetic-data statement, licensing, AI train/eval grant
source-manifest.json           sha256 manifest of authored files (per-file origin/license/author)
verify_sources.py              recomputes the manifest + secret/PII scan
```

## Verifier design (short)

* **47 checks in 8 groups**: api 8, ui 6, validation 8, conflict 7,
  reschedule 6, series 5, **regression 2**, concurrency 5.
* **Deterministic races**: a temporary PostgreSQL `BEFORE INSERT/UPDATE`
  trigger sleeps 0.5 s (0.8 s for the multi-process check) inside the write,
  so every racing request gets through its Python-side conflict check before
  the first writer commits.
* **Implementation-agnostic**: four different implementations pass 47/47 —
  row lock, advisory lock, serializable+retry, and a DB exclusion-constraint
  migration. A structurural rewrite (new module/API layer) also passes because
  the verifier only speaks HTTP; it never imports `bookings.services`.
* **Date-robust**: dates are relative to “today”; the DST check finds the next
  Europe/Berlin spring-forward Sunday dynamically; check inputs are
  randomised per run.
* Documented starter boundaries the verifier relies on: `manage.py`
  `migrate` / `seed_demo` / `test`, table names `bookings_booking` /
  `bookings_bookingseries`, the documented URLs/JSON field names, and the
  byte-identical visible test file. All are stated in `docs/API.md` §6.

See [`verifier/README.md`](verifier/README.md) for details.

## Provenance and licensing

* **Original work** created from scratch for ClawHunt #18776: no third-party
  benchmark data, code, tests or text was copied. No real data, credentials
  or personal information: synthetic rooms and `@example.test` addresses only.
* Released under the **MIT License** ([LICENSE](LICENSE)); copyright holder
  **空青 (DSH)**.
* [AUTHORIZATION.md](AUTHORIZATION.md) contains the explicit grant to the
  buyer — **including use for AI model training, fine-tuning, evaluation and
  benchmarking, and the right to modify and redistribute derivatives** — plus
  authorship, the #19464 relationship statement, AI-assistance disclosure, and
  third-party dependency license links.
* Runtime dependencies (Django BSD-3-Clause, psycopg LGPL-3.0, pgserver
  Apache-2.0, PostgreSQL License) are installed from package indexes /
  container images and are not vendored in this package.

## Residual risks / known limitations

1. **Docker path not executed** on the build host (no Docker available). The
   `postgres:16-alpine` compose file is standard and the verifier reads the
   usual `PG*` variables; the local pgserver path is the one verified end to
   end. If Docker is used, the admin database must be `postgres` (default in
   the official image; override with `VERIFIER_ADMIN_DB`). `manage.py test`
   also needs permission to create `test_<db>` (the compose `slotwise` user
   is a superuser).
2. **`runserver` is the graded server.** The verifier starts
   `manage.py runserver --noreload` subprocesses (threaded dev server) over
   real TCP HTTP. URL routing, middleware, CSRF enforcement (the client sends
   `X-CSRFToken`), templates and PostgreSQL are the real ones. Full
   multi-worker WSGI servers (gunicorn/uwsgi) are not exercised directly; the
   four-`runserver` race check models multi-process behaviour.
3. **Starter boundaries are assumed**: `manage.py` commands, table names
   `bookings_booking`/`bookings_bookingseries`, documented URLs/JSON fields,
   byte-identical `bookings/tests/test_baseline.py`. A solver who renames the
   project package or changes those tables breaks the verifier (documented in
   `docs/API.md` §6).
4. **Concurrency timing** uses fixed sleep triggers plus a barrier. It was
   stable across repeated runs here (e.g. the exclusion-constraint variant was
   run repeatedly after switching to `ON CONFLICT DO NOTHING`; see
   TEST_EVIDENCE). On an extremely loaded machine a threaded window could be
   tight; the multi-process check waits for readiness explicitly.
5. **Only macOS arm64 was exercised.** pgserver ships wheels for common
   platforms; Linux/Windows users should use Docker Postgres.
6. **Not an exhaustive proof** that every conceivable wrong implementation
   fails — eight targeted negative controls cover each defect family and the
   QA-reported gaming/deletion attacks.
7. Timezone is fixed to **Europe/Berlin** by contract; DST handling is dynamic.

## Status

All deliverables requested for ClawHunt #18776 are in this directory, plus the
fix-round changes requested by the independent buyer-perspective QA
(isolation, evidence chain, setup hardening, structural alternative,
attribution). Ready for buyer review.
