from datetime import timedelta

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from shop import store
from shop.models import Message, Order, RateHit
from shop.orders import release_expired


class Command(BaseCommand):
    help = f"Release unpaid orders and erase personal details older than {store.KEEP_DAYS} days, as the privacy page promises. Run it daily."

    def handle(self, *args, **options):
        released = release_expired()
        limit = timezone.now() - timedelta(days=store.KEEP_DAYS)
        # The amounts stay for the books. The person does not.
        erased = Order.objects.filter(created_at__lt=limit).exclude(email="").update(
            email="", name="Erased", phone="", address1="Erased", address2="", city="", zip="", note="", user=None)
        Message.objects.filter(created_at__lt=limit).delete()
        Order.objects.filter(status=Order.Status.EXPIRED, created_at__lt=timezone.now() - timedelta(days=30)).delete()
        RateHit.objects.filter(window__lt=timezone.now() - timedelta(days=1)).delete()
        call_command("clearsessions")
        self.stdout.write(f"Released {released} unpaid orders, erased details on {erased}.")
