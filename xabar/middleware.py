"""Seans: qo'ng'iroqning fon so'rovi uni uzaytirmaydi va bazaga yozmaydi.

SESSION_SAVE_EVERY_REQUEST yoniq: har so'rov seansni qayta yozadi va muddatini suradi. Ochiq qolgan
sahifa har daqiqada so'rab turgani uchun seans hech qachon tugamasdi, bazaga ham behuda yozilardi.
"""
from django.contrib.sessions.middleware import SessionMiddleware


class SeansMiddleware(SessionMiddleware):
    def process_response(self, request, response):
        if getattr(request, "fon_sorovi", False) and not request.session.modified:
            return response
        return super().process_response(request, response)
