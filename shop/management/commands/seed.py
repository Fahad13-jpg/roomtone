import colorsys
import os
import random
import uuid
from datetime import timedelta

from django.contrib.auth.models import Group, Permission, User
from django.contrib.auth.password_validation import validate_password
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from shop import store
from shop.catalog import COLORS, PRODUCTS
from shop.models import Color, Discount, Message, Order, OrderEvent, OrderItem, Product, Variant
from shop.pricing import Line, quote

STAFF = ["view_order", "change_order", "view_variant", "change_variant", "view_message", "change_message"]


def hue(hex_):
    return colorsys.rgb_to_hls(*(int(hex_[i:i + 2], 16) / 255 for i in (1, 3, 5)))


def companions(color, every):
    """Trim: the white with the same undertone. Partner: a quiet color of the other depth. Accent: opposite on the color wheel."""
    by_name = {c.name: c for c in every}
    trim = by_name[{"warm": "Paper Cup", "cool": "Salt Flat", "neutral": "Fresh Primer"}[color.undertone]]
    if color.family == "white":
        trim = by_name["Fresh Primer"] if color.name != "Fresh Primer" else by_name["Salt Flat"]
    quiet = [c for c in every if c.family in ("neutral", "gray") and c.pk != color.pk and c.undertone in (color.undertone, "neutral")]
    partner = max(quiet, key=lambda c: (min(abs(c.lrv - color.lrv), 45), -c.position))
    h, light, _ = hue(color.hex)
    strong = [c for c in every if c.family not in ("white", "neutral", "gray", "black", color.family)]
    accent = min(strong, key=lambda c: abs(((hue(c.hex)[0] - h) % 1) - .5) + (.35 if abs(hue(c.hex)[1] - light) < .15 else 0))
    return trim, partner, accent


class Command(BaseCommand):
    help = "Create the colors, products, staff group and first owner. Safe to repeat: existing rows are left alone."

    def add_arguments(self, parser):
        parser.add_argument("--sample-orders", action="store_true", help="Also add made-up orders so the staff pages have something to show.")

    @transaction.atomic
    def handle(self, *args, sample_orders, **options):
        new = False
        for i, (name, hex_, family, undertone, blurb) in enumerate(COLORS):
            _, created = Color.objects.get_or_create(name=name, defaults={
                "slug": slugify(name), "code": f"RT {i + 1:02}", "hex": hex_, "family": family, "undertone": undertone, "blurb": blurb, "position": i})
            new = new or created
        if new:
            every = list(Color.objects.all())
            for color in every:
                if not color.trim_id:
                    color.trim, color.partner, color.accent = companions(color, every)
                    color.save()
        for i, (name, kind, short, description, details, variants) in enumerate(PRODUCTS):
            product, _ = Product.objects.get_or_create(name=name, defaults={
                "slug": slugify(name), "kind": kind, "short": short, "description": description, "details": details, "position": i})
            for j, (size, base, sku, price, stock) in enumerate(variants):
                Variant.objects.get_or_create(sku=sku, defaults={
                    "product": product, "size": size, "base": base, "price": price, "stock": stock, "position": j, "low_at": max(8, stock // 6)})
        Discount.objects.get_or_create(code="FIRSTCOAT", defaults={"percent": 10, "minimum": 5000})

        team, _ = Group.objects.get_or_create(name="Shop team")
        team.permissions.add(*Permission.objects.filter(content_type__app_label="shop", codename__in=STAFF))
        username, password = os.environ.get("OWNER_USERNAME"), os.environ.get("OWNER_PASSWORD")
        if username and password and not User.objects.filter(is_superuser=True).exists():
            validate_password(password)
            User.objects.create_superuser(username, password=password)
            self.stdout.write(f"Created owner account: {username}")
        if sample_orders:
            self.sample()

    def sample(self):
        """Orders from the last 30 days under obviously made-up names. Each day is filled once, so this can run daily."""
        today, people = timezone.localdate(), ["Amara", "Ben", "Chloe", "Diego", "Emre", "Fatima", "Grace", "Hiro", "Imani", "Jonas"]
        places = [("Philadelphia", "PA", "19103"), ("Columbus", "OH", "43215"), ("Austin", "TX", "78704"), ("Portland", "OR", "97209"), ("Durham", "NC", "27701")]
        colors, variants = list(Color.objects.all()), list(Variant.objects.select_related("product"))
        paint = [v for v in variants if v.product.kind == "paint"]
        other = [v for v in variants if v.product.kind in ("tool", "primer")]
        sheet = next(v for v in variants if v.product.kind == "sample")
        filled = {timezone.localdate(t) for t in Order.objects.filter(email__endswith="@sample.example").values_list("created_at", flat=True)}
        made, S = 0, Order.Status
        popular = [c for c in colors if c.name in {"Billiard Hall", "Paper Cup", "Blueprint", "Porch Fern", "Ballet Flat", "Dijon", "Night Bus", "Calamine"}]
        for ago in range(30, -1, -1):
            day = today - timedelta(days=ago)
            if day in filled:
                continue
            rng = random.Random(day.toordinal())
            for n in range(rng.choice([1, 2, 2, 3, 3, 4]) + (2 if day.weekday() >= 5 else 0)):
                lines = []
                if rng.random() < .55:
                    c = rng.choice(popular if rng.random() < .65 else colors)
                    v = rng.choice([p for p in paint if p.base == c.base])
                    lines.append(Line(v, c, rng.choice([1, 1, 2, 2, 3])))
                    if rng.random() < .5:
                        lines.append(Line(rng.choice(other), None, 1))
                else:
                    lines += [Line(sheet, c, 1) for c in rng.sample(popular, k=rng.choice([2, 3, 5]))]
                city, state, zip_ = rng.choice(places)
                at = timezone.make_aware(timezone.datetime(day.year, day.month, day.day, rng.randrange(8, 22), rng.randrange(60)))
                if at > timezone.now():
                    continue
                q = quote(lines, state=state)
                status = S.DELIVERED if ago > 8 else S.SHIPPED if ago > 3 else rng.choice([S.MIXING, S.SHIPPED]) if ago > 1 else S.PAID
                if rng.random() < .05:
                    status = S.CANCELED
                order = Order.objects.create(
                    request_key=uuid.uuid4(), status=status, name=f"{rng.choice(people)} Sample", email=f"buyer-{day}-{n}@sample.example",
                    phone="", address1=f"{rng.randrange(10, 990)} Example Avenue", city=city, state=state, zip=zip_, subtotal=q.subtotal, shipping=q.shipping,
                    tax=q.tax, total=q.total, hold_until=at, paid_at=at, payment_ref="sample", refunded=status == S.CANCELED,
                    tracking=f"SAMPLE{day:%m%d}{n}" if status in (S.SHIPPED, S.DELIVERED) else "")
                Order.objects.filter(pk=order.pk).update(created_at=at)
                OrderItem.objects.bulk_create([OrderItem(order=order, **line.snapshot()) for line in lines])
                event = OrderEvent.objects.create(order=order, text="Paid. This is a made-up sample order.")
                OrderEvent.objects.filter(pk=event.pk).update(at=at)
                made += 1
        if not Message.objects.exists():
            Message.objects.create(topic="color", name="Mina Sample", email="mina@sample.example",
                                   text="My living room faces north and Salt Flat looks blue on the sheet. Which white would you try next?")
            Message.objects.create(topic="trade", name="Leo Sample", email="leo@sample.example",
                                   text="I am painting six rental apartments in March. Do you have better prices above 20 gallons?")
        if made:
            self.stdout.write(f"Added {made} sample orders.")
