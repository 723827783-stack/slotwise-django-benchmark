# TEST_EVIDENCE — Slotwise (ClawHunt #18776)

Recorded 2026-12-23 (Asia/Shanghai) on the build host. Every command below was
executed; outputs are pasted from the captured logs in
`verification-artifacts/` (full stdout+stderr per case) and from the matrix
run. Machine-readable results: `verification-artifacts/*.json`,
`matrix-results.json`, `matrix.md`.

## 0. Host and toolchain

```text
$ uname -srm; sw_vers -productVersion
Darwin 27.2.0 arm64
27.2.1

$ .venv/bin/python --version
Python 3.12.16

$ .venv/bin/pip list | grep -Ei '^(Django|psycopg|psycopg-binary|pgserver|asgiref|sqlparse) '
asgiref           3.14.0
Django            5.2.20
pgserver          0.1.4
psycopg           3.3.10
psycopg-binary    3.3.10
sqlparse          0.6.1

$ which docker || echo 'docker: not installed on build host'
docker: not installed on build host
```

PostgreSQL is the **PostgreSQL 16.2** server bundled by `pgserver 0.1.4`
(pgserver was started on a unix socket; no system PostgreSQL, no Docker on
this host). The verifier started it automatically because `PGHOST` was unset:

```text
[verifier] PGHOST unset: started bundled pgserver (port 5432)
```

The `docker-compose.yml` path (postgres:16-alpine) was written but **could
not be executed here** — see “Residual risks” in README.md.

## 1. Fresh environment

```bash
/Users/baobao/.local/bin/python3.12 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q 'Django==5.2.20' 'psycopg[binary]==3.3.10' 'pgserver==0.1.4'
# later re-run through the delivered helper:
bash scripts/setup.sh
# venv ready: Python 3.12.16 / Django 5.2.20 / pgserver ok
```

Visible starter tests (happy path) on `initial/` — all green, as documented:

```text
$ cd initial && eval "$(../.venv/bin/python scripts/dev_postgres.py --export)"
$ ../.venv/bin/python manage.py test
Ran 16 tests in 0.061s
OK
```

## 2. Baseline: initial workspace must FAIL

```bash
.venv/bin/python verifier/verify.py --repo initial --json-out verification-artifacts/01-initial.json
```

```text
python 3.12.16, Django 5.2.20
checks: 45
...
TOTAL 45  PASS 18  FAIL 27  |  RESULT: FAIL  (4.0s)
```

exit code **1**. 27 failing checks (see `verification-artifacts/01-initial.log`
and `01-initial.json`); the 18 passing ones are the happy-path regressions
(health/rooms/create/list, day view, boundaries, adjacency, cancel
idempotency, reschedule happy path, ...). A sample of failure messages:

```text
FAIL api_naive_local_time    offset-less timestamp must mean Europe/Berlin wall clock: got '2027-03-23T18:00:00Z', expected 2027-03-23T17:00:00Z
FAIL ui_form_creates_local  form wall-clock 18:00 should be stored as 2027-03-23T17:00:00Z, got '2027-03-23T18:00:00Z'
FAIL val_opening_end        end after closing: expected HTTP 400, got 201
FAIL conf_partial_left      new booking starts before and overlaps the base: expected HTTP 409, got 201
FAIL conf_contained         new booking contains an existing short booking: expected HTTP 409, got 201
FAIL resched_conflict       reschedule onto another booking: expected HTTP 409, got 200
FAIL series_dst_wallclock   occurrence 0 (2027-03-19) must keep the 18:00 local wall-clock start, got 2027-03-19 19:00 CET
FAIL series_atomic_conflict failed series must not leave bookings behind (1 -> 3)
FAIL conc_create_storm       5 concurrent identical creates: expected exactly one success, got statuses [201, 201, 201, 201, 201]
FAIL conc_multiprocess_create 4 separate-process concurrent creates: expected exactly one success, got statuses [201, 201, 201, 201]
```

## 3. Reference solution must PASS

```bash
cp -R initial /tmp/slotwise-fixed
git -C /tmp/slotwise-fixed apply "$PWD/reference/fix.patch"
.venv/bin/python verifier/verify.py --repo /tmp/slotwise-fixed --json-out /tmp/02-reference.json
```

```text
TOTAL 45  PASS 45  FAIL 0  |  RESULT: PASS  (3.9s)
```

exit code **0**. The reference patch is one file (`bookings/services.py`,
11 KB): venue-timezone conversion, complete window validation, SQL overlap
predicate on non-cancelled bookings, reschedule conflict check + self
exclusion + cancelled terminal, atomic series with local-date anchored
occurrences, and `SELECT … FOR UPDATE` on the room row for create /
reschedule / series.

## 4. Full matrix — 10 cases, all expected (last run via `bash scripts/reproduce.sh`)

```bash
bash scripts/reproduce.sh
# == .venv/bin/python scripts/run_matrix.py
```

```text
started shared pgserver (port 5432, socket host ...)
==============================================================================
Slotwise acceptance matrix — 10 case(s)
python 3.12.16, Django 5.2.20, repo .../clawhunt-18776
==============================================================================
[1/10] initial ...
  OK  expected=FAIL actual=FAIL  18/45  (4.0s)
[2/10] reference ...
  OK  expected=PASS actual=PASS  45/45  (4.0s)
[3/10] alt-advisory-lock ...
  OK  expected=PASS actual=PASS  45/45  (4.1s)
[4/10] alt-serializable-retry ...
  OK  expected=PASS actual=PASS  45/45  (4.6s)
[5/10] bad-timezone-only ...
  OK  expected=FAIL actual=FAIL  21/45  (4.0s)
[6/10] bad-no-series-atomic ...
  OK  expected=FAIL actual=FAIL  42/45  (4.1s)
[7/10] bad-inprocess-lock ...
  OK  expected=FAIL actual=FAIL  44/45  (4.6s)
[8/10] bad-no-cancel-filter ...
  OK  expected=FAIL actual=FAIL  43/45  (4.0s)
[9/10] bad-no-reschedule-conflict ...
  OK  expected=FAIL actual=FAIL  42/45  (4.6s)
[10/10] bad-no-dst ...
  OK  expected=FAIL actual=FAIL  44/45  (4.0s)
==============================================================================
MATRIX RESULT: OK (10/10 cases matched expectations)
==============================================================================
```

`run_matrix.py` copies `initial/` to a fresh temp directory for each case,
applies the case patch with `git apply`, runs the verifier in a separate
process, compares actual PASS/FAIL with the expected direction and exits
non-zero on any mismatch. Failing-check ids per case: `matrix.md`.

## 5. Negative controls — each fails exactly on what it still gets wrong

Excerpts from `verification-artifacts/05..10-*.log`:

```text
# 05 bad-timezone-only  (21/45) — only local_wall_to_utc fixed
FAIL val_opening_end          end after closing: expected HTTP 400, got 201
FAIL conf_partial_left        expected HTTP 409, got 201
FAIL resched_conflict         expected HTTP 409, got 200
FAIL series_dst_wallclock     occurrence 2 (2027-04-02) must keep the 18:00 local wall-clock start, got 20:00 CEST
FAIL conc_create_storm        expected exactly one success, got statuses [201 x5]

# 06 bad-no-series-atomic (42/45)
FAIL series_atomic_conflict   failed series must not leave bookings behind (1 -> 3)
FAIL series_atomic_validation invalid series must not create a series row
FAIL series_params_validation invalid series must not create a series row

# 07 bad-inprocess-lock (44/45) — threading.RLock; every threaded check passes
FAIL conc_multiprocess_create 4 separate-process concurrent creates: expected exactly one success, got statuses [201, 201, 201, 201]

# 08 bad-no-cancel-filter (43/45) — cancelled bookings still block
FAIL ui_cancel_form           POST /api/bookings/ (Rebooked): expected HTTP 201, got 409
FAIL conf_cancelled_frees_slot expected HTTP 201, got 409

# 09 bad-no-reschedule-conflict (42/45) — PATCH skips the overlap check
FAIL resched_conflict         reschedule onto another booking: expected HTTP 409, got 200
FAIL resched_partial_fields   partial reschedule into a conflict: expected HTTP 409, got 200
FAIL conc_reschedule_same_slot expected exactly one success, got statuses [200, 200]

# 10 bad-no-dst (44/45) — only the DST wall-clock rule is still wrong
FAIL series_dst_wallclock     occurrence 2 (2027-04-02) must keep the 18:00 local wall-clock start, got 2027-04-02 19:00 CEST
```

These are the “half-baked / wrong fix” counter-examples required by the
acceptance criteria: **every one fails** the verifier while passing its happy
paths. `bad-inprocess-lock` is the anti-shortcut control: a
`threading.RLock` passes all threaded checks but is caught by the
4-separate-OS-process race check.

## 6. Multiple correct implementations pass; repeated runs are stable

* `variants/alt-advisory-lock.patch` — replaces the row lock with
  `pg_advisory_xact_lock(hashtext('slotwise:room:' || slug))` → **45/45 PASS**.
* `variants/alt-serializable-retry.patch` — `IsolationLevel.SERIALIZABLE`
  plus retry on SQLSTATE `40001`, no explicit locks → **45/45 PASS**.
  Its concurrency subset was re-run 3×:
  `TOTAL 5 PASS 5 FAIL 0` x3, and the reference concurrency subset
  `TOTAL 5 PASS 5 FAIL 0` 1×.
* Full matrix was run twice (direct + via `scripts/reproduce.sh`) with
  identical outcomes: 10/10 expected.
* DST check is calendar-relative: on 2026-12-23 it located the 2027-03-28
  Europe/Berlin spring transition and asserted occurrences on 2027-03-19 /
  03-26 (CET, 17:00Z) and 04-02 / 04-09 (CEST, 16:00Z) all stay 18:00 local.
  `val_past` uses “yesterday”; all other dates are “today + 90 days”.

## 7. Source manifest and secret/PII scan

```bash
$ .venv/bin/python verify_sources.py --write   # after all docs were final
$ .venv/bin/python verify_sources.py
```

```text
manifest files: 85 (listed 85, current 85)
  missing: 0  extra: 0  changed: 0
secret scan: 68 text files scanned, 0 findings
non-example email scan: 0 findings
RESULT: OK — source-manifest.json matches; no secrets, no non-synthetic emails
```

(85 files / 352,271 bytes in the recorded manifest; see source-manifest.json for
the sha256 of every authored file. Generated evidence — `verification-artifacts/`,
`matrix.md`, `matrix-results.json`, `source-manifest.json` — is excluded from
the hash list and reproducible with `scripts/run_matrix.py`.)

## 8. One-command reproducibility

```bash
cd clawhunt-18776
bash scripts/reproduce.sh        # bootstraps .venv if needed → runs the 10-case matrix
```

On the build host this command exited 0 and printed
`MATRIX RESULT: OK (10/10 cases matched expectations)`.
`scripts/setup.sh` (venv + pinned deps), `initial/scripts/dev_postgres.py`
(pgserver helper), and `scripts/run_matrix.py` (matrix + artifacts) are the
three components it chains.
