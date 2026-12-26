"""Ilk o'rnatishda standart hisoblarni bir marta yaratadi (qaysilari borligi: config/brend.py).

* server/server — saytning asosiy hisobi;
* kassa/kassa — KASSA_GURUH yozilgan do'konda alohida kassa hisobi;
* ORNATUVCHI_LOGIN — faqat o'rnatuvchi (exe) uchun: nofaol foydalanuvchi, shuning uchun
  sayt ham, admin panel ham uni kiritmaydi. Parolini `config.kassa_agent.ulash`
  o'zi tekshiradi va `server` hisobining yordamchi kalitini beradi;
* mobil/mobil — telefondan faqat kuzatish uchun (config/mobil_middleware.py).

Markirovka auth.Group orqali ma'lumotlar bazasida saqlanadi: login/parol
o'zgargach yoki server qayta ishga tushgach standart hisob qayta yaratilmaydi.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand
from django.db import transaction

from config.akkaunt import KASSA_GURUH, MOBIL_GURUH, ORNATUVCHI_GURUH, ORNATUVCHI_LOGIN, SERVER_GURUH


class Command(BaseCommand):
    help = "Birinchi ishga tushishda standart hisoblarni yaratadi (server, kassa yoki o'rnatuvchi, mobil)"

    @transaction.atomic
    def handle(self, *args, **options):
        User = get_user_model()
        for login, belgi, faol in (("server", SERVER_GURUH, True), ("kassa", KASSA_GURUH, True),
                                   (ORNATUVCHI_LOGIN, ORNATUVCHI_GURUH, False)):
            if not belgi:
                continue
            group, new_group = Group.objects.get_or_create(name=belgi)
            if not new_group:
                self.stdout.write(f"{login}: avval sozlangan, login va parolga tegilmadi.")
                continue

            user, created = User.objects.get_or_create(
                username=login, defaults={"is_active": faol},
            )
            if created:
                user.set_password(login)
                user.save(update_fields=["password"])
            group.user_set.add(user)
            self.stdout.write(self.style.SUCCESS(
                f"{login}: " + ("yaratildi" if created else "mavjud hisob saqlandi")
                + (". Ilk kirishda parolni almashtiring." if faol else ". Faqat o'rnatuvchi uchun.")
            ))
        self.mobil(User)

    def mobil(self, User):
        """Mobil hisob faqat kuzatadi, shuning uchun parolini almashtirish shart emas."""
        guruh, yangi = Group.objects.get_or_create(name=MOBIL_GURUH)
        if not yangi:
            self.stdout.write("mobil: avval sozlangan, login va parolga tegilmadi.")
        elif User.objects.filter(username__iexact="mobil").exists():
            # Bu oddiy xodim: guruhga qo'shilsa u saytda ishlay olmay qoladi
            self.stdout.write(self.style.WARNING(
                "mobil: bunday nomli xodim bor, unga tegilmadi. Mobil hisobni server hisobi "
                "«Login / Parol» sahifasida boshqa nom bilan yaratadi."))
        else:
            guruh.user_set.add(User.objects.create_user("mobil", password="mobil"))
            self.stdout.write(self.style.SUCCESS("mobil: yaratildi. Faqat kuzatuv uchun."))
