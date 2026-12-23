"""Visible happy-path tests for Slotwise.

These tests are green on the starter workspace.  They only cover the basic
flows; the acceptance contract in docs/API.md is broader and is checked by an
independent verifier (see the task statement).
"""
import json
from datetime import datetime, time, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.test import Client, TestCase
from django.utils import timezone as dj_timezone

from bookings.models import Booking, BookingSeries, Room

VENUE = ZoneInfo("Europe/Berlin")


def future_day(days=30):
    return dj_timezone.localdate() + timedelta(days=days)


def at(day, hhmm):
    hour, minute = (int(part) for part in hhmm.split(":"))
    return datetime.combine(day, time(hour, minute), tzinfo=VENUE)


def iso(value):
    return value.astimezone(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def same_offset_week(day):
    """Return a day such that 3 weekly occurrences share one UTC offset."""
    candidate = day
    for _ in range(60):
        offsets = {at(candidate + timedelta(days=7 * i), "18:00").utcoffset() for i in range(3)}
        if len(offsets) == 1:
            return candidate
        candidate += timedelta(days=1)
    raise AssertionError("could not find a DST-stable 3-week window")


class BookingAPITests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for slug, name in (("atrium", "Atrium"), ("studio", "Studio"), ("workshop", "Workshop")):
            Room.objects.update_or_create(slug=slug, defaults={"name": name, "capacity": 8})

    def booking_payload(self, room="atrium", day=None, start="18:00", end="20:00", **extra):
        day = day or future_day()
        data = {
            "room": room,
            "title": "Print night",
            "organiser_name": "Ada Example",
            "organiser_email": "ada@example.test",
            "starts_at": iso(at(day, start)),
            "ends_at": iso(at(day, end)),
        }
        data.update(extra)
        return data

    def post_booking(self, payload):
        return self.client.post(
            "/api/bookings/", data=json.dumps(payload), content_type="application/json"
        )

    def test_health(self):
        response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_rooms_listed(self):
        response = self.client.get("/api/rooms/")
        self.assertEqual(response.status_code, 200)
        slugs = {row["slug"] for row in response.json()["results"]}
        self.assertTrue({"atrium", "studio", "workshop"}.issubset(slugs))

    def test_create_and_read_booking(self):
        day = future_day()
        response = self.post_booking(self.booking_payload(day=day))
        self.assertEqual(response.status_code, 201, response.content[:300])
        body = response.json()
        self.assertEqual(body["status"], "confirmed")
        self.assertEqual(body["room"], "atrium")
        self.assertEqual(body["starts_at"], iso(at(day, "18:00")))
        self.assertEqual(body["ends_at"], iso(at(day, "20:00")))
        self.assertTrue(body["reference"])
        self.assertIsNone(body["series_id"])

        detail = self.client.get("/api/bookings/%d/" % body["id"])
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["id"], body["id"])

        listing = self.client.get("/api/bookings/").json()["results"]
        self.assertIn(body["id"], [row["id"] for row in listing])

    def test_list_filters_by_room_and_date(self):
        day = future_day()
        first = self.post_booking(self.booking_payload(day=day)).json()
        second = self.post_booking(
            self.booking_payload(room="studio", day=day, start="10:00", end="11:00")
        ).json()

        by_room = self.client.get("/api/bookings/?room=atrium").json()["results"]
        self.assertEqual([row["id"] for row in by_room], [first["id"]])

        by_date = self.client.get("/api/bookings/?date=%s" % day.isoformat()).json()["results"]
        self.assertEqual({row["id"] for row in by_date}, {first["id"], second["id"]})
        self.assertEqual([row["id"] for row in by_date], [second["id"], first["id"]])

    def test_adjacent_bookings_are_allowed(self):
        day = future_day()
        before = self.post_booking(self.booking_payload(day=day, start="16:00", end="18:00"))
        self.assertEqual(before.status_code, 201)
        after = self.post_booking(self.booking_payload(day=day, start="20:00", end="21:00"))
        self.assertEqual(after.status_code, 201)

    def test_cancel_is_idempotent_and_hides_booking(self):
        booking = self.post_booking(self.booking_payload()).json()
        first = self.client.post("/api/bookings/%d/cancel/" % booking["id"])
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["status"], "cancelled")
        second = self.client.post("/api/bookings/%d/cancel/" % booking["id"])
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["status"], "cancelled")

        default_ids = [row["id"] for row in self.client.get("/api/bookings/").json()["results"]]
        self.assertNotIn(booking["id"], default_ids)
        all_ids = [
            row["id"]
            for row in self.client.get("/api/bookings/?include_cancelled=1").json()["results"]
        ]
        self.assertIn(booking["id"], all_ids)

    def test_validation_end_before_start(self):
        day = future_day()
        response = self.post_booking(self.booking_payload(day=day, start="18:00", end="17:00"))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "validation_error")

    def test_validation_duration_over_four_hours(self):
        day = future_day()
        response = self.post_booking(self.booking_payload(day=day, start="08:00", end="13:00"))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "validation_error")

    def test_validation_start_before_opening(self):
        day = future_day()
        response = self.post_booking(self.booking_payload(day=day, start="07:30", end="08:30"))
        self.assertEqual(response.status_code, 400)

    def test_unknown_room_and_unknown_booking(self):
        day = future_day()
        response = self.post_booking(self.booking_payload(room="nowhere", day=day))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "validation_error")
        self.assertEqual(self.client.get("/api/bookings/999999/").status_code, 404)

    def test_reschedule_to_free_slot(self):
        day = future_day()
        booking = self.post_booking(self.booking_payload(day=day)).json()
        new_day = day + timedelta(days=1)
        response = self.client.patch(
            "/api/bookings/%d/" % booking["id"],
            data=json.dumps(
                {
                    "starts_at": iso(at(new_day, "10:00")),
                    "ends_at": iso(at(new_day, "11:30")),
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content[:300])
        self.assertEqual(response.json()["starts_at"], iso(at(new_day, "10:00")))
        self.assertEqual(response.json()["ends_at"], iso(at(new_day, "11:30")))

    def test_series_create_happy_path(self):
        day = same_offset_week(future_day(40))
        payload = {
            "room": "atrium",
            "title": "Choir practice",
            "organiser_name": "Ada Example",
            "organiser_email": "ada@example.test",
            "start_date": day.isoformat(),
            "start_time": "18:00",
            "duration_minutes": 90,
            "occurrences": 3,
        }
        response = self.client.post(
            "/api/series/", data=json.dumps(payload), content_type="application/json"
        )
        self.assertEqual(response.status_code, 201, response.content[:400])
        body = response.json()
        self.assertEqual(body["series"]["occurrences"], 3)
        self.assertEqual(len(body["bookings"]), 3)
        self.assertEqual({b["series_id"] for b in body["bookings"]}, {body["series"]["id"]})


class PageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for slug, name in (("atrium", "Atrium"), ("studio", "Studio"), ("workshop", "Workshop")):
            Room.objects.update_or_create(slug=slug, defaults={"name": name, "capacity": 8})

    def create(self, day, start="18:00", end="20:00", room="atrium"):
        payload = {
            "room": room,
            "title": "Print night",
            "organiser_name": "Ada Example",
            "organiser_email": "ada@example.test",
            "starts_at": iso(at(day, start)),
            "ends_at": iso(at(day, end)),
        }
        response = self.client.post(
            "/api/bookings/", data=json.dumps(payload), content_type="application/json"
        )
        self.assertEqual(response.status_code, 201)
        return response.json()

    def test_rooms_index_lists_rooms(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Atrium")
        self.assertContains(response, "/rooms/atrium/")

    def test_day_view_shows_title_and_local_times(self):
        day = future_day()
        self.create(day)
        response = self.client.get("/rooms/atrium/?date=%s" % day.isoformat())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Print night")
        self.assertContains(response, "18:00")
        self.assertContains(response, "20:00")

    def test_form_creates_booking(self):
        day = future_day()
        response = self.client.post(
            "/rooms/atrium/book/",
            {
                "title": "Form booking",
                "organiser_name": "Ada Example",
                "organiser_email": "ada@example.test",
                "date": day.isoformat(),
                "start_time": "18:00",
                "end_time": "19:00",
            },
        )
        self.assertEqual(response.status_code, 302, response.content[:300])
        self.assertIn("date=", response["Location"])
        rows = self.client.get("/api/bookings/?room=atrium").json()["results"]
        self.assertEqual([row["title"] for row in rows], ["Form booking"])

    def test_form_validation_error_rerenders(self):
        day = future_day()
        response = self.client.post(
            "/rooms/atrium/book/",
            {
                "title": "Broken",
                "organiser_name": "Ada Example",
                "organiser_email": "ada@example.test",
                "date": day.isoformat(),
                "start_time": "18:00",
                "end_time": "17:00",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Booking.objects.count(), 0)
