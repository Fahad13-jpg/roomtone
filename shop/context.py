from django.conf import settings

from . import cart, payments, store
from .views import palette_version


def shop(request):
    return {"store": store, "cart_count": cart.count(request) if hasattr(request, "session") else 0, "palette_version": palette_version(),
            "demo_mode": settings.DEMO_MODE, "email_on": bool(settings.EMAIL_HOST), "stripe_on": payments.enabled()}
