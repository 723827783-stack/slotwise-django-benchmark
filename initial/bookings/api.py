"""JSON API for Slotwise (see docs/API.md for the contract)."""
from __future__ import annotations

import json
from datetime import date as date_cls
from datetime import datetime, time, timedelta, timezone as dt_timezone

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from . import services
from .models import Booking, BookingSeries, Room

UTC = dt_timezone.utc


def iso_utc(value):
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def booking_to_dict(booking):
    return {
        "id": booking.id,
        "reference": "BK-%05d" % booking.id,
        "room": booking.room.slug,
        "room_name": booking.room.name,
        "title": booking.title,
        "organiser_name": booking.organiser_name,
        "organiser_email": booking.organiser_email,
        "starts_at": iso_utc(booking.starts_at),
        "ends_at": iso_utc(booking.ends_at),
        "status": booking.status,
        "series_id": booking.series_id,
        "created_at": iso_utc(booking.created_at),
    }


def series_to_dict(series):
    return {
        "id": series.id,
        "room": series.room.slug,
        "title": series.title,
        "organiser_name": series.organiser_name,
        "organiser_email": series.organiser_email,
        "start_date": series.start_date.isoformat(),
        "start_time": series.start_time.strftime("%H:%M"),
        "duration_minutes": series.duration_minutes,
        "occurrences": series.occurrences,
        "created_at": iso_utc(series.created_at),
    }


def room_to_dict(room):
    return {
        "slug": room.slug,
        "name": room.name,
        "capacity": room.capacity,
        "description": room.description,
    }


def error_response(exc):
    body = {"error": {"code": exc.code, "message": exc.message}}
    if exc.fields:
        body["error"]["fields"] = exc.fields
    return JsonResponse(body, status=exc.status)


def _not_found():
    return JsonResponse(
        {"error": {"code": "not_found", "message": "Booking not found."}}, status=404
    )


def _read_json(request):
    """Return (payload, error_response_or_None)."""
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return None, JsonResponse(
            {"error": {"code": "validation_error", "message": "Request body must be valid JSON."}},
            status=400,
        )
    if not isinstance(payload, dict):
        return None, JsonResponse(
            {"error": {"code": "validation_error", "message": "Request body must be a JSON object."}},
            status=400,
        )
    return payload, None


@require_http_methods(["GET"])
def health(request):
    return JsonResponse({"status": "ok"})


@require_http_methods(["GET"])
def rooms_list(request):
    return JsonResponse({"results": [room_to_dict(r) for r in Room.objects.all()]})


@csrf_exempt
@require_http_methods(["GET", "POST"])
def bookings_collection(request):
    if request.method == "GET":
        query = Booking.objects.select_related("room").all()

        room_slug = request.GET.get("room")
        if room_slug:
            query = query.filter(room__slug=room_slug)

        day_raw = request.GET.get("date")
        if day_raw:
            try:
                day = date_cls.fromisoformat(day_raw)
            except ValueError:
                return JsonResponse(
                    {"error": {"code": "validation_error", "message": "date must be YYYY-MM-DD."}},
                    status=400,
                )
            start_local = datetime.combine(day, time.min, tzinfo=services.VENUE_TZ)
            end_local = start_local + timedelta(days=1)
            query = query.filter(starts_at__gte=start_local, starts_at__lt=end_local)

        include = request.GET.get("include_cancelled", "")
        if include.lower() not in ("1", "true", "yes", "on"):
            query = query.filter(status=Booking.Status.CONFIRMED)

        query = query.order_by("starts_at", "id")
        return JsonResponse({"results": [booking_to_dict(b) for b in query]})

    payload, error = _read_json(request)
    if error is not None:
        return error
    try:
        booking = services.create_booking(payload)
    except services.ServiceError as exc:
        return error_response(exc)
    return JsonResponse(booking_to_dict(booking), status=201)


@csrf_exempt
@require_http_methods(["GET", "PATCH"])
def booking_detail(request, pk):
    if request.method == "GET":
        try:
            booking = Booking.objects.select_related("room").get(pk=pk)
        except Booking.DoesNotExist:
            return _not_found()
        return JsonResponse(booking_to_dict(booking))

    payload, error = _read_json(request)
    if error is not None:
        return error
    try:
        booking = services.reschedule_booking(pk, payload)
    except services.ServiceError as exc:
        if exc.code == "not_found":
            return _not_found()
        return error_response(exc)
    return JsonResponse(booking_to_dict(booking))


@csrf_exempt
@require_http_methods(["POST"])
def booking_cancel(request, pk):
    try:
        booking = services.cancel_booking(pk)
    except services.ServiceError as exc:
        if exc.code == "not_found":
            return _not_found()
        return error_response(exc)
    return JsonResponse(booking_to_dict(booking))


@csrf_exempt
@require_http_methods(["GET", "POST"])
def series_collection(request):
    if request.method == "GET":
        query = BookingSeries.objects.select_related("room").order_by("id")
        return JsonResponse({"results": [series_to_dict(s) for s in query]})

    payload, error = _read_json(request)
    if error is not None:
        return error
    try:
        series, bookings = services.create_series(payload)
    except services.ServiceError as exc:
        return error_response(exc)
    return JsonResponse(
        {
            "series": series_to_dict(series),
            "bookings": [booking_to_dict(b) for b in bookings],
        },
        status=201,
    )
