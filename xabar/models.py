"""Bildirishnomalar: sayt egasi yozgan xabar va uni kim o'qigani."""
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class Xabar(models.Model):
    HAMMA, MOBIL, DOKON = "hamma", "mobil", "dokon"
    KIMGA = [(HAMMA, "Hammaga"), (DOKON, "Do'kon kompyuterlariga"), (MOBIL, "Mobil loginga (telefon)")]
    # Alifbo tartibida muhim oldin turadi: xizmat.holat() shunday saralaydi
    MUHIM, ODDIY = "muhim", "oddiy"
    DARAJA = [(ODDIY, "Oddiy"), (MUHIM, "Muhim («Ko'rdim» bosilguncha turadi)")]

    sarlavha = models.CharField("Sarlavha", max_length=120)
    matn = models.TextField("Matn", max_length=2000)
    kimga = models.CharField("Kimga", max_length=5, choices=KIMGA, default=HAMMA)
    daraja = models.CharField("Daraja", max_length=5, choices=DARAJA, default=ODDIY)
    yuboruvchi = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   related_name="yuborgan_xabarlari")
    vaqt = models.DateTimeField(default=timezone.now)
    faol = models.BooleanField(default=True)
    # Forma bir marta chizilganda bitta kalit oladi: ikki marta yuborilsa ham xabar bitta bo'ladi
    kalit = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    class Meta:
        ordering = ["-pk"]

    def __str__(self):
        return self.sarlavha


class Oqilgan(models.Model):
    xabar = models.ForeignKey(Xabar, on_delete=models.CASCADE, related_name="oqilganlar")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    vaqt = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["xabar", "user"], name="xabar_bir_marta_oqiladi")]
