"""Telefondan kuzatish manzillari (`parol` dan boshqa hammasi faqat GET)."""
from django.urls import path

from . import ai, parollar, views

app_name = "mobil"

urlpatterns = [
    path("", views.bosh, name="bosh"),
    path("ombor/", views.ombor, name="ombor"),
    path("statistika/", views.statistika, name="statistika"),
    path("qarzlar/", views.qarzlar, name="qarzlar"),
    path("foyda/", views.foyda, name="foyda"),
    path("ombor-puli/", views.ombor_puli, name="ombor_puli"),
    path("ai/", ai.sahifa, name="ai"),
    path("parollar/", parollar.royxat, name="parollar"),
    path("parollar/<int:pk>/", parollar.almashtir, name="parol"),
]
