"""Qo'ng'iroq (templates/xabar/_qongiroq.html) o'z ma'lumotini o'zi oladi — sahifa hech narsa bermaydi."""
from django import template

from ..xizmat import holat

register = template.Library()


@register.simple_tag(takes_context=True)
def qongiroq_holati(context):
    request = context.get("request")
    if not hasattr(request, "session") or not request.user.is_authenticated:
        return None
    return holat(request)
