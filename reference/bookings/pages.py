"""Server-rendered pages for Slotwise: rooms index, day view, booking form."""
from __future__ import annotations

from datetime import date as date_cls
from datetime import datetime, time, timedelta

from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone as dj_timezone
from django.views.decorators.http import require_http_methods

from . import services
from .models import Booking, Room

FORM_FIELDS = (
    "title",
    "organiser_name",
    "organiser_email",
    "date",
    "start_time",
    "end_time",
)


def _parse_day(raw):
    """Parse a ?date= value, returning None when it is not a valid date."""
    if not raw:
        return None
    try:
        return date_cls.fromisoformat(raw)
    except ValueError:
        return None


def _day_bounds(day):
    start = datetime.combine(day, time.min, tzinfo=services.VENUE_TZ)
    return start, start + timedelta(days=1)


@require_http_methods(["GET"])
def rooms_index(request):
    rooms = list(Room.objects.all())
    return render(request, "bookings/rooms.html", {"rooms": rooms})


@require_http_methods(["GET"])
def room_day(request, slug):
    room = get_object_or_404(Room, slug=slug)
    local_today = dj_timezone.localdate()
    day = _parse_day(request.GET.get("date")) or local_today
    start, end = _day_bounds(day)

    bookings = list(
        Booking.objects.filter(
            room=room,
            status=Booking.Status.CONFIRMED,
            starts_at__gte=start,
            starts_at__lt=end,
        ).order_by("starts_at", "id")
    )
    rows = [
        {
            "booking": b,
            "start": services.to_venue_local(b.starts_at).strftime("%H:%M"),
            "end": services.to_venue_local(b.ends_at).strftime("%H:%M"),
        }
        for b in bookings
    ]
    context = {
        "room": room,
        "day": day,
        "rows": rows,
        "prev_day": day - timedelta(days=1),
        "next_day": day + timedelta(days=1),
    }
    return render(request, "bookings/day.html", context)


@require_http_methods(["GET", "POST"])
def book_form(request, slug):
    room = get_object_or_404(Room, slug=slug)

    if request.method == "GET":
        initial = {field: "" for field in FORM_FIELDS}
        initial["date"] = request.GET.get("date") or dj_timezone.localdate().isoformat()
        initial["start_time"] = request.GET.get("start_time") or "10:00"
        initial["end_time"] = request.GET.get("end_time") or "11:00"
        return render(
            request, "bookings/book_form.html", {"room": room, "values": initial, "error": None}
        )

    values = {field: (request.POST.get(field) or "").strip() for field in FORM_FIELDS}
    payload = {
        "room": room.slug,
        "title": values["title"],
        "organiser_name": values["organiser_name"],
        "organiser_email": values["organiser_email"],
        "starts_at": "%sT%s" % (values["date"], values["start_time"]),
        "ends_at": "%sT%s" % (values["date"], values["end_time"]),
    }
    try:
        booking = services.create_booking(payload)
    except services.ServiceError as exc:
        context = {"room": room, "values": values, "error": exc.message}
        return render(request, "bookings/book_form.html", context, status=exc.status)

    local_day = services.to_venue_local(booking.starts_at).date().isoformat()
    return redirect("%s?date=%s" % (reverse("room_day", args=[room.slug]), local_day))


@require_http_methods(["POST"])
def cancel_booking_form(request, pk):
    try:
        booking = services.cancel_booking(pk)
    except services.ServiceError as exc:
        if exc.code == "not_found":
            raise Http404("Booking not found")
        raise
    local_day = services.to_venue_local(booking.starts_at).date().isoformat()
    return redirect(
        "%s?date=%s" % (reverse("room_day", args=[booking.room.slug]), local_day)
    )
