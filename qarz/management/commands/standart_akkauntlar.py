"""Ilk o'rnatishda server, kassa va mobil (faqat kuzatuv) foydalanuvchilarini bir marta yaratadi.

Markirovka auth.Group orqali ma'lumotlar bazasida saqlanadi: login/parol
o'zgargach yoki server qayta ishga tushgach standart hisob qayta yaratilmaydi.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand
from django.db import transaction

from config.akkaunt import KASSA_GURUH, MOBIL_GURUH, SERVER_GURUH


class Command(BaseCommand):
    help = "Birinchi ishga tushishda server/server, kassa/kassa va mobil/mobil akkauntlarini yaratadi"

    @transaction.atomic
    def handle(self, *args, **options):
        User = get_user_model()
        for login, belgi in (("server", SERVER_GURUH), ("kassa", KASSA_GURUH)):
            group, new_group = Group.objects.get_or_create(name=belgi)
            if not new_group:
                self.stdout.write(f"{login}: avval sozlangan, login va parolga tegilmadi.")
                continue

            user, created = User.objects.get_or_create(
                username=login, defaults={"is_active": True},
            )
            if created:
                user.set_password(login)
                user.save(update_fields=["password"])
            group.user_set.add(user)
            self.stdout.write(self.style.SUCCESS(
                f"{login}: " + ("yaratildi" if created else "mavjud hisob saqlandi")
                + ". Ilk kirishda parolni almashtiring."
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
