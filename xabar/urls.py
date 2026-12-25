"""Bildirishnomalar manzillari."""
from django.urls import path

from . import views

app_name = "xabar"

urlpatterns = [
    path("", views.royxat, name="royxat"),
    path("soni/", views.soni, name="soni"),
    path("oqildi/", views.oqildi, name="oqildi"),
    path("yuborish/", views.yuborish, name="yuborish"),
    path("<int:pk>/ochirish/", views.ochirish, name="ochirish"),
]
