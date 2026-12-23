# Slotwise — behaviour contract

This document is the **normative** specification for the Slotwise room-booking
service. The starter implementation was written against a loose reading of it
and is known to violate several rules below. Acceptance tests are derived from
this document, not from the starter's code.

Every requirement is observable through the public HTTP surface (JSON API and
server-rendered pages). You may change the implementation freely as long as
the contract below holds and existing behaviour keeps working.

---

## 1. Time and place

* The venue is in **Europe/Berlin** (Django `TIME_ZONE`, `USE_TZ = True`).
  All timestamps are stored and returned in UTC.
* Request timestamps are ISO-8601 strings. A timestamp **with** an offset or a
  trailing `Z` denotes that instant. A timestamp **without** an offset is a
  **venue-local wall-clock** time and must be interpreted in Europe/Berlin
  (e.g. `2027-01-12T18:00` is 17:00 UTC in winter and 16:00 UTC in summer).
* API output timestamps are ISO-8601 UTC strings ending in `Z`
  (e.g. `2027-01-12T17:00:00Z`).
* Opening hours are **08:00–22:00 local time, every day**.

## 2. Booking rules (single booking)

The following rules apply to every **create** and every **reschedule**. A
violation is a validation error (HTTP 400, `error.code == "validation_error"`).

| Rule | Detail |
|---|---|
| Order | `ends_at` must be strictly after `starts_at` |
| Same local day | start and end must fall on the same venue-local calendar date |
| Opening hours | local start **≥ 08:00** and local end **≤ 22:00** (ending exactly at 22:00 is allowed; starting exactly at 22:00 is not) |
| Duration | **30 to 240 minutes** inclusive |
| Quarter hours | local start and local end must fall on a 15-minute boundary (minute in 00/15/30/45, second and microsecond 0) |
| Future | the start must be **strictly after the current time** |
| Room | `room` must be the slug of an existing room |
| Details | `title` and `organiser_name` are required, trimmed, 1–120 characters; `organiser_email` must be a valid email address |

Boundary examples that are **valid**: 08:00–08:30; 21:30–22:00; 08:00–12:00.
Boundary examples that are **invalid**: 07:45–09:00; 21:00–22:30;
18:00–18:15; 08:00–12:15; 18:07–19:00; a window crossing local midnight;
any window starting in the past.

### Conflicts

* Two bookings in the **same room** conflict iff their half-open intervals
  `[starts_at, ends_at)` intersect: `existing.starts_at < new.ends_at and
  existing.ends_at > new.starts_at`.
* **Touching is allowed**: a booking ending at 18:00 and another starting at
  18:00 do not conflict.
* Every overlap form conflicts: identical windows, partial overlap on either
  side, and one window completely containing the other.
* Only **non-cancelled** bookings block. A cancelled booking frees its slot
  immediately.
* Bookings in **different rooms** never conflict.

### Concurrency

The rules above must hold when several requests arrive at the same time,
**including from several separate OS processes** (the service is expected to
run behind a multi-process WSGI server). When two or more simultaneously
arriving create/reschedule requests cannot all be satisfied:

* exactly one may succeed;
* every conflicting one must fail with HTTP 409 and `error.code ==
  "slot_conflict"`;
* no partially-applied state may remain (no duplicate booking, no lost update);
* no request may fail with HTTP 5xx.

Race safety must be provided by the database / transaction layer or an
equivalent cross-process mechanism (row locks, advisory locks, exclusion
constraints, serializable transactions, …). An in-process mutex alone is
**not** sufficient.

## 3. Error envelope

All API errors are JSON:

```json
{"error": {"code": "validation_error", "message": "human readable", "fields": {"starts_at": "..."}}}
```

* `validation_error` — HTTP 400. `fields` has at least the offending field
  name(s), each mapped to a message.
* `slot_conflict` — HTTP 409. The requested window overlaps an active booking.
* `booking_cancelled` — HTTP 409. A reschedule was attempted on a cancelled booking.
* `not_found` — HTTP 404. The booking id does not exist.

Expected domain failures must never produce HTTP 5xx or an HTML error page.

## 4. JSON API

Let a **booking object** be:

```json
{
  "id": 12,
  "reference": "BK-00012",
  "room": "atrium",
  "room_name": "Atrium",
  "title": "Print night",
  "organiser_name": "Ada Example",
  "organiser_email": "ada@example.test",
  "starts_at": "2027-01-12T17:00:00Z",
  "ends_at": "2027-01-12T19:00:00Z",
  "status": "confirmed",
  "series_id": null,
  "created_at": "2026-12-23T10:00:00Z"
}
```

Required keys: `id`, `reference`, `room`, `title`, `organiser_name`,
`organiser_email`, `starts_at`, `ends_at`, `status`, `series_id`.
`reference` is a non-empty human-readable string, unique per booking
(`BK-%05d` is the suggested format). `status` is `confirmed` or
`cancelled`. `series_id` is null for standalone bookings.

### `GET /api/health/`

`200 {"status": "ok"}`.

### `GET /api/rooms/`

`200 {"results": [{"slug", "name", "capacity", "description"}, ...]}`.
After `python manage.py seed_demo` the rooms include `atrium`, `studio`
and `workshop`.

### `GET /api/bookings/`

Query parameters (all optional):

* `room=<slug>` — only that room;
* `date=YYYY-MM-DD` — only bookings whose **local** start date equals that date;
* `include_cancelled=1` — include cancelled bookings (default: omit them).

`200 {"results": [booking, ...]}` sorted by `starts_at` ascending, then
`id` ascending.

### `POST /api/bookings/`

JSON body: `room`, `title`, `organiser_name`, `organiser_email`,
`starts_at`, `ends_at`.

* `201` with the created booking object (status `confirmed`);
* `400 validation_error` if any booking rule is violated;
* `409 slot_conflict` if the window conflicts with an active booking.

### `GET /api/bookings/<id>/`

`200` booking object; `404 not_found` if unknown.

### `PATCH /api/bookings/<id>/`

JSON body may contain `starts_at` and/or `ends_at`; whichever side is
omitted keeps its current value. All booking rules and conflict rules apply to
the resulting window, **excluding this booking itself** from the conflict
check (so re-issuing the same window is fine, and a move that overlaps the
booking's own old window is fine).

* `200` with the updated booking object;
* `400 validation_error`;
* `409 slot_conflict` if it would overlap another active booking;
* `409 booking_cancelled` if the booking is already cancelled (cancelled is terminal);
* `404 not_found`.

### `POST /api/bookings/<id>/cancel/`

Marks the booking `cancelled` and returns `200` with the booking object.
Cancelling an already-cancelled booking is an idempotent `200`. Unknown id →
`404 not_found`. A cancelled booking stops blocking its slot immediately.

### `GET /api/series/`

`200 {"results": [series, ...]}` ordered by `id` ascending. A series
object is:

```json
{
  "id": 3, "room": "atrium", "title": "Choir practice",
  "organiser_name": "Ada Example", "organiser_email": "ada@example.test",
  "start_date": "2027-01-08", "start_time": "18:00",
  "duration_minutes": 90, "occurrences": 4,
  "created_at": "2026-12-23T10:00:00Z"
}
```

### `POST /api/series/`

JSON body: `room`, `title`, `organiser_name`, `organiser_email`,
`start_date` (`YYYY-MM-DD`), `start_time` (`HH:MM`), `duration_minutes`
(integer), `occurrences` (integer).

* `occurrences` must be **2–12** inclusive.
* `duration_minutes` must be 30–240 and a multiple of 15.
* Occurrence `i` (0-based, `i = 0..occurrences-1`) starts on the local date
  `start_date + 7*i days` at local wall-clock time `start_time` and ends
  `duration_minutes` minutes later.
* **Wall-clock recurrence**: every occurrence keeps the same **local**
  start time (e.g. 18:00 Europe/Berlin) even when a daylight-saving transition
  falls between occurrences. The UTC instant of an occurrence therefore moves
  by one hour after the transition. (Do not compute occurrences by adding
  `7 * 24h` to a UTC instant.)
* Every occurrence must satisfy the single-booking rules (opening hours,
  duration, quarter hours, future, …), and must not conflict with any active
  existing booking.
* **All-or-nothing**: if any occurrence is invalid or conflicts, the request
  fails and **nothing** is created — no series row and no booking rows.
* On success: `201` with `{"series": series, "bookings": [booking, ...]}`,
  bookings ordered by `starts_at` ascending. Each booking has
  `series_id == series.id`.
* `400 validation_error` or `409 slot_conflict`; on failure the
  `GET /api/series/` count and the `GET /api/bookings/` count are unchanged.

## 5. Server-rendered pages

The HTML pages are a first-class part of the contract; rules must be shared
with the API rather than duplicated.

* `GET /` → `200` rooms index listing every room's name with a link to its
  day view `/rooms/<slug>/`.
* `GET /rooms/<slug>/` (optional `?date=YYYY-MM-DD`; default: today in
  Europe/Berlin) → `200` day view for the **venue-local** date. It shows the
  confirmed bookings of that room whose local start date equals the requested
  date, ordered by start. For each: title and both local times as `HH:MM`
  (e.g. `18:00` and `20:00`), the organiser name, and a cancel form that
  POSTs to `/bookings/<id>/cancel/`. Cancelled bookings are **not** shown.
  A day without bookings shows an empty state; unknown room → 404.
* `GET /rooms/<slug>/book/` → `200` booking form with fields named
  `title`, `organiser_name`, `organiser_email`, `date` (`YYYY-MM-DD`),
  `start_time` and `end_time` (`HH:MM`). `?date=...` may prefill the date.
* `POST /rooms/<slug>/book/` → creates a booking from those form fields
  with `date`/`start_time`/`end_time` interpreted as venue-local
  wall-clock times, under exactly the same rules as `POST /api/bookings/`.
  * success → `302` redirect to `/rooms/<slug>/?date=<local date of the start>`;
  * validation error → `400`, re-render the form with a visible error message;
  * conflict → `409`, re-render the form with a visible error message;
  * on failure no booking is created.
* `POST /bookings/<id>/cancel/` → cancels the booking and `302` redirects
  to `/rooms/<slug>/?date=<local date of the start>`; idempotent for an
  already-cancelled booking; unknown id → 404.

## 6. Change boundaries

You may add migrations, indexes, constraints, helper modules, template tweaks
and new tests. Do **not**:

* rename or remove the `slotwise` project package, the `bookings` app, or
  the existing models/tables `bookings_room`, `bookings_booking`,
  `bookings_bookingseries` (the acceptance verifier installs a temporary
  trigger on `bookings_booking` to force deterministic race interleavings,
  and runs `manage.py migrate`, `manage.py seed_demo` and `manage.py test`);
* change the documented URL paths or JSON field names;
* modify or delete `bookings/tests/test_baseline.py` — the starter's 16
  visible tests must stay **byte-identical** (their sha256 is checked and
  `manage.py test` must report at least 16 tests, all passing). Put any tests
  you add in a **new** file, e.g. `bookings/tests/test_fixes.py`;
* rely on a single-process-only mechanism for the concurrency rules.

The acceptance verifier never imports your code into its own process: it
runs your project only in subprocesses (`manage.py migrate`, `seed_demo`,
`test`, and `runserver` on a local port) and talks to the server over real
TCP HTTP (stdlib urllib) against this contract, plus direct PostgreSQL
connections for the temporary `bookings_booking` sleep triggers and for
resetting state between checks. The multi-process race check starts four
separate `runserver` processes. Any implementation that satisfies the
contract passes, regardless of how it is structured internally — the
verifier does not import your service layer and does not read your tests
(except to record the sha256 of `bookings/tests/test_baseline.py`).
