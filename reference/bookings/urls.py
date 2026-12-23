from django.urls import path

from . import api, pages

urlpatterns = [
    path("", pages.rooms_index, name="rooms_index"),
    path("rooms/<slug:slug>/", pages.room_day, name="room_day"),
    path("rooms/<slug:slug>/book/", pages.book_form, name="book_form"),
    path("bookings/<int:pk>/cancel/", pages.cancel_booking_form, name="cancel_booking_form"),
    path("api/health/", api.health, name="api_health"),
    path("api/rooms/", api.rooms_list, name="api_rooms"),
    path("api/bookings/", api.bookings_collection, name="api_bookings"),
    path("api/bookings/<int:pk>/", api.booking_detail, name="api_booking_detail"),
    path("api/bookings/<int:pk>/cancel/", api.booking_cancel, name="api_booking_cancel"),
    path("api/series/", api.series_collection, name="api_series"),
]
