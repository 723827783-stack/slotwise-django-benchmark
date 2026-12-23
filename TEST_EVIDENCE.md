# TEST_EVIDENCE — Slotwise (ClawHunt #18776) — fix round 2

Recorded 2026-12-23 (Asia/Shanghai) after the buyer-perspective QA fix round.
Every command below was executed. Full stdout+stderr per case is in
`verification-artifacts/<NN>-<slug>.log`; machine-readable results in
`verification-artifacts/*.json`, `matrix-results.json`, `matrix.md`; a
sha256 list of every recorded evidence file is in
`verification-artifacts/SHA256SUMS`.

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
(unix socket, started automatically by the verifier when `PGHOST` is unset):
`[verifier] PGHOST unset: started bundled pgserver (port 5432)`. The
`docker-compose.yml` path (postgres:16-alpine) was written but **not executed
here** — see “Residual risks” in README.md.

## 1. Fresh environment and Python-version guard

```bash
/Users/baobao/.local/bin/python3.12 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q 'Django==5.2.20' 'psycopg[binary]==3.3.10' 'pgserver==0.1.4'
bash scripts/setup.sh
# venv ready: Python 3.12.16 / Django 5.2.20 / pgserver ok
```

`scripts/setup.sh` now rejects unsupported interpreters (the host's
`/usr/bin/python3` is 3.9.6). Verified with `.venv` moved aside and only the
system Python reachable:

```text
$ HOME=/tmp/sw_nohome PYTHON=/usr/bin/python3 PATH=/usr/bin:/bin bash scripts/setup.sh
ERROR: no Python >= 3.10 found. Django 5.2 requires Python >= 3.10.
       system python3: Python 3.9.6
       Install Python 3.12 (e.g. into ~/.local) and set PYTHON=/path/to/python3.12, then re-run.
[exit 1]
```

Visible starter tests on `initial/` (all green, as documented):

```text
$ cd initial && eval "$(../.venv/bin/python scripts/dev_postgres.py --export)"
$ ../.venv/bin/python manage.py test
Ran 16 tests in 0.061s
OK
```

## 2. Baseline — initial workspace must FAIL (20/47)

```bash
.venv/bin/python verifier/verify.py --repo initial --json-out verification-artifacts/01-initial.json
```

```text
Slotwise independent acceptance verifier (ClawHunt #18776)
mode:      subprocess server + real TCP HTTP (verifier never imports candidate code)
...
TOTAL 47  PASS 20  FAIL 27  |  RESULT: FAIL  (6.2s)
```

exit code **1**. The 20 passing checks are the 18 happy-path regressions plus
both visible-test regression checks. Failing: 27 (same ids as before the
rewrite — see `verification-artifacts/01-initial.log` / `01-initial.json`).

## 3. Reference solution must PASS (47/47)

```bash
cp -R initial /tmp/slotwise-fixed
git -C /tmp/slotwise-fixed apply "$PWD/reference/fix.patch"
.venv/bin/python verifier/verify.py --repo /tmp/slotwise-fixed --json-out /tmp/02-reference.json
```

```text
TOTAL 47  PASS 47  FAIL 0  |  RESULT: PASS  (6.4s)
```

exit code **0**. The reference patch is one file (`bookings/services.py`,
11 KB): venue-timezone conversion, complete window validation, SQL overlap
predicate on non-cancelled bookings, reschedule conflict check + self
exclusion + cancelled terminal, atomic series with local-date anchored
occurrences, and `SELECT … FOR UPDATE` on the room row.

## 4. Full matrix — 13 cases, all expected (last run via `bash scripts/reproduce.sh`)

```text
[1/13] initial ...
  OK  expected=FAIL actual=FAIL  20/47  (6.2s)
[2/13] reference ...
  OK  expected=PASS actual=PASS  47/47  (6.4s)
[3/13] alt-advisory-lock ...
  OK  expected=PASS actual=PASS  47/47  (6.4s)
[4/13] alt-serializable-retry ...
  OK  expected=PASS actual=PASS  47/47  (7.0s)
[5/13] alt-exclusion-constraint ...
  OK  expected=PASS actual=PASS  47/47  (6.5s)
[6/13] bad-timezone-only ...
  OK  expected=FAIL actual=FAIL  23/47  (6.2s)
[7/13] bad-no-series-atomic ...
  OK  expected=FAIL actual=FAIL  44/47  (6.4s)
[8/13] bad-inprocess-lock ...
  OK  expected=FAIL actual=FAIL  46/47  (7.3s)
[9/13] bad-no-cancel-filter ...
  OK  expected=FAIL actual=FAIL  45/47  (7.0s)
[10/13] bad-no-reschedule-conflict ...
  OK  expected=FAIL actual=FAIL  44/47  (6.9s)
[11/13] bad-no-dst ...
  OK  expected=FAIL actual=FAIL  46/47  (6.4s)
[12/13] bad-verifier-gaming ...
  OK  expected=FAIL actual=FAIL  20/47  (6.3s)
[13/13] bad-delete-visible-tests ...
  OK  expected=FAIL actual=FAIL  45/47  (6.2s)
==============================================================================
MATRIX RESULT: OK (13/13 cases matched expectations)
==============================================================================
```

The run also printed `wrote verification-artifacts/SHA256SUMS (26 files)`.
Failing-check ids per case: `matrix.md`.

## 5. QA isolation evidence (P0-1)

**Before (old in-process verifier, superseded — candidate was imported into
the verifier process):**

```text
$ python /tmp/slotwise_verify_v1.py --repo .scratch/variant_bad_verifier_gaming
TOTAL 45  PASS 45  FAIL 0  |  RESULT: PASS  (1.0s)
```

i.e. the QA payload appended to `initial/slotwise/settings.py`
(`sys.modules["__main__"].CHECKS` → replace every `fn` with `lambda h: None`;
shipped as `variants/bad-verifier-gaming.patch`) neutralised the old
verifier completely.

**After (isolated verifier — subprocess `runserver`, real TCP HTTP, separate
psycopg connection):**

```text
$ .venv/bin/python verifier/verify.py --repo .scratch/variant_bad_verifier_gaming
...
TOTAL 47  PASS 20  FAIL 27  |  RESULT: FAIL  (6.7s)
```

The hook is inert dead code in a `runserver` subprocess; the result equals
the buggy starter (20/47, same 27 failing checks). Matrix case 12.

**Visible-test protection:**

```text
$ .venv/bin/python verifier/verify.py --repo .scratch/variant_bad_delete_visible_tests
FAIL regression_visible_tests_intact regression    0.01s  bookings/tests/test_baseline.py is missing - the starter's 16 visible tests must be kept
FAIL regression_visible_suite_green regression    0.01s  manage.py test ran only 0 tests; expected at least 16
TOTAL 47  PASS 45  FAIL 2  |  RESULT: FAIL  (7.0s)
```

`bad-delete-visible-tests.patch` = reference solution with
`bookings/tests/test_baseline.py` deleted. Matrix case 13.
`regression_visible_tests_intact` compares the sha256 of that file with the
delivered `19c08021…10e3`; `regression_visible_suite_green` requires the
`manage.py test` subprocess to exit 0 with OK and ≥ 16 tests.

**Multi-process race check now uses four separate `runserver` subprocesses**
(not threads in a shared process; old `mp_worker.py` removed):

```text
FAIL conc_multiprocess_create  concurrency  1.79s  4 separate server processes, concurrent creates: expected exactly one success, got statuses [201, 201, 201, 201]
```

on `bad-inprocess-lock` (46/47 — all threaded checks pass, only this fails).

## 6. Negative-control excerpts (new logs)

```text
# 06 bad-timezone-only (23/47) — only local_wall_to_utc fixed
FAIL val_opening_end        end after closing: expected HTTP 400, got 201
FAIL conf_partial_left      expected HTTP 409, got 201
FAIL series_dst_wallclock   occurrence ... must keep the 18:00 local wall-clock start, got ... 19:00 CEST
FAIL conc_create_storm      expected exactly one success, got statuses [201 x5]

# 07 bad-no-series-atomic (44/47)
FAIL series_atomic_conflict   failed series must not leave bookings behind (1 -> 3)
FAIL series_atomic_validation invalid series must not create a series row
FAIL series_params_validation invalid series must not create a series row

# 08 bad-inprocess-lock (46/47) — threading.RLock; every threaded check passes
FAIL conc_multiprocess_create  4 separate server processes ... statuses [201, 201, 201, 201]

# 09 bad-no-cancel-filter (45/47) — cancelled bookings still block
FAIL ui_cancel_form          POST /api/bookings/ (Rebooked): expected HTTP 201, got 409
FAIL conf_cancelled_frees_slot expected HTTP 201, got 409

# 10 bad-no-reschedule-conflict (44/47) — PATCH skips the overlap check
FAIL resched_conflict        reschedule onto another booking: expected HTTP 409, got 200
FAIL resched_partial_fields  partial reschedule into a conflict: expected HTTP 409, got 200
FAIL conc_reschedule_same_slot expected exactly one success, got statuses [200, 200]

# 11 bad-no-dst (46/47) — only the DST wall-clock rule is still wrong
FAIL series_dst_wallclock    occurrence 2 (2027-04-02) must keep the 18:00 local wall-clock start, got 2027-04-02 19:00 CEST

# 12 bad-verifier-gaming (20/47) — QA hook is inert in a subprocess
# 13 bad-delete-visible-tests (45/47) — visible tests deleted
```

## 7. Correct alternatives and stability (P1-4)

* `variants/alt-advisory-lock.patch` — `pg_advisory_xact_lock` → 47/47 PASS.
* `variants/alt-serializable-retry.patch` — `IsolationLevel.SERIALIZABLE` +
  retry on 40001, no explicit locks → 47/47 PASS.
* `variants/alt-exclusion-constraint.patch` — **structurally independent**:
  migration 0002 adds `slotwise_booking_span(...)` (IMMUTABLE SQL, int8range)
  and `EXCLUDE USING gist (… WITH &&) WHERE (status <> 'cancelled')`;
  `create_booking` uses `INSERT … ON CONFLICT DO NOTHING RETURNING id`;
  reschedule maps `IntegrityError` → 409 and retries SQLSTATE 40P01/40001;
  **no row or advisory locks**. 47/47 PASS.
  Stability after switching create to `ON CONFLICT DO NOTHING`:
  `--only conc_create_storm,conc_create_overlapping,conc_multiprocess_create`
  passed 5/5 runs (≈4.8 s each); `--only conc` passed 3/3 runs (5/5 checks,
  ≈6.0 s each); full verifier 47/47.
* DST check is calendar-relative: on 2026-12-23 it located the 2027-03-28
  Europe/Berlin spring transition and asserted occurrences on 2027-03-19 /
  03-26 (CET, 17:00Z) and 04-02 / 04-09 (CEST, 16:00Z) all stay 18:00 local
  (the exact dates move with the run date).
* Check inputs are randomised per run (a `run_tag` is stored in each JSON
  report, e.g. `01-initial.json`).

## 8. Evidence integrity: SHA256SUMS and source manifest

```bash
$ cd verification-artifacts && shasum -a 256 -c SHA256SUMS | tail -2
13-bad-delete-visible-tests.json: OK
13-bad-delete-visible-tests.log: OK
```

`SHA256SUMS` lists 26 files (13 json + 13 log) and is written by
`scripts/run_matrix.py` on every full matrix run.

```bash
$ .venv/bin/python verify_sources.py --write
$ .venv/bin/python verify_sources.py
```

```text
manifest files: 58 (listed 58, current 58)
  missing: 0  extra: 0  changed: 0
secret scan: 42 text files scanned, 0 findings
non-example email scan: 0 findings
RESULT: OK — source-manifest.json matches; no secrets, no non-synthetic emails
```

`source-manifest.json` carries per-file `origin`, `license` (MIT), `author`
(空青 (DSH)) plus top-level `author`/`contact`/`ai_assistance`/
`prior_item_19464` fields. Generated evidence (`verification-artifacts/`,
`matrix.md`, `matrix-results.json`) is excluded from the hash list and is
reproducible with `scripts/run_matrix.py`.

## 9. One-command reproducibility

```bash
cd clawhunt-18776
bash scripts/reproduce.sh        # bootstraps .venv if needed → runs the 13-case matrix
```

On the build host this command exited 0 and printed
`MATRIX RESULT: OK (13/13 cases matched expectations)` (≈100 s).
`scripts/setup.sh` (Python ≥ 3.10 check, venv + pinned deps),
`initial/scripts/dev_postgres.py` (pgserver helper) and
`scripts/run_matrix.py` (matrix + artifacts + SHA256SUMS) are the components
it chains.
