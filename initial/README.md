# Slotwise — starter workspace

A small Django 5.2 + PostgreSQL 16 room-booking service for a community
makerspace.  Three rooms (`atrium`, `studio`, `workshop`) can be booked over
a server-rendered web UI and a JSON API; weekly recurring bookings can be
created through the API.

This is the **starter workspace** for a bug-fix task.  The happy path works
and the starter's own tests pass, but the service does not fully honour the
contract in [`docs/API.md`](docs/API.md).  Read the task statement
(`problem.md` in the package root) first.

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt          # Django, psycopg, pgserver (local Postgres)

# Option A — local PostgreSQL via pgserver (no Docker needed)
eval "$(python scripts/dev_postgres.py --export)"
python manage.py migrate
python manage.py seed_demo
python manage.py test                        # visible happy-path tests
python manage.py runserver 127.0.0.1:8000

# Option B — Docker
docker compose up -d
export PGHOST=127.0.0.1 PGPORT=5432 PGUSER=slotwise PGPASSWORD=slotwise PGDATABASE=slotwise
python manage.py migrate && python manage.py seed_demo
```

Settings read the usual `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`,
`PGDATABASE` environment variables; defaults match the docker-compose service.

## Layout

| Path | What it is |
|---|---|
| `slotwise/` | Django project settings, root URLs, WSGI |
| `bookings/models.py` | `Room`, `Booking`, `BookingSeries` |
| `bookings/services.py` | booking rules (validation, conflicts, series) |
| `bookings/api.py` | JSON API (see `docs/API.md`) |
| `bookings/pages.py` + `templates/` | rooms index, day view, booking form |
| `bookings/management/commands/seed_demo.py` | creates the three rooms (idempotent) |
| `bookings/tests/test_baseline.py` | visible happy-path tests (all pass on starter) |
| `docs/API.md` | **normative** behaviour contract |
| `scripts/dev_postgres.py` | pgserver helper for machines without Docker |

## Useful commands

```bash
python manage.py shell -c "from bookings.models import Booking; print(Booking.objects.count())"
curl -s http://127.0.0.1:8000/api/bookings/ | python -m json.tool
```

The demo data is synthetic (rooms only).  Emails such as `@example.test` are
reserved names, never real addresses.
