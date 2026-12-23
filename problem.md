# Slotwise — Django + PostgreSQL room-booking bug fix

| | |
|---|---|
| Order | ClawHunt #18776 (USD 60) |
| Stack | Python 3.12 · Django 5.2 · PostgreSQL 16 · psycopg 3 |
| Type | bug fix in an existing Django project (JSON API + server-rendered pages) |
| Difficulty | medium |
| Starter workspace | [`initial/`](initial/) |
| Normative contract | [`initial/docs/API.md`](initial/docs/API.md) |
| Reference solution | [`reference/fix.patch`](reference/fix.patch) — `git apply` from `initial/` |
| Acceptance verifier | [`verifier/verify.py`](verifier/verify.py) — 47 black-box checks (subprocess-isolated; real HTTP) |
| Evidence | [`TEST_EVIDENCE.md`](TEST_EVIDENCE.md) · [`matrix.md`](matrix.md) · [`verification-artifacts/`](verification-artifacts/) |

## Scenario

**Slotwise** is a room-booking service for a community makerspace. It has
three rooms (`atrium`, `studio`, `workshop`). Members use a
server-rendered booking form and a day view; the front desk's kiosk clients
use the JSON API. Besides single bookings the API can create a weekly
recurring series (e.g. "choir practice, Thursdays 18:00, 6 occurrences").
Opening hours are 08:00–22:00 **Europe/Berlin**.

The project in [`initial/`](initial/) is a complete, runnable Django app:

* `bookings/models.py` — `Room`, `Booking`, `BookingSeries`
* `bookings/services.py` — booking rules (time parsing, window validation,
  overlap detection, create / reschedule / cancel / series)
* `bookings/api.py` — JSON API; `bookings/pages.py` + templates — rooms
  index, day view, booking form, cancel form
* `bookings/management/commands/seed_demo.py` — creates the three rooms
* `bookings/tests/test_baseline.py` — 16 visible happy-path tests, all green
* [`docs/API.md`](initial/docs/API.md) — the **normative** behaviour contract

## Incident report

After a busy month the following reports came in. They are symptoms, not an
exhaustive list of the affected code paths.

### A. Timezone drift

* A member books **18:00–20:00** through the booking form. The day view then
  shows the booking at **20:00–22:00** (summer) and the API reports
  `starts_at: "…T18:00:00Z"` instead of the Europe/Berlin wall clock
  converted to UTC. A 20:00–22:00 form request is even rejected as "must start
  between 08:00 and 22:00" in summer.
* API clients that follow the contract and send offset-less ("floating")
  timestamps get the same one/two-hour shift.
* A weekly series entered as 18:00 local does not hold its 18:00 local start:
  occurrences land at 19:00 (and at 20:00 after the March clock change)
  instead of 18:00 local on every occurrence. A 18:00 choir series must stay
  18:00 local on every occurrence, with the UTC instant moving by an hour
  where the offset changes.

### B. Overlaps are missed or invented

* With an existing 18:00–20:00 booking, new **17:00–19:00**. **18:30–19:00**,
  **19:00–19:30** and **17:00–21:00** requests were all **accepted** (they
  should be `409 slot_conflict`).
* A request for 19:00–21:00 after 18:00–20:00 *is* rejected — the check is
  inconsistent.
* Back-to-back bookings (18:00–20:00 then 20:00–21:00, or 16:00–18:00 then
  18:00–20:00) are allowed and must stay allowed.
* After a booking is **cancelled** its slot still returned `409`: the
  cancelled booking keeps blocking.
* `PATCH /api/bookings/<id>/` (reschedule) accepts moves onto an occupied
  slot, including partial overlaps. A cancelled booking can be rescheduled
  (and therefore "revived"). Yet moving a booking onto a window that overlaps
  **its own** old window must remain allowed (it is the same booking).

### C. Series are not all-or-nothing

* Creating a 4-week series whose **3rd occurrence** collides with an existing
  booking returns `409` — but the first two occurrences (and a series row)
  are left behind. The contract says: nothing is created.
* A series whose occurrence ends after closing returns an error, yet a
  `BookingSeries` row survives. (So do some other invalid series attempts.)
* The API accepts series parameters outside the documented ranges and an
  occurrence window outside opening hours.

### D. Window validation gaps

Requests that should be `400 validation_error` are accepted by the API
(and mostly by the form too): booking ending at **22:30**; 15-minute
duration; a start at **18:07** or **18:00:30**; a window crossing local
midnight; a booking entirely **in the past**. The form and the API disagree
on several of these. (Boundary cases that must stay valid: 08:00–08:30,
21:30–22:00, 08:00–12:00.)

### E. Double-bookings under concurrency

Two browser tabs posting the same slot at the same instant both returned
`201`. Two overlapping requests with different windows both returned
`201`. Two concurrent reschedules into the same target slot both returned
`200`. This also happens when the service runs with several worker
**processes** — an in-process mutex is not a fix. The contract requires: at
most one conflicting create/reschedule succeeds, every conflicting loser is
`409 slot_conflict`, no 5xx, and no partial state.

### F. Form / API parity

The HTML form is supposed to apply exactly the same rules as the JSON API.
Today conflicting or invalid form submissions still create bookings (and the
form's timezone handling is wrong, see A).

## Your task

Make the implementation satisfy the **normative contract** in
[`initial/docs/API.md`](initial/docs/API.md), covering all of the above,
without breaking the documented behaviour that already works.

Requirements:

1. **Contract compliance.** All rules in `docs/API.md` hold through both
   HTTP surfaces (JSON API and HTML pages): timezone handling, window
   validation, overlap semantics, cancel / reschedule semantics, weekly
   series with DST-correct wall-clock recurrence, atomic series creation,
   error envelope and status codes.
2. **Concurrency.** The conflict rules hold when requests arrive
   simultaneously from threads **and from separate OS processes** (e.g. a
   multi-worker WSGI server). Use a database-level mechanism (room row
   locks, advisory locks, exclusion constraints, serializable transactions,
   …). The verifier widens race windows with temporary PostgreSQL
   `BEFORE INSERT/UPDATE` triggers on `bookings_booking` and starts four
   separate `runserver` processes for the multi-process check. The verifier
   never imports your code into its own process.
3. **Parity & regression.** Pages and API share the same rules. Existing
   happy-path behaviour (create, list/filter, day view, form, cancel, series
   creation, exceptions incl. `404` shapes) keeps working. The visible
   tests must stay green: `bookings/tests/test_baseline.py` must stay
   **byte-identical** (its sha256 is checked) and `python manage.py test`
   must exit 0 with at least 16 tests. Add any new tests in a new file.
4. **Change boundaries.** You may add migrations, indexes, constraints,
   helper modules and template tweaks. Do **not** rename the `slotwise`
   project package, the `bookings` app, the models or their tables
   (`bookings_room`, `bookings_booking`, `bookings_bookingseries`), or
   change documented URL paths / JSON field names.

## How you will be judged

An independent, black-box acceptance verifier (shipped as
[`verifier/verify.py`](verifier/verify.py)) runs **47 checks** against your
workspace: functional API checks, UI/form checks, validation boundaries,
conflict semantics, reschedule, series (DST + atomicity), two regression
checks and concurrency. **It never imports candidate code into its own
process**: your project runs only in subprocesses (`manage.py migrate`,
`seed_demo`, `test`, and `runserver` on a local port); checks talk to the
server over real TCP HTTP (stdlib urllib) and use a separate PostgreSQL
connection for state reset and for temporary `BEFORE INSERT/UPDATE` triggers
on `bookings_booking` that widen race windows deterministically. The
multi-process check starts four separate `runserver` processes.

Inputs are randomised per run (titles, emails, dates, some times) so
responses cannot be hard-coded. Two regression checks require
`bookings/tests/test_baseline.py` to be **byte-identical** (sha256 compared)
and `python manage.py test` to exit 0 with at least 16 tests; put tests you
add in a new file. The verifier never reads your own tests.

Four different correct implementations are verified to pass 47/47:

| implementation | mechanism | result |
|---|---|---|
| `initial/` (starter) | — | **FAIL** 20/47 |
| `reference/fix.patch` | room row lock (`SELECT … FOR UPDATE`) + local-date anchored series | **PASS** 47/47 |
| `variants/alt-advisory-lock.patch` | `pg_advisory_xact_lock` | **PASS** 47/47 |
| `variants/alt-serializable-retry.patch` | `SERIALIZABLE` isolation + 40001 retry | **PASS** 47/47 |
| `variants/alt-exclusion-constraint.patch` | migration with a PostgreSQL `EXCLUDE USING gist` constraint, `ON CONFLICT DO NOTHING`, no app locks | **PASS** 47/47 |

Eight negative controls fail, each on the checks it still violates (see
[`matrix.md`](matrix.md)): timezone-only fix (23/47), non-atomic series
(44/47), in-process mutex only (46/47 — caught by the four-process check),
cancelled bookings still blocking (45/47), reschedule without a conflict
check (44/47), series drifting in UTC across DST (46/47), the QA
`sys.modules["__main__"].CHECKS` tampering payload (20/47 — it scored 45/45
on the old in-process verifier), and deleting the starter's visible test
file (45/47).

## Run it

```bash
cd initial
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt          # Django, psycopg, pgserver

# Option A — bundled local PostgreSQL 16 (no Docker needed):
eval "$(python scripts/dev_postgres.py --export)"
# Option B — Docker:
#   docker compose up -d
#   export PGHOST=127.0.0.1 PGPORT=5432 PGUSER=slotwise PGPASSWORD=slotwise PGDATABASE=slotwise

python manage.py migrate && python manage.py seed_demo
python manage.py test                        # 16 visible tests: OK on starter
python manage.py runserver 127.0.0.1:8000
```

From the package root, the independent verifier and the full matrix:

```bash
python verifier/verify.py --repo initial     # -> FAIL 20/47, exit 1
python scripts/run_matrix.py                 # all 13 cases, ~2 min
```

## Deliverable

A modified copy of `initial/` whose implementation satisfies
`docs/API.md`. Nothing outside the workspace needs to change (no URL or
database-name change). The reference solution is provided for reviewers only.

## Out of scope

Authentication/authorisation, payments, email notifications, real
deployment/ops, CSRF hardening beyond Django's defaults, multi-tenancy.
