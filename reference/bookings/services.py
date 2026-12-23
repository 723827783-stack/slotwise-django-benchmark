"""Domain services for Slotwise.

Both the JSON API (api.py) and the server-rendered pages (pages.py) delegate
the booking rules to this module, so that every entry point is supposed to
behave the same way.  Timestamps are stored in UTC; the venue's local
timezone is settings.TIME_ZONE.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone as dj_timezone

from .models import Booking, BookingSeries, Room

VENUE_TZ = ZoneInfo(settings.TIME_ZONE)

OPENING_TIME = time(8, 0)
CLOSING_TIME = time(22, 0)
MIN_DURATION_MINUTES = 30
MAX_DURATION_MINUTES = 240
SLOT_STEP_MINUTES = 15
MIN_OCCURRENCES = 2
MAX_OCCURRENCES = 12


class ServiceError(Exception):
    """A domain error that the HTTP layer turns into an error response."""

    def __init__(self, code, message, fields=None, status=400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.fields = fields or {}
        self.status = status


def _invalid(field, message):
    return ServiceError("validation_error", message, {field: message}, status=400)


def _conflict():
    return ServiceError(
        "slot_conflict",
        "That time overlaps an existing booking in this room.",
        status=409,
    )


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------

def local_wall_to_utc(day, clock):
    """Turn a venue-local wall-clock date/time into an aware UTC datetime."""
    return datetime.combine(day, clock, tzinfo=VENUE_TZ).astimezone(dt_timezone.utc)


def to_venue_local(value):
    """Return an aware datetime expressed in the venue timezone."""
    return value.astimezone(VENUE_TZ)


def parse_local_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise _invalid("date", "Enter a date in YYYY-MM-DD format.")
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _invalid("date", "Enter a date in YYYY-MM-DD format.")


def parse_local_time(value, field="start_time"):
    if isinstance(value, time):
        return value
    if not isinstance(value, str):
        raise _invalid(field, "Enter a time in HH:MM format.")
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", value.strip())
    if not match:
        raise _invalid(field, "Enter a time in HH:MM format.")
    hour, minute = int(match.group(1)), int(match.group(2))
    second = int(match.group(3) or 0)
    try:
        return time(hour, minute, second)
    except ValueError:
        raise _invalid(field, "Enter a time in HH:MM format.")


def parse_timestamp(value, field):
    """Parse an ISO-8601 timestamp.

    Timestamps with an explicit offset are converted to UTC.  Timestamps
    without an offset are venue-local wall-clock times.
    """
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            raise _invalid(field, "Enter an ISO-8601 datetime.")
    else:
        raise _invalid(field, "Enter an ISO-8601 datetime.")

    if parsed.tzinfo is None:
        parsed = local_wall_to_utc(parsed.date(), parsed.time())
    return parsed.astimezone(dt_timezone.utc)


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def _clean_text(payload, field, max_length, label):
    value = payload.get(field)
    if not isinstance(value, str) or not value.strip():
        raise _invalid(field, "%s is required." % label)
    value = value.strip()
    if len(value) > max_length:
        raise _invalid(field, "%s is limited to %d characters." % (label, max_length))
    return value


def _clean_email(payload):
    value = payload.get("organiser_email")
    if not isinstance(value, str) or not value.strip():
        raise _invalid("organiser_email", "organiser_email is required.")
    value = value.strip()
    try:
        validate_email(value)
    except DjangoValidationError:
        raise _invalid("organiser_email", "Enter a valid email address.")
    return value


def _clean_int(payload, field):
    value = payload.get(field)
    if isinstance(value, bool):
        raise _invalid(field, "Enter a whole number.")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    raise _invalid(field, "Enter a whole number.")


def _clean_details(payload):
    return {
        "title": _clean_text(payload, "title", 120, "title"),
        "organiser_name": _clean_text(payload, "organiser_name", 120, "organiser_name"),
        "organiser_email": _clean_email(payload),
    }


def _resolve_room(slug):
    if not isinstance(slug, str) or not slug.strip():
        raise _invalid("room", "Choose a room.")
    try:
        return Room.objects.get(slug=slug.strip())
    except Room.DoesNotExist:
        raise _invalid("room", "Unknown room.")


def _lock_room(slug):
    """Resolve a room and take its row lock (call inside transaction.atomic)."""
    if not isinstance(slug, str) or not slug.strip():
        raise _invalid("room", "Choose a room.")
    try:
        return Room.objects.select_for_update().get(slug=slug.strip())
    except Room.DoesNotExist:
        raise _invalid("room", "Unknown room.")


def _lock_room_by_id(room_id):
    """Take the row lock of a room by primary key (call inside transaction.atomic)."""
    try:
        return Room.objects.select_for_update().get(pk=room_id)
    except Room.DoesNotExist:
        raise ServiceError("not_found", "Booking not found.", status=404)


def validate_window(start, end, *, now=None):
    """Check a booking window against the venue's booking rules."""
    if end <= start:
        raise _invalid("ends_at", "The booking must end after it starts.")

    local_start = start.astimezone(VENUE_TZ)
    local_end = end.astimezone(VENUE_TZ)

    if local_start.date() != local_end.date():
        raise _invalid("ends_at", "A booking must start and end on the same local date.")
    if local_start.time() < OPENING_TIME:
        raise _invalid("starts_at", "Bookings must start at or after 08:00 local time.")
    if local_end.time() > CLOSING_TIME:
        raise _invalid("ends_at", "Bookings must end at or before 22:00 local time.")

    duration_minutes = (end - start).total_seconds() / 60.0
    if duration_minutes < MIN_DURATION_MINUTES:
        raise _invalid("ends_at", "A booking must last at least 30 minutes.")
    if duration_minutes > MAX_DURATION_MINUTES:
        raise _invalid("ends_at", "A booking may last at most 4 hours.")

    for value, field in ((local_start, "starts_at"), (local_end, "ends_at")):
        if value.minute % SLOT_STEP_MINUTES or value.second or value.microsecond:
            raise _invalid(field, "Start and end must fall on a 15-minute boundary.")

    if now is None:
        now = dj_timezone.now()
    if start <= now:
        raise _invalid("starts_at", "Bookings must start in the future.")


def find_conflict(room, start, end, exclude_pk=None):
    """Return an active booking that overlaps [start, end), if there is one."""
    candidates = Booking.objects.filter(
        room=room,
        status=Booking.Status.CONFIRMED,
        starts_at__lt=end,
        ends_at__gt=start,
    )
    if exclude_pk is not None:
        candidates = candidates.exclude(pk=exclude_pk)
    return candidates.order_by("starts_at", "id").first()


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def create_booking(payload):
    """Create one confirmed booking from an API-shaped payload."""
    details = _clean_details(payload)
    start = parse_timestamp(payload.get("starts_at"), "starts_at")
    end = parse_timestamp(payload.get("ends_at"), "ends_at")
    validate_window(start, end)

    # Serialise concurrent writers for this room: the room row lock is held
    # until the overlap check and the insert have committed.
    with transaction.atomic():
        room = _lock_room(payload.get("room"))
        if find_conflict(room, start, end) is not None:
            raise _conflict()
        return Booking.objects.create(
            room=room,
            title=details["title"],
            organiser_name=details["organiser_name"],
            organiser_email=details["organiser_email"],
            starts_at=start,
            ends_at=end,
        )


def reschedule_booking(booking_id, payload):
    """Move an existing booking to new start/end times."""
    with transaction.atomic():
        try:
            current = Booking.objects.only("id", "room_id").get(pk=booking_id)
        except Booking.DoesNotExist:
            raise ServiceError("not_found", "Booking not found.", status=404)

        room = _lock_room_by_id(current.room_id)
        booking = (
            Booking.objects.select_for_update()
            .select_related("room")
            .get(pk=booking_id)
        )

        if booking.status == Booking.Status.CANCELLED:
            raise ServiceError(
                "booking_cancelled",
                "A cancelled booking cannot be rescheduled.",
                status=409,
            )

        if "starts_at" in payload:
            start = parse_timestamp(payload.get("starts_at"), "starts_at")
        else:
            start = booking.starts_at
        if "ends_at" in payload:
            end = parse_timestamp(payload.get("ends_at"), "ends_at")
        else:
            end = booking.ends_at

        validate_window(start, end)
        if find_conflict(room, start, end, exclude_pk=booking.pk) is not None:
            raise _conflict()

        booking.starts_at = start
        booking.ends_at = end
        booking.save(update_fields=["starts_at", "ends_at", "updated_at"])
        return booking


def cancel_booking(booking_id):
    """Cancel a booking.  Cancelling an already-cancelled booking is a no-op."""
    with transaction.atomic():
        try:
            booking = (
                Booking.objects.select_for_update()
                .select_related("room")
                .get(pk=booking_id)
            )
        except Booking.DoesNotExist:
            raise ServiceError("not_found", "Booking not found.", status=404)

        if booking.status != Booking.Status.CANCELLED:
            booking.status = Booking.Status.CANCELLED
            booking.save(update_fields=["status", "updated_at"])
        return booking


def create_series(payload):
    """Create a weekly series: occurrence i is start_date + 7*i days.

    Returns (series, bookings).
    """
    details = _clean_details(payload)
    room = _resolve_room(payload.get("room"))
    start_date = parse_local_date(payload.get("start_date"))
    start_time = parse_local_time(payload.get("start_time"), field="start_time")
    duration = _clean_int(payload, "duration_minutes")
    occurrences = _clean_int(payload, "occurrences")

    if duration < MIN_DURATION_MINUTES or duration > MAX_DURATION_MINUTES:
        raise _invalid(
            "duration_minutes",
            "duration_minutes must be between %d and %d."
            % (MIN_DURATION_MINUTES, MAX_DURATION_MINUTES),
        )
    if duration % SLOT_STEP_MINUTES != 0:
        raise _invalid("duration_minutes", "duration_minutes must be a multiple of 15.")
    if occurrences < MIN_OCCURRENCES or occurrences > MAX_OCCURRENCES:
        raise _invalid(
            "occurrences",
            "occurrences must be between %d and %d."
            % (MIN_OCCURRENCES, MAX_OCCURRENCES),
        )

    # The whole series is one unit of work: take the room lock, validate all
    # occurrences, and roll everything back if any occurrence is invalid or
    # conflicts.  Each occurrence is anchored on its local date so that the
    # wall-clock start time is preserved across DST transitions.
    with transaction.atomic():
        room = _lock_room(payload.get("room"))

        windows = []
        for index in range(occurrences):
            occurrence_date = start_date + timedelta(days=7 * index)
            start = local_wall_to_utc(occurrence_date, start_time)
            end = start + timedelta(minutes=duration)
            validate_window(start, end)
            if find_conflict(room, start, end) is not None:
                raise _conflict()
            windows.append((start, end))

        series = BookingSeries.objects.create(
            room=room,
            title=details["title"],
            organiser_name=details["organiser_name"],
            organiser_email=details["organiser_email"],
            start_date=start_date,
            start_time=start_time,
            duration_minutes=duration,
            occurrences=occurrences,
        )

        bookings = [
            Booking.objects.create(
                room=room,
                series=series,
                title=details["title"],
                organiser_name=details["organiser_name"],
                organiser_email=details["organiser_email"],
                starts_at=start,
                ends_at=end,
            )
            for start, end in windows
        ]

    return series, bookings
