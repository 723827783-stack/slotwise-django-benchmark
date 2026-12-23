#!/usr/bin/env python3
"""Independent acceptance verifier for the Slotwise benchmark item (ClawHunt #18776).

Isolation model
---------------
The verifier never imports candidate code into its own process.  The candidate
runs only in subprocesses started from its own workspace:

  * `python manage.py migrate --noinput`
  * `python manage.py seed_demo`
  * `python manage.py test --noinput`      (visible starter tests; also hash-checked)
  * `python manage.py runserver 127.0.0.1:<port> --noreload`  (one main server)

All acceptance checks talk to the running server over real TCP HTTP (Python
stdlib urllib) and observe the database only through a separate psycopg
connection (`bookings_booking` / `bookings_bookingseries` for reset between
checks, plus temporary `BEFORE INSERT/UPDATE` sleep triggers that widen race
windows deterministically).  Candidate code therefore cannot reach this
verifier's `CHECKS` list or any verifier state via `sys.modules` / `__main__`
tricks: that code runs in a server subprocess, not here.

The multi-process concurrency check starts four *separate* `runserver`
processes on four ports and fires one request at each; an in-process mutex
cannot pass it.

Usage:
    python verifier/verify.py --repo path/to/candidate [--json-out report.json]

Environment:
    PGHOST, PGPORT, PGUSER, PGPASSWORD   PostgreSQL connection.  If PGHOST is
                                         unset, a throwaway PostgreSQL 16 is
                                         started via the bundled pgserver
                                         package (requirements-dev.txt).
    VERIFIER_DB_NAME                     database to (re)create (default: slotwise_verify)
    VERIFIER_ADMIN_DB                    maintenance database (default: postgres)

Exit code 0 iff every selected check passes.
"""
from __future__ import annotations

import argparse
import hashlib
import http.cookiejar
import json
import os
import random
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from datetime import time as dtime
from datetime import timedelta
from datetime import timezone as dt_timezone
from pathlib import Path
from zoneinfo import ZoneInfo

VENUE = ZoneInfo("Europe/Berlin")
UTC = dt_timezone.utc
TODAY = datetime.now(VENUE).date()

# Per-run random tag: titles, emails, dates and some wall-clock times below
# are generated at run time, so a candidate cannot hard-code responses.
RUN_TAG = secrets.token_hex(3)
_rng = random.SystemRandom()

# sha256 of the delivered bookings/tests/test_baseline.py (16 visible tests).
# Candidates must keep that file byte-identical (add new tests in new files).
VISIBLE_TEST_SHA256 = "19c08021db05674c51c484d8efe67167390c3a0d3f330e39f1ed6a86e67910e3"
VISIBLE_TEST_MIN_COUNT = 16

# Base URL of the main candidate server; set by main() before checks run.
ACTIVE_BASE_URL = ""


# ---------------------------------------------------------------------------
# Assertion helpers
# ---------------------------------------------------------------------------

class CheckFailure(AssertionError):
    """A failed acceptance check."""


def need(condition, message="assertion failed"):
    if not condition:
        raise CheckFailure(message)


def _snippet(response):
    try:
        return response.content.decode("utf-8", "replace")[:320].replace("\n", " ")
    except Exception:
        return ""


def body_json(response):
    try:
        return response.json()
    except Exception:
        return None


def need_status(response, expected, label=""):
    if response.status_code != expected:
        raise CheckFailure(
            "%s: expected HTTP %s, got %s: %s"
            % (label or "request", expected, response.status_code, _snippet(response))
        )


def need_error(response, status, code, label=""):
    need_status(response, status, label)
    body = body_json(response)
    if not isinstance(body, dict) or not isinstance(body.get("error"), dict):
        raise CheckFailure("%s: expected an error envelope, got: %s" % (label, _snippet(response)))
    actual = body["error"].get("code")
    if actual != code:
        raise CheckFailure("%s: expected error.code=%r, got %r" % (label, code, actual))


# ---------------------------------------------------------------------------
# Time / payload helpers
# ---------------------------------------------------------------------------

def local_dt(day, hhmm):
    hour, minute = (int(part) for part in hhmm.split(":"))
    return datetime.combine(day, dtime(hour, minute), tzinfo=VENUE)


def iso_local(day, hhmm):
    return local_dt(day, hhmm).isoformat()


def utc_of(day, hhmm):
    return local_dt(day, hhmm).astimezone(UTC)


def utc_text(day, hhmm):
    return utc_of(day, hhmm).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(text):
    return datetime.fromisoformat(str(text).replace("Z", "+00:00")).astimezone(UTC)


def local_hhmm(text):
    return parse_utc(text).astimezone(VENUE).strftime("%H:%M")


def future_day(days=90):
    """A future date with a random offset (so check inputs are not hard-codable)."""
    return TODAY + timedelta(days=days + _rng.randrange(0, 31))


def random_start_time(choices=("09:00", "10:00", "11:00", "13:00", "14:00",
                               "15:00", "16:00", "17:00", "18:00", "19:00")):
    return _rng.choice(list(choices))


def api_payload(room="atrium", day=None, start="18:00", end="20:00", **extra):
    day = day or future_day()
    payload = {
        "room": room,
        "title": "Verifier booking %s" % RUN_TAG,
        "organiser_name": "Rae Verifier %s" % RUN_TAG,
        "organiser_email": "rae.%s@example.test" % RUN_TAG,
        "starts_at": iso_local(day, start),
        "ends_at": iso_local(day, end),
    }
    payload.update(extra)
    return payload


def form_fields(day, start="18:00", end="20:00", **extra):
    data = {
        "title": "Form booking %s" % RUN_TAG,
        "organiser_name": "Rae Verifier %s" % RUN_TAG,
        "organiser_email": "rae.%s@example.test" % RUN_TAG,
        "date": day.isoformat(),
        "start_time": start,
        "end_time": end,
    }
    data.update(extra)
    return data


def series_payload(room="atrium", day=None, start_time="18:00", duration_minutes=90,
                   occurrences=4, **extra):
    payload = {
        "room": room,
        "title": "Weekly series %s" % RUN_TAG,
        "organiser_name": "Rae Verifier %s" % RUN_TAG,
        "organiser_email": "rae.%s@example.test" % RUN_TAG,
        "start_date": (day or future_day()).isoformat(),
        "start_time": start_time,
        "duration_minutes": duration_minutes,
        "occurrences": occurrences,
    }
    payload.update(extra)
    return payload


# ---------------------------------------------------------------------------
# Real-HTTP client (stdlib urllib + cookie jar + automatic CSRF header)
# ---------------------------------------------------------------------------

class HttpResponse:
    def __init__(self, status_code, content, headers):
        self.status_code = status_code
        self.content = content
        self.headers = headers

    def json(self):
        return json.loads(self.content.decode("utf-8"))

    def get(self, name, default=""):
        value = self.headers.get(name, default) if self.headers is not None else default
        return default if value is None else value


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Surface 3xx responses as HttpResponse (do not follow redirects)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _no_proxy_opener(*handlers):
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _NoRedirect(), *handlers
    )


class HttpClient:
    """Small thread-confined HTTP client: cookie jar + X-CSRFToken header."""

    def __init__(self, base_url):
        self.base_url = base_url.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = _no_proxy_opener(urllib.request.HTTPCookieProcessor(self.jar))  # no redirects
        self._csrf_ready = False

    def _cookie(self, name):
        for cookie in self.jar:
            if cookie.name == name:
                return cookie.value
        return None

    def ensure_csrf(self):
        """GET a page that renders {% csrf_token %} so Django sets csrftoken."""
        if self._csrf_ready:
            return
        self.request("GET", "/rooms/atrium/book/", csrf=False)
        self._csrf_ready = True

    def request(self, method, path, body=None, headers=None, timeout=90, csrf=True):
        method = method.upper()
        if method not in ("GET", "HEAD", "OPTIONS") and csrf:
            self.ensure_csrf()
        request_headers = dict(headers or {})
        token = self._cookie("csrftoken")
        if token and method not in ("GET", "HEAD", "OPTIONS"):
            request_headers.setdefault("X-CSRFToken", token)
        request = urllib.request.Request(
            self.base_url + path, data=body, headers=request_headers, method=method
        )
        try:
            with self.opener.open(request, timeout=timeout) as response:
                return HttpResponse(response.status, response.read(), response.headers)
        except urllib.error.HTTPError as err:
            return HttpResponse(err.code, err.read(), err.headers)
        except Exception as exc:
            raise CheckFailure(
                "HTTP %s %s failed: %s: %s" % (method, path, type(exc).__name__, exc)
            )

    def get(self, path):
        return self.request("GET", path)

    def post_json(self, path, payload):
        return self.request(
            "POST", path,
            body=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )

    def patch_json(self, path, payload):
        return self.request(
            "PATCH", path,
            body=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )

    def post(self, path, data=None):
        body = urllib.parse.urlencode(data or {}).encode("utf-8")
        return self.request(
            "POST", path, body=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )


# ---------------------------------------------------------------------------
# Candidate server subprocess (runserver, real TCP port)
# ---------------------------------------------------------------------------

def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class CandidateServer:
    """A `manage.py runserver` subprocess bound to 127.0.0.1:<free port>."""

    def __init__(self, repo, env, label="main"):
        self.repo = str(repo)
        self.env = dict(env)
        self.label = label
        self.port = _free_port()
        self.base_url = "http://127.0.0.1:%d" % self.port
        self.log_path = Path(tempfile.mkdtemp(prefix="slotwise_server_")) / ("%s.log" % label)
        self.proc = None
        self._log_handle = None

    def start(self, timeout=150):
        self._log_handle = open(self.log_path, "a", encoding="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, "manage.py", "runserver", "127.0.0.1:%d" % self.port, "--noreload"],
            cwd=self.repo, env=self.env,
            stdout=self._log_handle, stderr=subprocess.STDOUT,
        )
        deadline = time.time() + timeout
        probe = HttpClient(self.base_url)
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(
                    "%s server exited early with %s: %s"
                    % (self.label, self.proc.returncode, self.tail_log())
                )
            try:
                if probe.get("/api/health/").status_code == 200:
                    return self
            except CheckFailure:
                pass
            time.sleep(0.1)
        raise RuntimeError("%s server did not become ready in %ss: %s"
                           % (self.label, timeout, self.tail_log()))

    def tail_log(self):
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")[-1000:]
        except Exception:
            return ""

    def stop(self):
        proc = self.proc
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
        if self._log_handle is not None:
            try:
                self._log_handle.close()
            except Exception:
                pass
        shutil.rmtree(self.log_path.parent, ignore_errors=True)


# ---------------------------------------------------------------------------
# Harness
# ---------------------------------------------------------------------------

class Harness:
    def __init__(self, repo, base_url, server_env):
        self.repo = str(repo)
        self.base_url = base_url
        self.server_env = dict(server_env)
        self.http = HttpClient(base_url)
        self.suite = {"rc": None, "output": ""}
        self.visible_test = {"exists": False, "sha256": None, "matches": False}

    def reset(self):
        """Clear bookings/series between checks (rooms are kept)."""
        import psycopg
        with psycopg.connect(**_pg_env(), autocommit=True) as conn:
            conn.execute(
                "TRUNCATE TABLE bookings_booking, bookings_bookingseries RESTART IDENTITY CASCADE"
            )

    def get(self, path):
        return self.http.get(path)

    def post_json(self, path, payload):
        return self.http.post_json(path, payload)

    def patch_json(self, path, payload):
        return self.http.patch_json(path, payload)

    def post(self, path, data=None):
        return self.http.post(path, data)


def get_results(h, suffix=""):
    response = h.get("/api/bookings/" + suffix)
    need_status(response, 200, "GET /api/bookings/" + suffix)
    body = body_json(response)
    need(isinstance(body, dict) and isinstance(body.get("results"), list),
         "GET /api/bookings/ must return {results: [...]}, got: %s" % _snippet(response))
    return body["results"]


def create_booking(h, **kwargs):
    response = h.post_json("/api/bookings/", api_payload(**kwargs))
    need_status(response, 201, "POST /api/bookings/ (%s)" % kwargs.get("title", "booking"))
    return body_json(response)


def stable_start(weeks=4):
    """A future day whose next <weeks> weekly 18:00 occurrences share one UTC offset."""
    candidate = future_day(45)
    for _ in range(120):
        offsets = {
            local_dt(candidate + timedelta(days=7 * i), "18:00").utcoffset()
            for i in range(weeks)
        }
        if len(offsets) == 1:
            return candidate
        candidate += timedelta(days=1)
    raise CheckFailure("verifier bug: could not find a DST-stable weekday window")


def next_spring_transition(after):
    """First Europe/Berlin spring-forward Sunday at least 21 days after <after>."""
    for year in (after.year, after.year + 1, after.year + 2, after.year + 3):
        sunday = date(year, 3, 31)
        while sunday.weekday() != 6:
            sunday -= timedelta(days=1)
        if sunday > after + timedelta(days=21):
            return sunday
    raise CheckFailure("verifier bug: could not locate a spring DST transition")


# ---------------------------------------------------------------------------
# Deterministic sleep triggers (PostgreSQL) and thread helpers
# ---------------------------------------------------------------------------

def _pg_env():
    return {
        "host": os.environ.get("PGHOST", "127.0.0.1"),
        "port": int(os.environ.get("PGPORT", "5432")),
        "user": os.environ.get("PGUSER", "slotwise"),
        "password": os.environ.get("PGPASSWORD", "slotwise"),
        "dbname": os.environ.get("PGDATABASE", "slotwise_verify"),
    }


class SleepTrigger:
    """Temporarily sleep inside a BEFORE INSERT/UPDATE trigger on bookings_booking.

    The sleep happens inside the database write itself, so every racing
    request gets past its Python-side conflict check before the first writer
    commits - making the race deterministic instead of scheduler-luck dependent.
    """

    def __init__(self, event="INSERT", seconds=0.5):
        event = event.upper()
        if event not in ("INSERT", "UPDATE"):
            raise ValueError(event)
        self.event = event
        self.seconds = float(seconds)

    def __enter__(self):
        import psycopg

        with psycopg.connect(**_pg_env(), autocommit=True) as conn:
            conn.execute("DROP TRIGGER IF EXISTS verifier_sleep_trigger ON bookings_booking")
            conn.execute("DROP FUNCTION IF EXISTS verifier_sleep_fn() CASCADE")
            conn.execute(
                "CREATE FUNCTION verifier_sleep_fn() RETURNS trigger AS $$ "
                "BEGIN PERFORM pg_sleep(" + ("%.3f" % self.seconds) + "); RETURN NEW; END; "
                "$$ LANGUAGE plpgsql"
            )
            conn.execute(
                "CREATE TRIGGER verifier_sleep_trigger BEFORE " + self.event
                + " ON bookings_booking FOR EACH ROW EXECUTE FUNCTION verifier_sleep_fn()"
            )
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            import psycopg

            with psycopg.connect(**_pg_env(), autocommit=True) as conn:
                conn.execute("DROP TRIGGER IF EXISTS verifier_sleep_trigger ON bookings_booking")
                conn.execute("DROP FUNCTION IF EXISTS verifier_sleep_fn() CASCADE")
        except Exception:
            pass
        return False


def _response_dict(response):
    try:
        payload = response.json()
    except Exception:
        payload = None
    return {"status": response.status_code, "json": payload}


def make_clients(n, base_url=None):
    """Create n independent HTTP clients (each with its own CSRF cookie)."""
    url = base_url or ACTIVE_BASE_URL
    clients = []
    for _ in range(n):
        client = HttpClient(url)
        client.ensure_csrf()
        clients.append(client)
    return clients


def run_threads(fns):
    n = len(fns)
    barrier = threading.Barrier(n, timeout=120)
    out = [None] * n

    def worker(i):
        try:
            barrier.wait()
            out[i] = fns[i]()
        except Exception as exc:
            out[i] = {"status": None, "json": None,
                      "error": "%s: %s" % (type(exc).__name__, exc)}

    threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(n)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    for i in range(n):
        if out[i] is None:
            out[i] = {"status": None, "json": None, "error": "thread did not finish"}
    return out


def _need_one_winner(results, label):
    """Exactly one 2xx winner; every loser must be 409 slot_conflict; no 5xx."""
    errors = [r.get("error") for r in results if r.get("error")]
    need(not errors, "%s raised: %r" % (label, errors[:3]))
    statuses = [r.get("status") for r in results]
    need(not any(s is not None and s >= 500 for s in statuses),
         "%s returned 5xx: %r" % (label, statuses))
    winners = [r for r in results if r.get("status") in (200, 201)]
    need(len(winners) == 1,
         "%s: expected exactly one success, got statuses %r" % (label, statuses))
    for r in results:
        if r is winners[0]:
            continue
        if r.get("status") != 409:
            raise CheckFailure(
                "%s: losing request should be 409 slot_conflict, got %r" % (label, statuses)
            )
        code = ((r.get("json") or {}).get("error") or {}).get("code")
        need(code == "slot_conflict",
             "%s: losing 409 must carry error.code=slot_conflict, got %r" % (label, code))
    return winners[0]


# ---------------------------------------------------------------------------
# Check registry
# ---------------------------------------------------------------------------

CHECKS = []


def check(check_id, group):
    def decorator(fn):
        CHECKS.append({"id": check_id, "group": group, "fn": fn})
        return fn
    return decorator


# ---------------------------------------------------------------------------
# Group: api - basic JSON API behaviour
# ---------------------------------------------------------------------------

@check("api_health", "api")
def _api_health(h):
    response = h.get("/api/health/")
    need_status(response, 200, "GET /api/health/")
    body = body_json(response)
    need(isinstance(body, dict) and body.get("status") == "ok",
         "health payload: %r" % (body,))


@check("api_rooms", "api")
def _api_rooms(h):
    response = h.get("/api/rooms/")
    need_status(response, 200, "GET /api/rooms/")
    body = body_json(response) or {}
    results = body.get("results")
    need(isinstance(results, list), "rooms response must contain a results list")
    by_slug = {row.get("slug"): row for row in results if isinstance(row, dict)}
    for slug in ("atrium", "studio", "workshop"):
        need(slug in by_slug, "seeded room %r is missing from /api/rooms/" % slug)
        row = by_slug[slug]
        need(isinstance(row.get("name"), str) and row["name"], "room %s has no name" % slug)
        need(isinstance(row.get("capacity"), int), "room %s capacity is not an integer" % slug)


@check("api_create_get", "api")
def _api_create_get(h):
    day = future_day()
    response = h.post_json("/api/bookings/", api_payload(day=day, title="Verifier create"))
    need_status(response, 201, "POST /api/bookings/")
    booking = body_json(response)
    need(isinstance(booking, dict), "booking response is not a JSON object")
    for key in ("id", "reference", "room", "title", "organiser_name", "organiser_email",
                "starts_at", "ends_at", "status", "series_id"):
        need(key in booking, "booking JSON is missing key %r" % key)
    need(booking["status"] == "confirmed",
         "new booking status should be confirmed, got %r" % booking.get("status"))
    need(booking["room"] == "atrium", "booking room should be atrium")
    need(parse_utc(booking["starts_at"]) == utc_of(day, "18:00"),
         "starts_at mismatch: %r" % booking.get("starts_at"))
    need(parse_utc(booking["ends_at"]) == utc_of(day, "20:00"),
         "ends_at mismatch: %r" % booking.get("ends_at"))
    need(booking["series_id"] is None, "standalone booking should have series_id null")
    need(isinstance(booking["reference"], str) and booking["reference"].strip(),
         "reference should be a non-empty string")

    got_response = h.get("/api/bookings/%s/" % booking["id"])
    need_status(got_response, 200, "GET /api/bookings/<id>/")
    got = body_json(got_response)
    need(got.get("id") == booking["id"]
         and parse_utc(got.get("starts_at")) == parse_utc(booking["starts_at"]),
         "GET booking does not match the created booking")
    results = get_results(h)
    need(any(row.get("id") == booking["id"] for row in results),
         "new booking missing from GET /api/bookings/")


@check("api_list_filters", "api")
def _api_list_filters(h):
    day = future_day()
    a = create_booking(h, room="atrium", day=day, start="18:00", end="20:00", title="List A")
    b = create_booking(h, room="studio", day=day, start="10:00", end="11:00", title="List B")
    c = create_booking(h, room="atrium", day=day + timedelta(days=1), start="09:00", end="10:00", title="List C")

    all_ids = [row["id"] for row in get_results(h)]
    need(all_ids == [b["id"], a["id"], c["id"]],
         "default list should be sorted by starts_at: got %r" % (all_ids,))
    room_ids = [row["id"] for row in get_results(h, "?room=atrium")]
    need(room_ids == [a["id"], c["id"]], "?room=atrium filter mismatch: %r" % (room_ids,))
    date_ids = [row["id"] for row in get_results(h, "?date=%s" % day.isoformat())]
    need(date_ids == [b["id"], a["id"]], "?date= filter mismatch: %r" % (date_ids,))
    combo = [row["id"] for row in get_results(h, "?room=atrium&date=%s" % day.isoformat())]
    need(combo == [a["id"]], "room+date filter mismatch: %r" % (combo,))

    response = h.post("/api/bookings/%s/cancel/" % a["id"])
    need_status(response, 200, "cancel for list filter")
    after = [row["id"] for row in get_results(h)]
    need(after == [b["id"], c["id"]],
         "cancelled booking should be omitted by default: %r" % (after,))
    with_cancelled = [row["id"] for row in get_results(h, "?include_cancelled=1")]
    need(set(with_cancelled) == {a["id"], b["id"], c["id"]},
         "?include_cancelled=1 should include the cancelled booking: %r" % (with_cancelled,))


@check("api_not_found", "api")
def _api_not_found(h):
    day = future_day()
    response = h.get("/api/bookings/424242/")
    need_error(response, 404, "not_found", "GET missing booking")
    response = h.patch_json("/api/bookings/424242/", {
        "starts_at": iso_local(day, "10:00"), "ends_at": iso_local(day, "11:00")})
    need_error(response, 404, "not_found", "PATCH missing booking")
    response = h.post("/api/bookings/424242/cancel/")
    need_error(response, 404, "not_found", "cancel missing booking")


@check("api_validation_basic", "api")
def _api_validation_basic(h):
    day = future_day()
    base = api_payload(day=day)

    missing = dict(base)
    missing.pop("title")
    response = h.post_json("/api/bookings/", missing)
    need_error(response, 400, "validation_error", "missing title")
    fields = (body_json(response) or {}).get("error", {}).get("fields") or {}
    need("title" in fields, "validation error for a missing title should name the title field")

    bad_email = dict(base)
    bad_email["organiser_email"] = "not-an-email"
    response = h.post_json("/api/bookings/", bad_email)
    need_error(response, 400, "validation_error", "bad email")
    fields = (body_json(response) or {}).get("error", {}).get("fields") or {}
    need("organiser_email" in fields, "bad-email error should name the organiser_email field")

    response = h.post_json("/api/bookings/", api_payload(room="no-such-room", day=day))
    need_error(response, 400, "validation_error", "unknown room")
    fields = (body_json(response) or {}).get("error", {}).get("fields") or {}
    need("room" in fields, "unknown-room error should name the room field")

    response = h.post_json("/api/bookings/", api_payload(day=day, start="18:00", end="18:00"))
    need_error(response, 400, "validation_error", "end == start")
    need(len(get_results(h)) == 0, "invalid requests must not create bookings")


@check("api_cancel_idempotent", "api")
def _api_cancel_idempotent(h):
    day = future_day()
    booking = create_booking(h, day=day, title="Cancel me")
    response = h.post("/api/bookings/%s/cancel/" % booking["id"])
    need_status(response, 200, "first cancel")
    need((body_json(response) or {}).get("status") == "cancelled",
         "cancel response should report status cancelled")
    response = h.post("/api/bookings/%s/cancel/" % booking["id"])
    need_status(response, 200, "second cancel")
    need((body_json(response) or {}).get("status") == "cancelled",
         "idempotent cancel should still report status cancelled")
    got = body_json(h.get("/api/bookings/%s/" % booking["id"]))
    need(got.get("status") == "cancelled", "booking should remain cancelled")


@check("api_naive_local_time", "api")
def _api_naive_local_time(h):
    day = future_day()
    payload = api_payload(day=day)
    payload["starts_at"] = "%sT18:00:00" % day.isoformat()
    payload["ends_at"] = "%sT20:00:00" % day.isoformat()
    response = h.post_json("/api/bookings/", payload)
    need_status(response, 201, "naive local timestamp create")
    booking = body_json(response)
    need(parse_utc(booking["starts_at"]) == utc_of(day, "18:00"),
         "offset-less timestamp must mean Europe/Berlin wall clock: got %r, expected %s"
         % (booking.get("starts_at"), utc_text(day, "18:00")))


# ---------------------------------------------------------------------------
# Group: ui - server-rendered pages
# ---------------------------------------------------------------------------

@check("ui_rooms_index", "ui")
def _ui_rooms_index(h):
    response = h.get("/")
    need_status(response, 200, "GET /")
    html = response.content.decode("utf-8", "replace")
    for name in ("Atrium", "Studio", "Workshop"):
        need(name in html, "rooms index should list %s" % name)
    need("/rooms/atrium/" in html, "rooms index should link to the atrium day view")
    need("/rooms/studio/" in html, "rooms index should link to the studio day view")


@check("ui_day_view", "ui")
def _ui_day_view(h):
    day = future_day()
    create_booking(h, room="atrium", day=day, start="14:00", end="16:00", title="Afternoon rehearsal")
    other_day = day + timedelta(days=1)
    create_booking(h, room="atrium", day=other_day, start="09:00", end="10:00", title="Other day booking")
    response = h.get("/rooms/atrium/?date=%s" % day.isoformat())
    need_status(response, 200, "day view")
    html = response.content.decode("utf-8", "replace")
    need("Afternoon rehearsal" in html, "day view should show the booking title")
    need("14:00" in html and "16:00" in html,
         "day view should show venue-local start and end times (14:00 and 16:00)")
    need("Other day booking" not in html,
         "day view should only show bookings of the requested local date")
    response = h.get("/rooms/no-such-room/?date=%s" % day.isoformat())
    need_status(response, 404, "unknown room day view")


@check("ui_form_creates_local", "ui")
def _ui_form_creates_local(h):
    day = future_day()
    response = h.post("/rooms/atrium/book/", form_fields(day, start="18:00", end="20:00", title="Form slot"))
    need_status(response, 302, "POST booking form")
    location = response.get("Location", "")
    need("/rooms/atrium/" in location and ("date=%s" % day.isoformat()) in location,
         "form success should redirect to the day view for the local date, got %r" % location)
    rows = get_results(h, "?room=atrium")
    need(len(rows) == 1 and rows[0]["title"] == "Form slot",
         "form submission should create exactly one booking: %r" % (rows,))
    need(parse_utc(rows[0]["starts_at"]) == utc_of(day, "18:00"),
         "form wall-clock 18:00 should be stored as %s, got %r"
         % (utc_text(day, "18:00"), rows[0].get("starts_at")))
    page = h.get("/rooms/atrium/?date=%s" % day.isoformat())
    need_status(page, 200, "day view after form create")
    html = page.content.decode("utf-8", "replace")
    need("18:00" in html and "20:00" in html,
         "day view should render the new booking at 18:00-20:00 local")


@check("ui_form_conflict", "ui")
def _ui_form_conflict(h):
    day = future_day()
    create_booking(h, room="atrium", day=day, start="10:00", end="12:00", title="Existing")
    response = h.post("/rooms/atrium/book/",
                      form_fields(day, start="11:00", end="13:00", title="Overlapping"))
    need_status(response, 409, "conflicting form submission")
    rows = get_results(h, "?room=atrium")
    need(len(rows) == 1,
         "conflicting form submission must not create a booking: %r" % [row["title"] for row in rows])


@check("ui_form_validation", "ui")
def _ui_form_validation(h):
    day = future_day()
    response = h.post("/rooms/atrium/book/",
                      form_fields(day, start="21:00", end="22:30", title="Too late"))
    need_status(response, 400, "invalid form submission")
    need(len(get_results(h)) == 0, "invalid form submission must not create a booking")
    response = h.post("/rooms/atrium/book/",
                      form_fields(day, start="18:00", end="17:00", title="Backwards"))
    need_status(response, 400, "backwards form submission")


@check("ui_cancel_form", "ui")
def _ui_cancel_form(h):
    day = future_day()
    booking = create_booking(h, room="atrium", day=day, start="18:00", end="20:00", title="Cancel via page")
    response = h.post("/bookings/%s/cancel/" % booking["id"])
    need_status(response, 302, "cancel form post")
    location = response.get("Location", "")
    need("/rooms/atrium/" in location and ("date=%s" % day.isoformat()) in location,
         "cancel should redirect to the day view, got %r" % location)
    html = h.get("/rooms/atrium/?date=%s" % day.isoformat()).content.decode("utf-8", "replace")
    need("Cancel via page" not in html, "cancelled booking should disappear from the day view")
    got = body_json(h.get("/api/bookings/%s/" % booking["id"]))
    need(got.get("status") == "cancelled", "page cancel should set status cancelled")
    response = h.post("/bookings/%s/cancel/" % booking["id"])
    need_status(response, 302, "idempotent cancel form post")
    again = create_booking(h, room="atrium", day=day, start="18:00", end="20:00", title="Rebooked")
    need(again["id"] != booking["id"], "rebooking after cancel should create a new booking")


# ---------------------------------------------------------------------------
# Group: validation - booking window rules
# ---------------------------------------------------------------------------

@check("val_opening_start", "validation")
def _val_opening_start(h):
    day = future_day()
    response = h.post_json("/api/bookings/", api_payload(day=day, start="07:45", end="09:00"))
    need_error(response, 400, "validation_error", "start before opening")
    need(len(get_results(h)) == 0, "invalid booking was stored")


@check("val_opening_end", "validation")
def _val_opening_end(h):
    day = future_day()
    response = h.post_json("/api/bookings/", api_payload(day=day, start="21:00", end="22:30"))
    need_error(response, 400, "validation_error", "end after closing")
    response = h.post_json("/api/bookings/", api_payload(day=day, start="22:00", end="22:30"))
    need_error(response, 400, "validation_error", "start at closing time")
    need(len(get_results(h)) == 0, "invalid booking was stored")


@check("val_open_boundaries", "validation")
def _val_open_boundaries(h):
    day = future_day()
    create_booking(h, room="atrium", day=day, start="08:00", end="08:30", title="Early boundary")
    create_booking(h, room="studio", day=day, start="21:30", end="22:00", title="Late boundary")
    need(len(get_results(h)) == 2,
         "boundary bookings 08:00-08:30 and 21:30-22:00 should both be accepted")


@check("val_duration_limits", "validation")
def _val_duration_limits(h):
    day = future_day()
    response = h.post_json("/api/bookings/", api_payload(day=day, start="18:00", end="18:15"))
    need_error(response, 400, "validation_error", "15 minute duration")
    response = h.post_json("/api/bookings/", api_payload(day=day, start="08:00", end="12:15"))
    need_error(response, 400, "validation_error", "255 minute duration")
    create_booking(h, room="atrium", day=day, start="08:00", end="12:00", title="Four hours exactly")
    need(len(get_results(h)) == 1, "exactly 240 minutes should be accepted")


@check("val_alignment", "validation")
def _val_alignment(h):
    day = future_day()
    response = h.post_json("/api/bookings/", api_payload(day=day, start="18:07", end="19:00"))
    need_error(response, 400, "validation_error", "start not on a quarter hour")
    response = h.post_json("/api/bookings/", api_payload(day=day, start="18:00", end="19:10"))
    need_error(response, 400, "validation_error", "end not on a quarter hour")
    weird = api_payload(day=day, start="18:00", end="19:00")
    weird["starts_at"] = local_dt(day, "18:00").replace(second=30).isoformat()
    response = h.post_json("/api/bookings/", weird)
    need_error(response, 400, "validation_error", "start has non-zero seconds")
    create_booking(h, room="atrium", day=day, start="18:15", end="19:00", title="Aligned")
    need(len(get_results(h)) == 1, "aligned booking should be accepted")


@check("val_same_local_day", "validation")
def _val_same_local_day(h):
    day = future_day()
    payload = api_payload(day=day, start="21:00", end="20:00")
    payload["ends_at"] = iso_local(day + timedelta(days=1), "01:00")
    response = h.post_json("/api/bookings/", payload)
    need_error(response, 400, "validation_error", "window crossing local midnight")
    need(len(get_results(h)) == 0, "cross-midnight booking was stored")


@check("val_past", "validation")
def _val_past(h):
    yesterday = TODAY - timedelta(days=1)
    response = h.post_json("/api/bookings/", api_payload(day=yesterday, start="18:00", end="20:00"))
    need_error(response, 400, "validation_error", "booking in the past")
    need(len(get_results(h)) == 0, "past booking was stored")


@check("val_details", "validation")
def _val_details(h):
    day = future_day()
    response = h.post_json("/api/bookings/", api_payload(day=day, title="   "))
    need_error(response, 400, "validation_error", "whitespace-only title")
    response = h.post_json("/api/bookings/", api_payload(day=day, title="x" * 121))
    need_error(response, 400, "validation_error", "over-long title")
    response = h.post_json("/api/bookings/", api_payload(day=day, organiser_name=""))
    need_error(response, 400, "validation_error", "empty organiser name")
    need(len(get_results(h)) == 0, "invalid details must not create a booking")


# ---------------------------------------------------------------------------
# Group: conflict - overlap semantics
# ---------------------------------------------------------------------------

@check("conf_exact_overlap", "conflict")
def _conf_exact_overlap(h):
    day = future_day()
    create_booking(h, room="atrium", day=day, start="18:00", end="20:00", title="First")
    response = h.post_json("/api/bookings/",
                           api_payload(room="atrium", day=day, start="18:00", end="20:00", title="Second"))
    need_error(response, 409, "slot_conflict", "identical slot same room")
    other = create_booking(h, room="studio", day=day, start="18:00", end="20:00", title="Other room")
    need(other["room"] == "studio", "same slot in a different room should be allowed")
    need(len(get_results(h, "?room=atrium")) == 1, "conflicting booking must not be stored")


@check("conf_partial_left", "conflict")
def _conf_partial_left(h):
    day = future_day()
    create_booking(h, day=day, start="18:00", end="20:00", title="Base")
    response = h.post_json("/api/bookings/",
                           api_payload(day=day, start="17:00", end="19:00", title="Overlap left"))
    need_error(response, 409, "slot_conflict", "new booking starts before and overlaps the base")
    need(len(get_results(h)) == 1, "conflicting booking must not be stored")


@check("conf_partial_right", "conflict")
def _conf_partial_right(h):
    day = future_day()
    create_booking(h, day=day, start="18:00", end="20:00", title="Base")
    response = h.post_json("/api/bookings/",
                           api_payload(day=day, start="19:00", end="21:00", title="Overlap right"))
    need_error(response, 409, "slot_conflict", "new booking starts inside and extends past the base")
    need(len(get_results(h)) == 1, "conflicting booking must not be stored")


@check("conf_contained", "conflict")
def _conf_contained(h):
    day = future_day()
    create_booking(h, day=day, start="18:30", end="19:00", title="Short")
    response = h.post_json("/api/bookings/",
                           api_payload(day=day, start="18:00", end="20:00", title="Wrapper"))
    need_error(response, 409, "slot_conflict", "new booking contains an existing short booking")
    need(len(get_results(h)) == 1, "conflicting booking must not be stored")


@check("conf_contains", "conflict")
def _conf_contains(h):
    day = future_day()
    create_booking(h, day=day, start="18:00", end="20:00", title="Long")
    response = h.post_json("/api/bookings/",
                           api_payload(day=day, start="17:00", end="21:00", title="Bigger"))
    need_error(response, 409, "slot_conflict", "new booking contains an existing long booking")
    response = h.post_json("/api/bookings/",
                           api_payload(day=day, start="19:00", end="19:30", title="Inside"))
    need_error(response, 409, "slot_conflict", "new booking is inside an existing booking")
    need(len(get_results(h)) == 1, "conflicting bookings must not be stored")


@check("conf_adjacent_allowed", "conflict")
def _conf_adjacent_allowed(h):
    day = future_day()
    create_booking(h, day=day, start="18:00", end="20:00", title="Centre")
    create_booking(h, day=day, start="20:00", end="21:00", title="After adjacent")
    create_booking(h, day=day, start="16:00", end="18:00", title="Before adjacent")
    need(len(get_results(h, "?room=atrium")) == 3, "touching bookings should all be stored")
    response = h.post_json("/api/bookings/",
                           api_payload(day=day, start="17:00", end="19:00", title="Bridge"))
    need_error(response, 409, "slot_conflict", "overlap after adjacent bookings exist")


@check("conf_cancelled_frees_slot", "conflict")
def _conf_cancelled_frees_slot(h):
    day = future_day()
    booking = create_booking(h, day=day, start="18:00", end="20:00", title="To cancel")
    response = h.post("/api/bookings/%s/cancel/" % booking["id"])
    need_status(response, 200, "cancel before rebooking")
    create_booking(h, room="atrium", day=day, start="18:30", end="19:30", title="Rebooked inside cancelled")
    rows = get_results(h, "?room=atrium")
    need(len(rows) == 1 and rows[0]["title"] == "Rebooked inside cancelled",
         "cancelled booking must stop blocking: %r" % (rows,))
    response = h.post_json("/api/bookings/",
                           api_payload(day=day, start="18:00", end="20:00", title="Overlap new"))
    need_error(response, 409, "slot_conflict", "the new active booking must now block the slot")


# ---------------------------------------------------------------------------
# Group: reschedule - PATCH semantics and conflict handling
# ---------------------------------------------------------------------------

@check("resched_happy", "reschedule")
def _resched_happy(h):
    day = future_day()
    booking = create_booking(h, room="atrium", day=day, start="18:00", end="20:00", title="Move me")
    new_day = day + timedelta(days=1)
    response = h.patch_json("/api/bookings/%s/" % booking["id"], {
        "starts_at": iso_local(new_day, "10:00"), "ends_at": iso_local(new_day, "11:30")})
    need_status(response, 200, "PATCH reschedule to a free slot")
    moved = body_json(response)
    need(parse_utc(moved["starts_at"]) == utc_of(new_day, "10:00"), "rescheduled starts_at mismatch")
    need(parse_utc(moved["ends_at"]) == utc_of(new_day, "11:30"), "rescheduled ends_at mismatch")
    create_booking(h, room="atrium", day=day, start="18:00", end="20:00", title="Old slot freed")
    response = h.post_json("/api/bookings/",
                           api_payload(room="atrium", day=new_day, start="10:00", end="11:30", title="Target busy"))
    need_error(response, 409, "slot_conflict", "the new target slot must block")


@check("resched_conflict", "reschedule")
def _resched_conflict(h):
    day = future_day()
    a = create_booking(h, day=day, start="10:00", end="12:00", title="A")
    create_booking(h, day=day, start="14:00", end="16:00", title="B")
    response = h.patch_json("/api/bookings/%s/" % a["id"], {
        "starts_at": iso_local(day, "14:00"), "ends_at": iso_local(day, "16:00")})
    need_error(response, 409, "slot_conflict", "reschedule onto another booking")
    got = body_json(h.get("/api/bookings/%s/" % a["id"]))
    need(parse_utc(got["starts_at"]) == utc_of(day, "10:00")
         and parse_utc(got["ends_at"]) == utc_of(day, "12:00"),
         "failed reschedule must leave the booking unchanged")
    response = h.patch_json("/api/bookings/%s/" % a["id"], {
        "starts_at": iso_local(day, "15:00"), "ends_at": iso_local(day, "17:00")})
    need_error(response, 409, "slot_conflict", "reschedule partially overlapping another booking")


@check("resched_self_overlap_ok", "reschedule")
def _resched_self_overlap_ok(h):
    day = future_day()
    a = create_booking(h, day=day, start="10:00", end="12:00", title="A")
    response = h.patch_json("/api/bookings/%s/" % a["id"], {
        "starts_at": iso_local(day, "10:00"), "ends_at": iso_local(day, "12:00")})
    need_status(response, 200, "re-issuing the same window")
    response = h.patch_json("/api/bookings/%s/" % a["id"], {
        "starts_at": iso_local(day, "11:00"), "ends_at": iso_local(day, "13:00")})
    need_status(response, 200, "moving a booking so it overlaps its own old window")
    got = body_json(h.get("/api/bookings/%s/" % a["id"]))
    need(parse_utc(got["starts_at"]) == utc_of(day, "11:00"),
         "self-overlapping move was not applied")


@check("resched_validation", "reschedule")
def _resched_validation(h):
    day = future_day()
    a = create_booking(h, day=day, start="10:00", end="12:00", title="A")
    response = h.patch_json("/api/bookings/%s/" % a["id"], {
        "starts_at": iso_local(day, "21:00"), "ends_at": iso_local(day, "22:30")})
    need_error(response, 400, "validation_error", "reschedule ending after closing")
    past_day = TODAY - timedelta(days=1)
    response = h.patch_json("/api/bookings/%s/" % a["id"], {
        "starts_at": iso_local(past_day, "18:00"), "ends_at": iso_local(past_day, "20:00")})
    need_error(response, 400, "validation_error", "reschedule into the past")
    response = h.patch_json("/api/bookings/%s/" % a["id"], {
        "starts_at": iso_local(day, "18:07"), "ends_at": iso_local(day, "19:00")})
    need_error(response, 400, "validation_error", "reschedule off the quarter hour")
    got = body_json(h.get("/api/bookings/%s/" % a["id"]))
    need(parse_utc(got["starts_at"]) == utc_of(day, "10:00"),
         "failed reschedules must leave the booking unchanged")


@check("resched_cancelled_terminal", "reschedule")
def _resched_cancelled_terminal(h):
    day = future_day()
    a = create_booking(h, day=day, start="10:00", end="12:00", title="A")
    need_status(h.post("/api/bookings/%s/cancel/" % a["id"]), 200, "cancel before reschedule")
    next_day = day + timedelta(days=1)
    response = h.patch_json("/api/bookings/%s/" % a["id"], {
        "starts_at": iso_local(next_day, "10:00"), "ends_at": iso_local(next_day, "11:00")})
    need_error(response, 409, "booking_cancelled", "rescheduling a cancelled booking")
    got = body_json(h.get("/api/bookings/%s/" % a["id"]))
    need(got.get("status") == "cancelled", "cancelled booking status must not change")
    need(parse_utc(got["starts_at"]) == utc_of(day, "10:00"),
         "cancelled booking times must not change")


@check("resched_partial_fields", "reschedule")
def _resched_partial_fields(h):
    day = future_day()
    a = create_booking(h, day=day, start="10:00", end="11:00", title="A")
    response = h.patch_json("/api/bookings/%s/" % a["id"], {"ends_at": iso_local(day, "12:00")})
    need_status(response, 200, "PATCH with only ends_at")
    moved = body_json(response)
    need(parse_utc(moved["starts_at"]) == utc_of(day, "10:00"), "omitted starts_at must be kept")
    need(parse_utc(moved["ends_at"]) == utc_of(day, "12:00"), "provided ends_at must be applied")
    create_booking(h, day=day, start="12:00", end="13:00", title="B")
    response = h.patch_json("/api/bookings/%s/" % a["id"], {"ends_at": iso_local(day, "12:30")})
    need_error(response, 409, "slot_conflict", "partial reschedule into a conflict")
    response = h.patch_json("/api/bookings/%s/" % a["id"], {"starts_at": iso_local(day, "09:00")})
    need_status(response, 200, "PATCH with only starts_at")
    moved = body_json(response)
    need(parse_utc(moved["starts_at"]) == utc_of(day, "09:00")
         and parse_utc(moved["ends_at"]) == utc_of(day, "12:00"),
         "partial starts_at move must keep ends_at")


# ---------------------------------------------------------------------------
# Group: series - weekly recurrence, DST and atomicity
# ---------------------------------------------------------------------------

@check("series_create", "series")
def _series_create(h):
    day = stable_start(4)
    response = h.post_json("/api/series/", series_payload(
        day=day, duration_minutes=90, occurrences=4, title="Choir practice"))
    need_status(response, 201, "POST /api/series/")
    body = body_json(response)
    need(isinstance(body, dict) and isinstance(body.get("series"), dict)
         and isinstance(body.get("bookings"), list),
         "series response must contain a series object and a bookings list")
    series = body["series"]
    bookings = body["bookings"]
    need(len(bookings) == 4, "expected 4 occurrence bookings, got %d" % len(bookings))
    need(all(b.get("series_id") == series.get("id") for b in bookings),
         "every occurrence must carry series_id")
    need(len({b["id"] for b in bookings}) == 4, "occurrence ids must be distinct")
    for i, booking in enumerate(bookings):
        want_start = utc_of(day + timedelta(days=7 * i), "18:00")
        need(parse_utc(booking["starts_at"]) == want_start,
             "occurrence %d starts_at %r != %s" % (i, booking.get("starts_at"), want_start.isoformat()))
        need(parse_utc(booking["ends_at"]) == want_start + timedelta(minutes=90),
             "occurrence %d ends_at mismatch" % i)
    need(int(series.get("occurrences", 0)) == 4, "series.occurrences should be 4")
    need(series.get("start_date") == day.isoformat(),
         "series.start_date mismatch: %r" % series.get("start_date"))
    need(str(series.get("start_time", ""))[:5] == "18:00",
         "series.start_time should be 18:00: %r" % series.get("start_time"))
    listed = body_json(h.get("/api/series/")) or {}
    need(any(s.get("id") == series.get("id") for s in listed.get("results", [])),
         "created series missing from GET /api/series/")
    need(len(get_results(h, "?room=atrium")) == 4,
         "expected the 4 series bookings in GET /api/bookings/")


@check("series_dst_wallclock", "series")
def _series_dst_wallclock(h):
    transition = next_spring_transition(TODAY)
    day = transition - timedelta(days=9)  # Friday before the spring-forward Sunday
    response = h.post_json("/api/series/", series_payload(
        room="studio", day=day, start_time="18:00", duration_minutes=60,
        occurrences=4, title="DST choir"))
    need_status(response, 201, "POST /api/series/ across the DST transition")
    bookings = (body_json(response) or {}).get("bookings") or []
    need(len(bookings) == 4, "expected 4 occurrences across the DST transition")
    offsets = set()
    for i, booking in enumerate(bookings):
        occurrence_day = day + timedelta(days=7 * i)
        start = parse_utc(booking["starts_at"])
        local = start.astimezone(VENUE)
        need(local.strftime("%H:%M") == "18:00",
             "occurrence %d (%s) must keep the 18:00 local wall-clock start, got %s"
             % (i, occurrence_day.isoformat(), local.strftime("%Y-%m-%d %H:%M %Z")))
        need(start == utc_of(occurrence_day, "18:00"),
             "occurrence %d UTC instant is wrong: %s" % (i, booking.get("starts_at")))
        offsets.add(local.utcoffset())
    need(len(offsets) == 2,
         "the test window should straddle the DST transition (offsets seen: %r)" % (offsets,))


@check("series_atomic_conflict", "series")
def _series_atomic_conflict(h):
    day = stable_start(4)
    create_booking(h, room="atrium", day=day + timedelta(days=14), start="18:00", end="19:30",
                   title="Blocker")
    before_bookings = len(get_results(h, "?include_cancelled=1"))
    before_series = len((body_json(h.get("/api/series/")) or {}).get("results", []))
    response = h.post_json("/api/series/", series_payload(
        room="atrium", day=day, duration_minutes=90, occurrences=4, title="Blocked series"))
    need_error(response, 409, "slot_conflict", "series with one conflicting occurrence")
    after_bookings = len(get_results(h, "?include_cancelled=1"))
    after_series = len((body_json(h.get("/api/series/")) or {}).get("results", []))
    need(after_bookings == before_bookings,
         "failed series must not leave bookings behind (%d -> %d)" % (before_bookings, after_bookings))
    need(after_series == before_series,
         "failed series must not leave a series row behind (%d -> %d)" % (before_series, after_series))


@check("series_atomic_validation", "series")
def _series_atomic_validation(h):
    day = stable_start(4)
    response = h.post_json("/api/series/", series_payload(
        room="atrium", day=day, start_time="21:30", duration_minutes=60, occurrences=3,
        title="Too late series"))
    need_error(response, 400, "validation_error", "series occurrence ends after closing")
    need(len(get_results(h, "?include_cancelled=1")) == 0,
         "invalid series must not create bookings")
    need(len((body_json(h.get("/api/series/")) or {}).get("results", [])) == 0,
         "invalid series must not create a series row")


@check("series_params_validation", "series")
def _series_params_validation(h):
    day = stable_start(4)
    for overrides in ({"occurrences": 1}, {"occurrences": 13},
                      {"duration_minutes": 25}, {"duration_minutes": 250},
                      {"duration_minutes": 40}):
        payload = series_payload(room="atrium", day=day, duration_minutes=90, occurrences=4,
                                 title="Bad params")
        payload.update(overrides)
        response = h.post_json("/api/series/", payload)
        need_error(response, 400, "validation_error", "series params %r" % (overrides,))
    need(len(get_results(h, "?include_cancelled=1")) == 0,
         "invalid series params must not create bookings")
    response = h.post_json("/api/series/", series_payload(
        room="atrium", day=day, start_time="07:30", duration_minutes=60, occurrences=2,
        title="Before opening"))
    need_error(response, 400, "validation_error", "series starting before opening")
    need(len((body_json(h.get("/api/series/")) or {}).get("results", [])) == 0,
         "invalid series must not create a series row")

# ---------------------------------------------------------------------------
# Group: regression - the starter's visible tests must stay intact and green
# ---------------------------------------------------------------------------

@check("regression_visible_tests_intact", "regression")
def _regression_visible_tests_intact(h):
    info = h.visible_test
    need(info.get("exists"),
         "bookings/tests/test_baseline.py is missing - the starter's 16 visible tests must be kept")
    need(info.get("matches"),
         "bookings/tests/test_baseline.py was modified (sha256 %s, expected %s); keep the starter "
         "tests byte-identical and put your own tests in a new file"
         % (info.get("sha256"), VISIBLE_TEST_SHA256))


@check("regression_visible_suite_green", "regression")
def _regression_visible_suite_green(h):
    suite = h.suite or {}
    output = suite.get("output") or ""
    need(suite.get("rc") == 0,
         "python manage.py test exited %r: %s" % (suite.get("rc"), output[-400:]))
    match = re.search(r"Ran (\d+) tests?", output)
    need(match is not None,
         "could not find 'Ran N tests' in manage.py test output: %s" % output[-300:])
    need(int(match.group(1)) >= VISIBLE_TEST_MIN_COUNT,
         "manage.py test ran only %s tests; expected at least %d"
         % (match.group(1), VISIBLE_TEST_MIN_COUNT))
    need("OK" in output, "manage.py test did not finish OK: %s" % output[-300:])


# ---------------------------------------------------------------------------
# Group: concurrency - threads against one server, and four separate server processes
# ---------------------------------------------------------------------------

@check("conc_create_storm", "concurrency")
def _conc_create_storm(h):
    day = future_day()
    payloads = [api_payload(day=day, start="18:00", end="20:00",
                            title="Storm %d %s" % (i, RUN_TAG)) for i in range(5)]
    clients = make_clients(5)
    with SleepTrigger("INSERT", 0.5):
        results = run_threads([
            (lambda c=c, p=p: _response_dict(c.post_json("/api/bookings/", p)))
            for c, p in zip(clients, payloads)
        ])
    _need_one_winner(results, "5 concurrent identical creates")
    rows = get_results(h, "?room=atrium")
    need(len(rows) == 1,
         "exactly one booking should exist after the create storm, found %d" % len(rows))


@check("conc_create_overlapping", "concurrency")
def _conc_create_overlapping(h):
    day = future_day()
    windows = [("17:00", "19:30"), ("17:30", "20:00"), ("18:00", "20:00"), ("18:30", "19:30")]
    payloads = [api_payload(day=day, start=start, end=end,
                            title="Overlap %d %s" % (i, RUN_TAG))
                for i, (start, end) in enumerate(windows)]
    clients = make_clients(4)
    with SleepTrigger("INSERT", 0.5):
        results = run_threads([
            (lambda c=c, p=p: _response_dict(c.post_json("/api/bookings/", p)))
            for c, p in zip(clients, payloads)
        ])
    _need_one_winner(results, "4 concurrent overlapping creates")
    need(len(get_results(h, "?room=atrium")) == 1,
         "only one overlapping booking may survive")


@check("conc_reschedule_same_slot", "concurrency")
def _conc_reschedule_same_slot(h):
    day = future_day()
    a = create_booking(h, room="atrium", day=day, start="08:00", end="10:00", title="A")
    b = create_booking(h, room="atrium", day=day, start="10:00", end="12:00", title="B")
    target = {"starts_at": iso_local(day, "18:00"), "ends_at": iso_local(day, "20:00")}
    clients = make_clients(2)
    with SleepTrigger("UPDATE", 0.5):
        results = run_threads([
            (lambda c=clients[0], i=a["id"]: _response_dict(c.patch_json("/api/bookings/%s/" % i, target))),
            (lambda c=clients[1], i=b["id"]: _response_dict(c.patch_json("/api/bookings/%s/" % i, target))),
        ])
    _need_one_winner(results, "2 concurrent reschedules to the same target slot")
    rows = get_results(h, "?room=atrium")
    at_target = [r for r in rows if parse_utc(r["starts_at"]) == utc_of(day, "18:00")]
    need(len(at_target) == 1,
         "exactly one booking should occupy the target slot, found %d" % len(at_target))
    need(len(rows) == 2, "rescheduling must not create or delete bookings")


@check("conc_different_rooms", "concurrency")
def _conc_different_rooms(h):
    day = future_day()
    payloads = [
        api_payload(room="atrium", day=day, start="18:00", end="20:00", title="Atrium 1 %s" % RUN_TAG),
        api_payload(room="atrium", day=day, start="18:00", end="20:00", title="Atrium 2 %s" % RUN_TAG),
        api_payload(room="studio", day=day, start="18:00", end="20:00", title="Studio 1 %s" % RUN_TAG),
        api_payload(room="studio", day=day, start="18:00", end="20:00", title="Studio 2 %s" % RUN_TAG),
    ]
    clients = make_clients(4)
    with SleepTrigger("INSERT", 0.5):
        results = run_threads([
            (lambda c=c, p=p: _response_dict(c.post_json("/api/bookings/", p)))
            for c, p in zip(clients, payloads)
        ])
    errors = [r.get("error") for r in results if r.get("error")]
    need(not errors, "concurrent creates raised: %r" % errors[:3])
    statuses = [r.get("status") for r in results]
    need(not any(s is not None and s >= 500 for s in statuses), "5xx under concurrency: %r" % statuses)
    need(statuses.count(201) == 2 and statuses.count(409) == 2,
         "expected one winner per room (2x201 + 2x409), got %r" % statuses)
    for r in results:
        if r.get("status") == 409:
            code = ((r.get("json") or {}).get("error") or {}).get("code")
            need(code == "slot_conflict", "losing 409 must carry slot_conflict, got %r" % code)
    need(len(get_results(h, "?room=atrium")) == 1, "atrium should have exactly one booking")
    need(len(get_results(h, "?room=studio")) == 1, "studio should have exactly one booking")


@check("conc_multiprocess_create", "concurrency")
def _conc_multiprocess_create(h):
    """Four independent runserver processes race for the same slot.

    An in-process mutex passes the threaded checks but cannot coordinate these
    four OS processes; a DB-level mechanism can.
    """
    day = future_day()
    servers = []
    try:
        for i in range(4):
            server = CandidateServer(h.repo, h.server_env, label="mp%d" % i)
            server.start()
            servers.append(server)
        clients = []
        for server in servers:
            client = HttpClient(server.base_url)
            client.ensure_csrf()
            clients.append(client)
        payloads = [api_payload(day=day, start="18:00", end="20:00",
                                title="MP %d %s" % (i, RUN_TAG)) for i in range(4)]
        with SleepTrigger("INSERT", 0.8):
            results = run_threads([
                (lambda c=c, p=p: _response_dict(c.post_json("/api/bookings/", p)))
                for c, p in zip(clients, payloads)
            ])
        _need_one_winner(results, "4 separate server processes, concurrent creates")
        need(len(get_results(h, "?room=atrium")) == 1,
             "exactly one booking should exist after the multi-process storm")
    finally:
        for server in servers:
            server.stop()


# ---------------------------------------------------------------------------
# PostgreSQL bootstrap / database preparation / runner
# ---------------------------------------------------------------------------

def start_pgserver_if_needed():
    """If PGHOST is unset, start a throwaway PostgreSQL 16 via pgserver."""
    if os.environ.get("PGHOST"):
        return None
    try:
        import pgserver
    except Exception:
        print(
            "PGHOST is not set and pgserver is not installed.\n"
            "Start PostgreSQL yourself, e.g.:\n"
            "  cd initial && docker compose up -d\n"
            "  export PGHOST=127.0.0.1 PGPORT=5432 PGUSER=slotwise PGPASSWORD=slotwise PGDATABASE=slotwise\n"
            "or:  pip install -r initial/requirements-dev.txt   # enables pgserver auto-start",
            file=sys.stderr,
        )
        return None

    from urllib.parse import parse_qs, urlparse

    pgdata = tempfile.mkdtemp(prefix="slotwise_verifier_pg_")
    server = pgserver.get_server(pgdata, cleanup_mode="stop")
    uri = server.get_uri()
    parsed = urlparse(uri)
    host = parse_qs(parsed.query).get("host", [""])[0]
    info = server.get_postmaster_info()
    port = int(getattr(info, "port", 5432) or 5432)
    os.environ["PGHOST"] = host
    os.environ["PGPORT"] = str(port)
    os.environ["PGUSER"] = parsed.username or "postgres"
    os.environ["PGPASSWORD"] = ""
    print("[verifier] PGHOST unset: started bundled pgserver (port %s)" % port)
    return server


def recreate_database(db_name):
    """Drop and recreate the dedicated verifier database via a psycopg admin connection."""
    import psycopg

    host = os.environ.get("PGHOST", "127.0.0.1")
    port = int(os.environ.get("PGPORT", "5432"))
    user = os.environ.get("PGUSER", "slotwise")
    password = os.environ.get("PGPASSWORD", "slotwise")
    admin_db = os.environ.get("VERIFIER_ADMIN_DB", "postgres")

    if not re.fullmatch(r"[A-Za-z0-9_]+", db_name):
        raise SystemExit("unsafe VERIFIER_DB_NAME: %r" % db_name)

    with psycopg.connect(host=host, port=port, user=user, password=password,
                         dbname=admin_db, autocommit=True) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = %s AND pid <> pg_backend_pid()",
            (db_name,),
        )
        conn.execute('DROP DATABASE IF EXISTS "' + db_name + '"')
        conn.execute('CREATE DATABASE "' + db_name + '"')


def run_manage(repo, env, args, timeout=300):
    """Run a candidate management command in a subprocess (never import candidate code)."""
    return subprocess.run(
        [sys.executable, "manage.py"] + list(args),
        cwd=str(repo), env=env, capture_output=True, text=True, timeout=timeout,
    )


def visible_test_info(repo):
    path = Path(repo) / "bookings" / "tests" / "test_baseline.py"
    info = {"exists": False, "sha256": None, "matches": False}
    if path.exists():
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        info.update(exists=True, sha256=digest, matches=(digest == VISIBLE_TEST_SHA256))
    return info


def main(argv=None):
    parser = argparse.ArgumentParser(description="Slotwise independent acceptance verifier")
    parser.add_argument("--repo", default=None,
                        help="candidate workspace (contains manage.py); required unless --list")
    parser.add_argument("--json-out", default=None, help="write a machine-readable report here")
    parser.add_argument("--only", default=None,
                        help="comma-separated check ids or prefixes to run")
    parser.add_argument("--list", action="store_true", help="list check ids and exit")
    args = parser.parse_args(argv)

    if args.list:
        for item in CHECKS:
            print("%-12s %s" % (item["group"], item["id"]))
        print("total %d" % len(CHECKS))
        return 0

    if not args.repo:
        parser.error("--repo is required (except with --list)")

    repo = Path(args.repo).expanduser().resolve()
    if not (repo / "manage.py").exists():
        print("error: %s does not look like the Slotwise workspace (no manage.py)" % repo,
              file=sys.stderr)
        return 2

    selected = CHECKS
    if args.only is not None:
        prefixes = tuple(p.strip() for p in args.only.split(",") if p.strip())
        if not prefixes:
            print("error: --only was given but selected no check ids", file=sys.stderr)
            return 2
        unmatched = [p for p in prefixes
                     if not any(c["id"].startswith(p) for c in CHECKS)]
        if unmatched:
            print("error: --only matched no checks for: " + ", ".join(unmatched), file=sys.stderr)
            return 2
        selected = [c for c in CHECKS if c["id"].startswith(prefixes)]
        if not selected:
            print("error: --only selected zero checks", file=sys.stderr)
            return 2

    db_name = os.environ.get("VERIFIER_DB_NAME", "slotwise_verify")

    print("=" * 72)
    print("Slotwise independent acceptance verifier (ClawHunt #18776)")
    print("candidate: %s" % repo)
    print("database:  %s" % db_name)
    print("mode:      subprocess server + real TCP HTTP (verifier never imports candidate code)")
    print("=" * 72)

    t0 = time.time()
    pgserver_handle = start_pgserver_if_needed()  # noqa: F841 - kept alive for the run

    os.environ["PGDATABASE"] = db_name
    env = os.environ.copy()
    env["PGDATABASE"] = db_name
    env["DJANGO_DEBUG"] = "0"
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    global ACTIVE_BASE_URL
    server = None
    try:
        try:
            recreate_database(db_name)
        except Exception:
            traceback.print_exc()
            print("VERIFIER SETUP FAILED (could not create the verifier database)")
            return 2

        migrate = run_manage(repo, env, ["migrate", "--noinput"])
        if migrate.returncode != 0:
            print((migrate.stdout or "")[-1500:])
            print((migrate.stderr or "")[-1500:])
            print("VERIFIER SETUP FAILED (manage.py migrate exited %s)" % migrate.returncode)
            return 2

        seed = run_manage(repo, env, ["seed_demo"])
        if seed.returncode != 0:
            print((seed.stdout or "")[-800:])
            print((seed.stderr or "")[-800:])
            print("VERIFIER SETUP FAILED (manage.py seed_demo exited %s)" % seed.returncode)
            return 2

        try:
            suite = run_manage(repo, env, ["test", "--noinput"], timeout=420)
            suite_result = {
                "rc": suite.returncode,
                "output": (suite.stdout or "") + (suite.stderr or ""),
            }
        except subprocess.TimeoutExpired:
            suite_result = {"rc": -9, "output": "manage.py test timed out after 420s"}
        visible_info = visible_test_info(repo)
        print("[verifier] manage.py test exit=%s (visible tests are also hash-checked)"
              % suite_result["rc"])

        server = CandidateServer(repo, env, label="main")
        server.start()
        ACTIVE_BASE_URL = server.base_url
        print("[verifier] candidate server subprocess: %s (pid %s)" % (server.base_url, server.proc.pid))

        import django
        print("python %s, Django %s" % (sys.version.split()[0], django.get_version()))
        print("checks: %d" % len(selected))

        h = Harness(repo, server.base_url, env)
        h.suite = suite_result
        h.visible_test = visible_info

        results = []
        for item in selected:
            started = time.time()
            passed = True
            message = ""
            try:
                h.reset()
                item["fn"](h)
            except CheckFailure as exc:
                passed = False
                message = str(exc)
            except Exception as exc:
                passed = False
                message = "%s: %s" % (type(exc).__name__, exc)
            duration = time.time() - started
            results.append({
                "id": item["id"],
                "group": item["group"],
                "passed": passed,
                "duration_s": round(duration, 3),
                "message": "" if passed else message[:1000],
            })
            line = "%s %-30s %-11s %6.2fs" % (
                "PASS" if passed else "FAIL", item["id"], item["group"], duration)
            if not passed:
                line += "  " + message[:500].replace("\n", " ")
            print(line)
            sys.stdout.flush()

        passed_count = sum(1 for item in results if item["passed"])
        total = len(results)
        result = "PASS" if passed_count == total else "FAIL"
        elapsed = time.time() - t0
        print("=" * 72)
        print("TOTAL %d  PASS %d  FAIL %d  |  RESULT: %s  (%.1fs)"
              % (total, passed_count, total - passed_count, result, elapsed))
        print("=" * 72)

        report = {
            "benchmark": "clawhunt-18776-slotwise-django-postgres-bugfix",
            "repo": str(repo),
            "result": result,
            "total": total,
            "passed": passed_count,
            "failed": total - passed_count,
            "duration_s": round(elapsed, 2),
            "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "isolation": "subprocess runserver + real TCP HTTP; verifier never imports candidate code",
            "run_tag": RUN_TAG,
            "checks": results,
        }
        if args.json_out:
            Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.json_out).write_text(json.dumps(report, indent=2) + chr(10), encoding="utf-8")

        return 0 if result == "PASS" else 1
    finally:
        if server is not None:
            server.stop()


if __name__ == "__main__":
    raise SystemExit(main())
