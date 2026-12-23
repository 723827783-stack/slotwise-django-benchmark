# Independent acceptance verifier (isolated)

`verify.py` checks a candidate workspace against the normative contract
(`initial/docs/API.md`). **It never imports candidate code into its own
process.** The candidate runs only in subprocesses launched from its
workspace:

| subprocess | purpose |
|---|---|
| `manage.py migrate --noinput` | build the verifier database from the candidate's migrations |
| `manage.py seed_demo` | create the three rooms |
| `manage.py test --noinput` | run the candidate's visible test suite (must be green, ≥ 16 tests) |
| `manage.py runserver 127.0.0.1:<port> --noreload` | the HTTP server the checks talk to (one main server; four extra for the multi-process race check) |

Checks talk to the server over **real TCP HTTP** using Python's stdlib
`urllib` (cookie jar, `X-CSRFToken` header on unsafe methods, no redirect
following). Database access is a **separate psycopg connection**: it is used
only to `TRUNCATE bookings_booking, bookings_bookingseries` between checks
and to install the temporary sleep triggers on the documented table
`bookings_booking`. The verifier reads one candidate file directly for a
sha256 comparison: `bookings/tests/test_baseline.py`.

This closes the in-process tampering hole found by buyer QA: a payload in
`slotwise/settings.py` that walked `sys.modules["__main__"].CHECKS` scored
45/45 on the previous in-process verifier and now scores 20/47
(`variants/bad-verifier-gaming.patch`, matrix case 12).

## Usage

```bash
python verifier/verify.py --repo initial --json-out report.json
python verifier/verify.py --repo path/to/candidate --only conflict,concurrency
python verifier/verify.py --list
```

Exit code: 0 iff every selected check passes; 1 on failures; 2 on setup errors
(database/migrate/seed failure).

| env | meaning | default |
|---|---|---|
| `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD` | PostgreSQL connection | if `PGHOST` is unset the verifier starts a throwaway PostgreSQL 16 with the bundled `pgserver` package |
| `VERIFIER_DB_NAME` | database to drop/recreate | `slotwise_verify` |
| `VERIFIER_ADMIN_DB` | maintenance database | `postgres` |

With Docker: `cd initial && docker compose up -d`, export
`PGHOST=127.0.0.1 PGPORT=5432 PGUSER=slotwise PGPASSWORD=slotwise`, then run
the verifier. It uses `postgres` as the admin database and creates
`slotwise_verify`; the candidate's `manage.py test` creates and drops
`test_slotwise_verify` (the compose `slotwise` user is a superuser).

## The 47 checks

| group | n | what it covers |
|---|---|---|
| `api` | 8 | health, rooms, create/get/list filters, not-found envelope, basic validation, cancel idempotency, offset-less timestamps |
| `ui` | 6 | rooms index, day view (local times/date scoping), form creates venue-local booking, form conflict 409, form validation 400, cancel form + rebook |
| `validation` | 8 | opening start/end, inclusive boundaries, 30–240 min duration, 15-min alignment (incl. seconds), same-local-day, no past, text/details |
| `conflict` | 7 | exact, left, right, contained, contains, adjacency allowed, cancelled frees slot |
| `reschedule` | 6 | happy path, conflict, self-overlap allowed, validation on PATCH, cancelled terminal, partial-field PATCH |
| `series` | 5 | create 4 occurrences, DST wall-clock across the next March transition, atomic on conflict, atomic on validation error, param validation |
| `regression` | 2 | `bookings/tests/test_baseline.py` sha256 unchanged; `manage.py test` exit 0, OK, ≥ 16 tests |
| `concurrency` | 5 | 5-thread create storm, 4-thread overlapping creates, 2-thread reschedule-to-same-slot, independent rooms (2 winners), 4-separate-`runserver`-process create storm |

## Concurrency checks in detail

* `SleepTrigger(event, seconds)` installs a temporary
  `BEFORE INSERT` (or `BEFORE UPDATE`) trigger on `bookings_booking` whose
  body is `PERFORM pg_sleep(0.5)` (0.8 s for the multi-process check). Every
  racing request therefore reaches its conflict check before the first writer
  commits — a deterministic race, not scheduling luck.
* Threaded checks create one `HttpClient` per thread, prime CSRF, then wait
  on a `threading.Barrier` and fire simultaneously against the main server.
* `conc_multiprocess_create` starts **four independent `runserver`
  subprocesses** (four free ports), waits until all answer `/api/health/`,
  primes each client, then releases one POST at each at the same instant.
  In-process-only mutexes pass every threaded check but fail this one
  (`variants/bad-inprocess-lock.patch`, 46/47).
* The trigger and its function are dropped after each check.

## Randomised inputs, regression and anti-hardcoding

* Each run draws `RUN_TAG = secrets.token_hex(3)`. Default booking titles,
  organiser names, emails, and series titles include it; default dates are
  “today + 90 days + random 0–30 days”; some series start times are drawn at
  random; the DST check finds the next Europe/Berlin spring-forward Sunday
  dynamically (last Sunday of March at least 21 days ahead) and places four
  occurrences around it.
* `regression_visible_tests_intact` compares the sha256 of
  `bookings/tests/test_baseline.py` against
  `19c08021db05674c51c484d8efe67167390c3a0d3f330e39f1ed6a86e67910e3`
  (the delivered file). Adding tests is fine; put them in a **new** file.
* `regression_visible_suite_green` checks the already-run
  `manage.py test` subprocess result: exit 0, output contains `OK` and
  `Ran N tests` with N ≥ 16.
* Unlike the old in-process verifier, CSRF is now genuinely enforced by
  Django (the HTML forms only accept token-bearing posts); the HTTP client
  fetches the `csrftoken` cookie from the booking form page and sends
  `X-CSRFToken` on every unsafe request. JSON API views remain
  `csrf_exempt` in the starter, but the header makes both variants work.

## What counts as a failure

Any HTTP transport error/timeout, non-matching status code, wrong
`error.code`, wrong instant/local time, leaked partial state, 5xx, a race
with more than one winner, a changed/missing visible test file, or
`manage.py test` not green is a failure. Messages include an HTTP body
snippet.

The verifier prints per-check lines, ends with
`TOTAL 47  PASS n  FAIL m  |  RESULT: PASS/FAIL` and writes a JSON report
with per-check details plus the run tag and isolation mode
(`--json-out`).
