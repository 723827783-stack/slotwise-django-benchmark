# Slotwise — Django + PostgreSQL bug-fix benchmark item

**ClawHunt order #18776 · USD 60 · delivered 2026-12-23**

A complete, original, reproducible **“Django + PostgreSQL · bug fix”** task:
a task statement, a runnable buggy starter Django project, a normative API
contract, a reference solution, an independent acceptance verifier, two
alternative correct solutions, six half-fix negative controls, and the
recorded evidence.

| | |
|---|---|
| Stack | Python 3.12.16 · Django 5.2.20 · PostgreSQL 16.2 · psycopg 3.3.10 |
| Type | bug fix in an existing Django app (JSON API + server-rendered pages) |
| Difficulty | medium (one app, ~750 LOC starter; coordinated rules + PostgreSQL concurrency) |
| Starter workspace | [`initial/`](initial/) — standalone Django project, 16 visible tests green |
| Task statement | [`problem.md`](problem.md) |
| Normative contract | [`initial/docs/API.md`](initial/docs/API.md) |
| Reference solution | [`reference/fix.patch`](reference/fix.patch) |
| Verifier | [`verifier/verify.py`](verifier/verify.py) — 45 black-box checks |
| Matrix | [`matrix.md`](matrix.md) · [`matrix-results.json`](matrix-results.json) |
| Evidence | [`TEST_EVIDENCE.md`](TEST_EVIDENCE.md) · [`verification-artifacts/`](verification-artifacts/) |
| Licensing | [`LICENSE`](LICENSE) (MIT) · [`AUTHORIZATION.md`](AUTHORIZATION.md) |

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
satisfy the contract in `initial/docs/API.md` (45 independent checks).

## One-command reproduction

```bash
cd clawhunt-18776
bash scripts/reproduce.sh          # sets up .venv if needed; runs all 10 matrix cases (~45 s)
```

Expected tail: `MATRIX RESULT: OK (10/10 cases matched expectations)`.

Manual equivalent:

```bash
.venv/bin/python verifier/verify.py --repo initial
#   TOTAL 45  PASS 18  FAIL 27  |  RESULT: FAIL   (exit 1)
cp -R initial /tmp/slotwise-fixed
(cd /tmp/slotwise-fixed && git apply "$OLDPWD/reference/fix.patch")
.venv/bin/python verifier/verify.py --repo /tmp/slotwise-fixed
#   TOTAL 45  PASS 45  FAIL 0   |  RESULT: PASS   (exit 0)
.venv/bin/python scripts/run_matrix.py
#   10 cases, all expected outcomes, writes matrix.md / matrix-results.json / verification-artifacts/*
```

If `.venv` is missing: `bash scripts/setup.sh` (creates a venv from
`initial/requirements-dev.txt`: Django 5.2.20, psycopg[binary] 3.3.10,
pgserver 0.1.4).

## Environment and PostgreSQL

Verified on **macOS 27.2.1 arm64** with **Python 3.12.16** (a `~/.local`
CPython 3.12; the system `/usr/bin/python3` is 3.9 and was not used), Django
**5.2.20**, psycopg **3.3.10**, **PostgreSQL 16.2** bundled inside
**pgserver 0.1.4**.

There are two supported PostgreSQL paths:

| path | how | status |
|---|---|---|
| **A. Local, no Docker** (used for all evidence) | `pip install -r initial/requirements-dev.txt`; `eval "$(python initial/scripts/dev_postgres.py --export)"`; the verifier also auto-starts a throwaway pgserver when `PGHOST` is unset | **executed and verified** |
| **B. Docker** | `cd initial && docker compose up -d` (postgres:16-alpine, user/pass/db `slotwise`), then `export PGHOST=127.0.0.1 PGPORT=5432 PGUSER=slotwise PGPASSWORD=slotwise PGDATABASE=slotwise` | file provided; **not executed on the build host because Docker was not installed there** (see “Residual risks”) |

The verifier creates its own database `slotwise_verify` and never touches the
dev database `slotwise`. It talks to the candidate app via Django's test
client (in-process HTTP), so no web server needs to be started for grading.
`python manage.py runserver` works for manual exploration (see
`initial/README.md`).

## Acceptance matrix (recorded 2026-12-23, 10/10 as expected)

| # | case | expected | actual | pass/total | what it shows |
|---|---|---|---|---|---|
| 1 | `initial` | FAIL | **FAIL** | 18/45 | buggy starter: happy paths only |
| 2 | `reference` | PASS | **PASS** | 45/45 | room row lock (`SELECT … FOR UPDATE`) + local-date anchored series |
| 3 | `alt-advisory-lock` | PASS | **PASS** | 45/45 | `pg_advisory_xact_lock` — same contract, different mechanism |
| 4 | `alt-serializable-retry` | PASS | **PASS** | 45/45 | `SERIALIZABLE` isolation + retry on 40001, no explicit locks |
| 5 | `bad-timezone-only` | FAIL | **FAIL** | 21/45 | one-line fix; conflicts, validation, series, races remain |
| 6 | `bad-no-series-atomic` | FAIL | **FAIL** | 42/45 | series row + occurrences committed one by one |
| 7 | `bad-inprocess-lock` | FAIL | **FAIL** | 44/45 | `threading.RLock` only — caught by the 4-process check |
| 8 | `bad-no-cancel-filter` | FAIL | **FAIL** | 43/45 | cancelled bookings still block |
| 9 | `bad-no-reschedule-conflict` | FAIL | **FAIL** | 42/45 | PATCH skips the overlap check |
| 10 | `bad-no-dst` | FAIL | **FAIL** | 44/45 | series repeats in UTC (DST drift) |

Full table with failing check ids: [`matrix.md`](matrix.md). Per-case logs
and JSON reports: [`verification-artifacts/`](verification-artifacts/).
Verbatim commands + outputs: [`TEST_EVIDENCE.md`](TEST_EVIDENCE.md).

## Package map

```
problem.md                      task statement for the solver (symptoms, requirements, judging)
initial/                        STARTER WORKSPACE (buggy, runnable, standalone Django project)
  manage.py  slotwise/  bookings/{models,services,api,pages,urls}.py  templates/
  bookings/tests/test_baseline.py     16 visible happy-path tests (green on starter)
  bookings/management/commands/seed_demo.py   creates atrium / studio / workshop
  docs/API.md                  NORMATIVE behaviour contract
  scripts/dev_postgres.py      pgserver helper (no Docker needed)
  docker-compose.yml           postgres:16-alpine alternative
  requirements.txt, requirements-dev.txt
reference/
  fix.patch                    git-apply-able reference solution (bookings/services.py)
  README.md                    root-cause → fix map
verifier/
  verify.py                    45 black-box acceptance checks (API + UI + concurrency)
  mp_worker.py                 one-shot worker for the 4-OS-process race check
  README.md                    design, env vars, check inventory
variants/
  alt-advisory-lock.patch      correct alternative → PASS 45/45
  alt-serializable-retry.patch correct alternative → PASS 45/45
  bad-*.patch                  6 negative controls → each FAIL on its remaining defect
  README.md
scripts/
  run_matrix.py                applies patches to fresh copies, runs verifier, writes matrix.*
  setup.sh                     creates .venv + installs pinned deps
  reproduce.sh                 one-command full reproduction
verification-artifacts/        10 × (.json report + .log transcript) from the recorded run
matrix.md / matrix-results.json generated matrix summary / its JSON source
TEST_EVIDENCE.md               environment, commands, outputs, negative-control excerpts
LICENSE                        MIT
AUTHORIZATION.md               provenance, synthetic-data statement, licensing, AI train/eval grant
source-manifest.json           sha256 manifest of authored files
verify_sources.py              recomputes the manifest + secret/PII scan
```

## Verifier design (short)

* **Black-box**: only the documented HTTP surface (Django test client) — it
  never imports `bookings.services` and never reads the candidate's tests.
* **45 checks** in 7 groups: api 8, ui 6, validation 8, conflict 7,
  reschedule 6, series 5, concurrency 5.
* **Deterministic races**: a temporary PostgreSQL `BEFORE INSERT/UPDATE`
  trigger sleeps 0.5 s inside the write, so every racing request gets through
  its Python-side conflict check before the first writer commits. Threads use
  a `threading.Barrier`; the multi-process check starts 4 separate Python
  processes (ready/go file barrier) to defeat in-process-only mutexes.
* **Implementation-agnostic**: three different mechanisms pass 45/45;
  any other correct implementation of `docs/API.md` passes too.
* **Date-robust**: dates are relative to “today”; the DST check finds the next
  Europe/Berlin spring-forward Sunday dynamically.
* The only DB-level assumption is the documented starter table name
  `bookings_booking` (used for the sleep triggers) — stated in
  `docs/API.md` §6 (“change boundaries”).

See [`verifier/README.md`](verifier/README.md) for details.

## Provenance and licensing

* **Original work** created from scratch for ClawHunt #18776: no third-party
  benchmark data, code, tests or text was copied. No real data, credentials
  or personal information: synthetic rooms and `@example.test` addresses only.
* Released under the **MIT License** ([LICENSE](LICENSE)).
* [AUTHORIZATION.md](AUTHORIZATION.md) contains the explicit grant to the
  buyer, **including use for AI model training, fine-tuning, evaluation and
  benchmarking, and the right to modify and redistribute derivatives**.
* Runtime dependencies (Django BSD-3-Clause, psycopg LGPL-3.0, pgserver
  Apache-2.0, PostgreSQL License) are installed from package indexes /
  container images and are not vendored in this package.

## Residual risks / known limitations

1. **Docker path not executed** on the build host (no Docker available). The
   `postgres:16-alpine` compose file is standard and the verifier reads the
   usual `PG*` variables; the local pgserver path is the one verified end to
   end. If Docker is used, the admin database must be `postgres` (default in
   the official image; override with `VERIFIER_ADMIN_DB`).
2. **In-process test client**: the verifier drives views via Django's test
   client rather than a real TCP server; URL routing, middleware, templates
   and the DB are the real ones. Django's test client does not enforce CSRF
   by default, so the form checks do not test CSRF rejection (templates
   still emit `{% csrf_token %}`). `runserver` works for manual checks.
3. **Starter module/table names are assumed** (`slotwise.settings`, app
   `bookings`, table `bookings_booking`). This is stated as a change boundary
   in `docs/API.md` §6; a solver who renames the project package would fail
   to boot the verifier.
4. **Concurrency checks rely on the temporary sleep triggers**; they were
   stable across repeated runs here (serializable-retry concurrency subset
   re-run 3× → 5/5 each time; full matrix run → 10/10). On an extremely
   loaded machine the fixed sleep window could be tight for threaded checks,
   though the multi-process check waits for readiness explicitly.
5. **Only macOS arm64 was exercised.** pgserver ships wheels for common
   platforms; Linux/Windows users should use Docker Postgres.
6. Timezone choice **Europe/Berlin** is fixed by contract; running the
   verifier in a year with different DST dates is handled dynamically.
7. Not an exhaustive proof that *every* wrong implementation fails — the
   six negative controls target each defect family and each fails on the
   corresponding hidden checks.

## Status

All deliverables requested for ClawHunt #18776 are in this directory:
task statement (problem.md), initial workspace, reference solution,
independent verifier, source/licence/authorization, run scripts, Postgres
bootstrap (docker + local), and recorded test evidence. Ready for buyer
review.
