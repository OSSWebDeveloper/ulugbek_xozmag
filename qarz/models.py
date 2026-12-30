"""Qarz daftari modellari."""
from decimal import Decimal

from django.db import models
from django.conf import settings
from django.db.models import F, Sum

from ombor.models import Mahsulot, Valyuta


class Hudud(models.Model):
    """Tuman ichidagi hudud (mahalla/qishloq)."""

    nom = models.CharField("Hudud nomi", max_length=80, unique=True)
    tartib = models.PositiveSmallIntegerField("Tartib", default=0)

    class Meta:
        verbose_name = "Hudud"
        verbose_name_plural = "Hududlar"
        ordering = ["tartib", "nom"]

    def __str__(self):
        return self.nom


SENT = Decimal("0.01")


def _pul(yigindi):
    """SQLite yig'indisidagi mayda kasr (0,199999999999999) bir tiyinni to'latmay qo'ymasin."""
    return (yigindi or Decimal("0")).quantize(SENT)


def balansli(qarzdorlar):
    """Ro'yxatdagi hamma qarzdorning balansini ikki so'rovda hisoblab, o'ziga yozib qo'yadi.

    `Qarzdor.balans` har biriga alohida so'rov qiladi: kassa sahifasida har skanerda hamma
    qarzdor chiziladi va 300 qarzdorda bu 3 soniya edi. Faqat ko'rsatish uchun: shu
    obyektlarda qarz yoki to'lov o'zgarsa balans yangilanmaydi.
    """
    qarzdorlar = list(qarzdorlar)
    som, dollar = {}, {}
    for pk, s, d in Qarz.objects.order_by().values_list("qarzdor").annotate(
            s=Sum(F("jami") - F("qaytarilgan_summa")),
            d=Sum(F("jami_dollar") - F("qaytarilgan_summa_dollar"))):
        som[pk], dollar[pk] = _pul(s), _pul(d)
    for pk, valyuta, s in (Tolov.objects.order_by().values_list("qarzdor", "valyuta")
                           .annotate(s=Sum("summa"))):
        hisob = dollar if valyuta == Valyuta.DOLLAR else som
        hisob[pk] = hisob.get(pk, _pul(None)) - _pul(s)
    for q in qarzdorlar:
        q._balans = som.get(q.pk, _pul(None)), dollar.get(q.pk, _pul(None))
    return qarzdorlar


class Qarzdor(models.Model):
    """Qarz oluvchi mijoz."""

    _balans = None          # `balansli` yozib qo'ygan (so'm, dollar)

    ism = models.CharField("Ism", max_length=60)
    familiya = models.CharField("Familiya", max_length=60)
    telefon = models.CharField("Telefon", max_length=25, blank=True)
    hudud = models.ForeignKey(Hudud, on_delete=models.PROTECT, related_name="qarzdorlar",
                              verbose_name="Hudud")
    izoh = models.CharField("Izoh", max_length=200, blank=True)
    yaratilgan = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Qarzdor"
        verbose_name_plural = "Qarzdorlar"
        ordering = ["familiya", "ism"]

    def __str__(self):
        return f"{self.familiya} {self.ism}"

    @property
    def toliq_ism(self):
        return f"{self.familiya} {self.ism}"

    # So'm va dollar hech qayerda qo'shilmaydi — har biri o'z hisobida yuradi.

    @property
    def jami_qarz(self):
        """Barcha qarz hujjatlarining so'mlik summasi.

        Qaytarib berilgan tovar puli ayriladi — mijoz olmagan mol uchun
        qarzdor bo'lib qolmasin.
        """
        return _pul(self.qarzlar.aggregate(s=Sum(F("jami") - F("qaytarilgan_summa")))["s"])

    @property
    def jami_qarz_dollar(self):
        return _pul(self.qarzlar.aggregate(
            s=Sum(F("jami_dollar") - F("qaytarilgan_summa_dollar")))["s"])

    @property
    def jami_tolov(self):
        return _pul(self.tolovlar.filter(valyuta=Valyuta.SOM).aggregate(s=Sum("summa"))["s"])

    @property
    def jami_tolov_dollar(self):
        return _pul(self.tolovlar.filter(valyuta=Valyuta.DOLLAR).aggregate(s=Sum("summa"))["s"])

    @property
    def balans(self):
        """Qolgan so'm qarzi. Musbat bo'lsa - qarzi bor."""
        return self._balans[0] if self._balans else self.jami_qarz - self.jami_tolov

    @property
    def balans_dollar(self):
        """Qolgan dollar qarzi."""
        return self._balans[1] if self._balans else self.jami_qarz_dollar - self.jami_tolov_dollar

    @property
    def qarzi_bormi(self):
        return self.balans > 0 or self.balans_dollar > 0


class Qarz(models.Model):
    """Bitta qarz hujjati (bir marta olingan tovarlar ro'yxati).

    Narx qatorlarda yozilmaydi — pul kalkulyatorda hisoblanadi, qarz summasi
    yakunlashda qo'lda kiritiladi.

    So'm va dollar qarzi **alohida** yuritiladi, qo'shilmaydi. `kurs` o'sha
    kundagi dollar kursi — keyin to'lov paytida kerak bo'ladi.

    Hujjat ikki yo'l bilan tug'iladi: qarz ekranida tovar yozib (qatorlari
    bo'ladi) yoki naqd sotuvda pul yetmay qolganda (`sotuv` to'ldiriladi,
    qatorlari bo'lmaydi — tovarlar chekda turadi).
    """

    kassir = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                               on_delete=models.SET_NULL, related_name='qarz_hujjatlari')
    qarzdor = models.ForeignKey(Qarzdor, on_delete=models.CASCADE, related_name="qarzlar")
    sotuv = models.OneToOneField(
        "sotuv.Sotuv", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="qarz", verbose_name="Qaysi chekdan",
        help_text="Naqd sotuvda pul yetmay qolgan qismi shu yerga yoziladi.",
    )
    sana = models.DateTimeField("Sana", auto_now_add=True)
    jami = models.DecimalField("Jami so'm", max_digits=14, decimal_places=2, default=0)
    jami_dollar = models.DecimalField("Jami dollar", max_digits=12, decimal_places=2, default=0)
    kurs = models.DecimalField("Dollar kursi", max_digits=12, decimal_places=2, default=0)
    qaytarilgan_summa = models.DecimalField("Qaytarilgan so'm", max_digits=14,
                                            decimal_places=2, default=0)
    qaytarilgan_summa_dollar = models.DecimalField("Qaytarilgan dollar", max_digits=12,
                                                   decimal_places=2, default=0)
    izoh = models.CharField("Izoh", max_length=200, blank=True)
    yakunlangan = models.BooleanField("Yakunlangan", default=False)

    class Meta:
        verbose_name = "Qarz"
        verbose_name_plural = "Qarzlar"
        ordering = ["-sana"]

    def __str__(self):
        return f"#{self.pk} - {self.qarzdor}"

    @property
    def qatorlar_soni(self):
        return self.qatorlar.count()

    @property
    def chekdanmi(self):
        """Naqd sotuvda pul yetmay qolgan qismimi."""
        return self.sotuv_id is not None

    # ---------- Oldindan to'lov ----------
    # Qarz yozilayotganda mijoz bir qismini darrov to'lashi mumkin. U alohida
    # maydonda saqlanmaydi — oddiy `Tolov` bo'lib yoziladi va shu hujjatga
    # bog'lanadi, shunda balans hisobi bitta joyda qoladi.

    @property
    def oldindan(self):
        jami = self.tolovlar.filter(valyuta=Valyuta.SOM).aggregate(s=Sum("summa"))["s"]
        return jami or Decimal("0")

    @property
    def oldindan_dollar(self):
        jami = self.tolovlar.filter(valyuta=Valyuta.DOLLAR).aggregate(s=Sum("summa"))["s"]
        return jami or Decimal("0")

    @property
    def oldindan_tolanganmi(self):
        return self.oldindan > 0 or self.oldindan_dollar > 0

    # ---------- Qaytarib berish ----------

    @property
    def sof_jami(self):
        """Qaytarilgani ayrilgan qarz summasi — balansga shu tushadi."""
        return self.jami - self.qaytarilgan_summa

    @property
    def sof_jami_dollar(self):
        return self.jami_dollar - self.qaytarilgan_summa_dollar

    @property
    def qaytarilganmi(self):
        return (self.qaytarilgan_summa > 0 or self.qaytarilgan_summa_dollar > 0
                or any(q.qaytarilgan for q in self.qatorlar.all()))

    def pulni_qaytar(self, summa, summa_dollar):
        """Qaytgan tovar pulini hujjatdan ayiradi. (qo'lga so'm, qo'lga dollar) qaytaradi.

        Qarzdor bu pulni to'lab bo'lgan bo'lsa ortig'i uning qo'liga qaytadi va manfiy `Tolov`
        bo'lib yoziladi. Aks holda balans manfiyga ketib, qo'lga berilgan pul keyingi qarzidan
        yana bir marta ayrilardi. Tranzaksiya ichida chaqiriladi.
        """
        nol = Decimal("0")
        qolga = max(summa - max(self.qarzdor.balans, nol), nol)
        qolga_dollar = max(summa_dollar - max(self.qarzdor.balans_dollar, nol), nol)
        self.qaytarilgan_summa += summa
        self.qaytarilgan_summa_dollar += summa_dollar
        self.save(update_fields=["qaytarilgan_summa", "qaytarilgan_summa_dollar"])
        for pul, valyuta in ((qolga, Valyuta.SOM), (qolga_dollar, Valyuta.DOLLAR)):
            if pul > 0:
                # `qarz` bo'sh: bog'langan to'lov hujjatning «oldindan» summasiga kirib ketardi
                Tolov.objects.create(qarzdor=self.qarzdor, summa=-pul, valyuta=valyuta,
                                     izoh=f"Hujjat #{self.pk}: tovar qaytdi, pul qo'lga berildi")
        return qolga, qolga_dollar


class QarzQator(models.Model):
    """Qarz hujjatidagi bitta tovar qatori."""

    qarz = models.ForeignKey(Qarz, on_delete=models.CASCADE, related_name="qatorlar")
    mahsulot = models.ForeignKey(Mahsulot, on_delete=models.PROTECT, related_name="qarz_qatorlari")
    mahsulot_nomi = models.CharField("Tovar nomi", max_length=120)
    birlik = models.CharField("Birlik", max_length=10, blank=True)
    miqdor = models.DecimalField("Miqdor", max_digits=12, decimal_places=3)
    narx = models.DecimalField("Sotish narxi", max_digits=16, decimal_places=4, null=True, blank=True)
    valyuta = models.CharField("Narx valyutasi", max_length=10, default='som')
    qaytarilgan = models.DecimalField("Qaytarilgan miqdor", max_digits=12, decimal_places=3,
                                      default=0)

    class Meta:
        verbose_name = "Qarz qatori"
        verbose_name_plural = "Qarz qatorlari"
        ordering = ["id"]

    def __str__(self):
        return f"{self.mahsulot_nomi} x {self.miqdor}"

    @property
    def qolgan_miqdor(self):
        """Mijozda qolgan miqdor: 20 qop olib 5 tasini qaytarsa — 15."""
        return self.miqdor - self.qaytarilgan

    def save(self, *args, **kwargs):
        if self._state.adding and self.narx is None:
            self.narx = self.mahsulot.narx if self.mahsulot.narx > 0 else None
            self.valyuta = self.mahsulot.valyuta
        if not self.mahsulot_nomi:
            self.mahsulot_nomi = self.mahsulot.nom
        if not self.birlik:
            self.birlik = self.mahsulot.birlik
        super().save(*args, **kwargs)


class Tolov(models.Model):
    """Qarzdorning to'lovi.

    To'lov ham valyutasi bilan yoziladi: so'm qarzi so'm bilan, dollar qarzi
    dollar bilan yopiladi. Aks holda ikki hisob aralashib ketadi.

    `qarz` to'ldirilgan bo'lsa bu **oldindan to'lov** — qarz yozilayotgan
    payt mijoz bir qismini darrov bergani. Balans uchun farqi yo'q, faqat
    kartochkada qaysi hujjatga tushgani ko'rinadi.

    Manfiy summa — to'lab bo'lingan tovar qaytganda qo'lga berilgan pul
    (`Qarz.pulni_qaytar`).
    """

    qarzdor = models.ForeignKey(Qarzdor, on_delete=models.CASCADE, related_name="tolovlar")
    qarz = models.ForeignKey(
        Qarz, on_delete=models.SET_NULL, null=True, blank=True, related_name="tolovlar",
        verbose_name="Qaysi hujjatga",
        help_text="Qarz yozilayotganda darrov to'langan bo'lsa shu hujjat.",
    )
    summa = models.DecimalField("Summa", max_digits=14, decimal_places=2)
    valyuta = models.CharField("Valyuta", max_length=10, choices=Valyuta, default=Valyuta.SOM)
    sana = models.DateTimeField("Sana", auto_now_add=True)
    izoh = models.CharField("Izoh", max_length=200, blank=True)
    # Forma ochilganda beriladi: tugma ikki bosilsa yoki so'rov qayta ketsa to'lov bir marta yoziladi
    kalit = models.UUIDField("Yuborish kaliti", null=True, blank=True, unique=True, editable=False)

    class Meta:
        verbose_name = "To'lov"
        verbose_name_plural = "To'lovlar"
        ordering = ["-sana"]

    def __str__(self):
        return f"{self.qarzdor} - {self.summa} {self.get_valyuta_display()}"

    @property
    def dollarmi(self):
        return self.valyuta == Valyuta.DOLLAR

    @property
    def qaytarilganmi(self):
        """To'lov emas, qaytgan tovar uchun qo'lga berilgan pul."""
        return self.summa < 0


class SmsTelefon(models.Model):
    """«Xozmag SMS» ilovasi o'rnatilgan va saytga ulangan telefon (qarz/sms.py)."""

    belgi = models.CharField("Belgi", max_length=16, unique=True)
    nom = models.CharField("Telefon nomi", max_length=60, blank=True)
    versiya = models.CharField("Ilova versiyasi", max_length=12, blank=True)
    oxirgi_aloqa = models.DateTimeField("Oxirgi aloqa")
    # Ilova (1.4.0+) aytgan SIMlar: [{"id", "orin", "nom"}]. None — aytmagan yoki ruxsati yo'q
    simlar = models.JSONField("SIM kartalar", null=True, blank=True)
    # `id` — Android'ning subscriptionId si: SIM almashtirilsa boshqa bo'ladi, o'rni esa o'zgarmaydi
    sim = models.IntegerField("Tanlangan SIM", null=True, blank=True)
    sim_nomi = models.CharField("Tanlangan SIM nomi", max_length=50, blank=True)
    # «Yangilash» bosilgan: qaysi versiyaga va qachon. Yangirog'i chiqsa so'rov eskiradi, tugma qaytadi
    yangilash_versiya = models.CharField("So'ralgan yangilanish", max_length=12, blank=True)
    yangilash_vaqti = models.DateTimeField("Yangilash so'ralgan vaqt", null=True, blank=True)

    class Meta:
        verbose_name = "SMS telefoni"
        verbose_name_plural = "SMS telefonlari"
        ordering = ["pk"]

    def __str__(self):
        return self.nom or self.belgi

    @property
    def belgi_korinishi(self):
        """Ilova ekranidagidek: 1a2b-3c4d-5e6f-7a8b."""
        return "-".join(self.belgi[i:i + 4] for i in range(0, 16, 4))

    @property
    def versiya_soni(self):
        return tuple(int(q) for q in self.versiya.split(".") if q)

    @property
    def sim_joyida(self):
        """SMS berish mumkinmi: SIM tanlanmagan yoki tanlangani hozir telefonda bor."""
        return self.sim is None or any(s["id"] == self.sim for s in self.simlar or [])


class SmsXabar(models.Model):
    """Bitta qarzdorga bir oylik eslatma. Oyiga bir kishiga ko'pi bilan bitta."""

    class Holat(models.TextChoices):
        KUTILMOQDA = "kutilmoqda", "Kutilmoqda"
        BERILDI = "berildi", "Telefonga berildi"
        JONATILDI = "jonatildi", "Jo'natildi"
        XATO = "xato", "Xato"
        RAQAMSIZ = "raqamsiz", "Telefon raqami yo'q"
        TOLANGAN = "tolangan", "Qarzini to'lab bo'lgan"

    oy = models.DateField("Oy", help_text="Oyning birinchi kuni")
    qarzdor = models.ForeignKey(Qarzdor, on_delete=models.CASCADE, related_name="smslar")
    telefon = models.CharField("Telefon", max_length=20, blank=True)
    matn = models.CharField("Matn", max_length=200, blank=True)
    holat = models.CharField("Holat", max_length=12, choices=Holat, default=Holat.KUTILMOQDA)
    xato = models.CharField("Xato", max_length=200, blank=True)
    urinish = models.PositiveSmallIntegerField("Urinish", default=0)
    vaqt = models.DateTimeField("Oxirgi o'zgarish", null=True, blank=True)
    qurilma = models.CharField("Jo'natgan telefon belgisi", max_length=16, blank=True)

    class Meta:
        verbose_name = "SMS"
        verbose_name_plural = "SMS xabarlar"
        ordering = ["-oy", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["oy", "qarzdor"], name="sms_oyiga_bitta"),
        ]

    def __str__(self):
        return f"{self.oy:%Y-%m} {self.qarzdor} — {self.get_holat_display()}"


class QoldiqSms(models.Model):
    """Do'kon egasiga bitta SMS: chiziqqa yetgan tovarlar (qarz/sms_qoldiq.py) yoki kunlik
    hisobot (qarz/sms_hisobot.py). Raqam bu yerda saqlanmaydi."""

    class Tur(models.TextChoices):
        QOLDIQ = "qoldiq", "Kam qolgan tovarlar"
        HISOBOT = "hisobot", "Kunlik hisobot"

    class Holat(models.TextChoices):
        BERILDI = "berildi", "Telefonga berildi"
        JONATILDI = "jonatildi", "Jo'natildi"
        XATO = "xato", "Xato"

    tur = models.CharField("Turi", max_length=10, choices=Tur, default=Tur.QOLDIQ)
    # Xabardagi tovarlarning `chegara_xabari` ham aynan shu vaqt
    yaratilgan = models.DateTimeField("Tuzilgan")
    matn = models.CharField("Matn", max_length=800)
    soni = models.PositiveIntegerField("Tovarlar soni", default=0)
    holat = models.CharField("Holat", max_length=12, choices=Holat, default=Holat.BERILDI)
    xato = models.CharField("Xato", max_length=200, blank=True)
    vaqt = models.DateTimeField("Oxirgi o'zgarish")
    qurilma = models.CharField("Jo'natgan telefon belgisi", max_length=16)

    class Meta:
        verbose_name = "Egasiga SMS"
        verbose_name_plural = "Egasiga SMSlar"
        ordering = ["-pk"]

    def __str__(self):
        return f"{self.yaratilgan:%Y-%m-%d %H:%M} — {self.get_holat_display()}"
