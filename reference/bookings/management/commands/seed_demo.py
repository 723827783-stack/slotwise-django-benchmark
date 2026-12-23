"""Create the demo rooms used by the app and the acceptance verifier (idempotent)."""
from django.core.management.base import BaseCommand
from django.db import transaction

from bookings.models import Room

ROOMS = [
    {
        "slug": "atrium",
        "name": "Atrium",
        "capacity": 24,
        "description": "Daylit hall on the ground floor; suitable for talks and screenings.",
    },
    {
        "slug": "studio",
        "name": "Studio",
        "capacity": 6,
        "description": "Small recording and rehearsal room with a mixing desk.",
    },
    {
        "slug": "workshop",
        "name": "Workshop",
        "capacity": 12,
        "description": "Dusty but well-equipped workshop for woodwork and repairs.",
    },
]


class Command(BaseCommand):
    help = "Seed the three demo rooms (atrium, studio, workshop)."

    @transaction.atomic
    def handle(self, *args, **options):
        for spec in ROOMS:
            Room.objects.update_or_create(slug=spec["slug"], defaults=spec)
        self.stdout.write("seeded rooms: atrium, studio, workshop")
