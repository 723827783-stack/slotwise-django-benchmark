# Independent acceptance verifier

`verify.py` checks a candidate workspace against the normative contract
(`initial/docs/API.md`). It is deliberately **black-box**:

* it talks to the candidate only through its documented HTTP surface
  (Django's test client, in-process, one `Client` per thread — no server
  process required);
* it never imports `bookings.services` or reads the candidate's own tests;
* the only database-level coupling is the documented starter table name
  `bookings_booking`, on which temporary `BEFORE INSERT` / `BEFORE UPDATE`
  triggers are installed to widen race windows deterministically (the table
  name is documented in `docs/API.md` §6);
* it recreates a dedicated database (default `slotwise_verify`) — the dev
  database `slotwise` is never touched.

## Usage

```bash
python verifier/verify.py --repo initial --json-out report.json
python verifier/verify.py --repo path/to/candidate --only conflict,concurrency
python verifier/verify.py --list
```

Exit code: 0 iff every selected check passes; 1 on failures; 2 on setup errors.

| env | meaning | default |
|---|---|---|
| `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD` | PostgreSQL connection | if `PGHOST` is unset the verifier starts a throwaway PostgreSQL 16 with the bundled `pgserver` package (pip install -r initial/requirements-dev.txt) |
| `VERIFIER_DB_NAME` | database to drop/recreate | `slotwise_verify` |
| `VERIFIER_ADMIN_DB` | maintenance database | `postgres` |

With Docker: `cd initial && docker compose up -d`, export
`PGHOST=127.0.0.1 PGPORT=5432 PGUSER=slotwise PGPASSWORD=slotwise`, then run
the verifier. It uses `postgres` as the admin database (the official image
creates it) and creates `slotwise_verify`.

## The 45 checks

| group | n | what it covers |
|---|---|---|
| `api` | 8 | health, rooms, create/get/list filters, not-found envelope, basic validation, cancel idempotency, offset-less timestamps |
| `ui` | 6 | rooms index, day view (local times/date scoping), form creates venue-local booking, form conflict 409, form validation 400, cancel form + rebook |
| `validation` | 8 | opening start/end, inclusive boundaries, 30–240 min duration, 15-min alignment (incl. seconds), same-local-day, no past, text/details |
| `conflict` | 7 | exact, left, right, contained, contains, adjacency allowed, cancelled frees slot |
| `reschedule` | 6 | happy path, conflict, self-overlap allowed, validation on PATCH, cancelled terminal, partial-field PATCH |
| `series` | 5 | create 4 occurrences, DST wall-clock across the next March transition, atomic on conflict, atomic on validation error, param validation |
| `concurrency` | 5 | 5-thread create storm, 4-thread overlapping creates, 2-thread reschedule-to-same-slot, independent rooms (2 winners), 4-separate-OS-process create storm |

### Concurrency checks in detail

* `SleepTrigger(event, seconds)` installs a temporary
  `BEFORE INSERT` (or `BEFORE UPDATE`) trigger on `bookings_booking` whose
  body is `PERFORM pg_sleep(0.5)` (0.8 s for the multi-process check). Every
  racing request therefore reaches its conflict check before the first writer
  commits — the race is deterministic, not scheduling luck.
* Threaded checks use a `threading.Barrier` and one `Client` per thread
  (Django closes per-thread DB connections afterwards).
* `conc_multiprocess_create` spawns `mp_worker.py` four times; each worker
  finishes Django startup, writes a "ready" marker, waits for a shared "go"
  file, then POSTs the same slot at the same instant. This defeats
  in-process-only mutexes (see `variants/bad-inprocess-lock.patch`, 44/45).
* The trigger and its function are dropped after each check.

### Timing and determinism

Dates are computed relative to `datetime.now(Europe/Berlin)`: normal checks
use "today + 90 days"; the DST check locates the next spring-forward Sunday
(last Sunday of March at least 21 days ahead) and places four weekly
occurrences around it. So the verifier does not expire with the calendar.
The "past" check uses yesterday relative to the run date.

### What counts as a failure

Any exception, non-matching status code, wrong `error.code`, wrong
instant/local time, leaked partial state, 5xx, or race with >1 winner is a
failure with a message that includes the HTTP body snippet.

The verifier reports `TOTAL 45 PASS n FAIL m | RESULT: PASS/FAIL` and writes
a JSON report with per-check details (`--json-out`).
