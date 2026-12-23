from django.db import models


class Room(models.Model):
    name = models.CharField(max_length=80)
    slug = models.SlugField(max_length=40, unique=True)
    capacity = models.PositiveIntegerField(default=4)
    description = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class BookingSeries(models.Model):
    """A weekly recurring block of bookings (one Booking per occurrence)."""

    room = models.ForeignKey(Room, on_delete=models.PROTECT, related_name="series_set")
    title = models.CharField(max_length=120)
    organiser_name = models.CharField(max_length=120)
    organiser_email = models.EmailField(max_length=254)
    start_date = models.DateField()
    start_time = models.TimeField()
    duration_minutes = models.PositiveIntegerField()
    occurrences = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return "%s (series %s)" % (self.title, self.pk)


class Booking(models.Model):
    class Status(models.TextChoices):
        CONFIRMED = "confirmed", "Confirmed"
        CANCELLED = "cancelled", "Cancelled"

    room = models.ForeignKey(Room, on_delete=models.PROTECT, related_name="bookings")
    series = models.ForeignKey(
        BookingSeries,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="bookings",
    )
    title = models.CharField(max_length=120)
    organiser_name = models.CharField(max_length=120)
    organiser_email = models.EmailField(max_length=254)
    starts_at = models.DateTimeField(db_index=True)
    ends_at = models.DateTimeField(db_index=True)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.CONFIRMED
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["starts_at", "id"]

    def __str__(self):
        return "%s: %s" % (self.room.slug, self.title)
