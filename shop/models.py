import secrets
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.urls import reverse

from . import store


class Base(models.TextChoices):
    """Paint is tinted to order. Pale colors start from a white base, strong ones from a base with less white in it."""
    LIGHT = "light", "Light base"
    MID = "mid", "Mid base"
    DEEP = "deep", "Deep base"


def luminance(hex_):
    """Relative luminance, 0 to 1. For flat paint this is a close stand-in for LRV."""
    def lin(v):
        v = int(v, 16) / 255
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    return .2126 * lin(hex_[1:3]) + .7152 * lin(hex_[3:5]) + .0722 * lin(hex_[5:7])


class Color(models.Model):
    class Family(models.TextChoices):
        WHITE = "white", "Whites"
        NEUTRAL = "neutral", "Neutrals"
        GRAY = "gray", "Grays"
        BLACK = "black", "Blacks"
        BLUE = "blue", "Blues"
        GREEN = "green", "Greens"
        YELLOW = "yellow", "Yellows"
        PINK = "pink", "Pinks"
        RED = "red", "Reds"
        PURPLE = "purple", "Purples"

    class Undertone(models.TextChoices):
        WARM = "warm", "Warm"
        NEUTRAL = "neutral", "Balanced"
        COOL = "cool", "Cool"

    name = models.CharField(max_length=40, unique=True)
    slug = models.SlugField(max_length=40, unique=True)
    code = models.CharField(max_length=8, unique=True)
    hex = models.CharField(max_length=7, validators=[RegexValidator(r"^#[0-9a-f]{6}$", "Use six lowercase digits, like #2f5d50.")])
    family = models.CharField(max_length=8, choices=Family)
    undertone = models.CharField(max_length=8, choices=Undertone)
    blurb = models.CharField(max_length=240)
    trim = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    partner = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    accent = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    lrv = models.PositiveSmallIntegerField(editable=False, default=0)
    position = models.PositiveSmallIntegerField(default=0)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "id"]

    def save(self, *args, **kwargs):
        self.lrv = round(luminance(self.hex) * 100)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("color", args=[self.slug])

    @property
    def base(self):
        return Base.LIGHT if self.lrv >= 55 else Base.MID if self.lrv >= 18 else Base.DEEP

    @property
    def dark(self):
        """True when white text reads better on this color than near-black text."""
        light = luminance(self.hex)
        return 1.05 / (light + .05) > (light + .05) / .0596

    @property
    def depth(self):
        return "light" if self.lrv >= 55 else "mid" if self.lrv >= 18 else "deep"

    def __str__(self):
        return f"{self.name} {self.code}"


class Product(models.Model):
    class Kind(models.TextChoices):
        SAMPLE = "sample", "Sample"
        PAINT = "paint", "Wall and trim paint"
        PRIMER = "primer", "Primer and ceiling paint"
        TOOL = "tool", "Tools"

    name = models.CharField(max_length=60, unique=True)
    slug = models.SlugField(max_length=60, unique=True)
    kind = models.CharField(max_length=8, choices=Kind)
    short = models.CharField(max_length=140)
    description = models.TextField(max_length=1200)
    details = models.TextField(max_length=1200, blank=True, help_text="One fact per line, written as Label: value")
    position = models.PositiveSmallIntegerField(default=0)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "id"]

    @property
    def tinted(self):
        return self.kind in (self.Kind.SAMPLE, self.Kind.PAINT)

    @property
    def facts(self):
        return [line.partition(": ")[::2] for line in self.details.splitlines() if ": " in line]

    def get_absolute_url(self):
        return reverse("product", args=[self.slug])

    def __str__(self):
        return self.name


class Variant(models.Model):
    """Something with its own price and stock. Paint is counted per base because the color is mixed when ordered."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    size = models.CharField(max_length=30)
    base = models.CharField(max_length=5, choices=Base, blank=True)
    sku = models.CharField(max_length=24, unique=True)
    price = models.PositiveIntegerField(help_text="In cents", validators=[MinValueValidator(1), MaxValueValidator(100_000)])
    stock = models.PositiveIntegerField(default=0)
    low_at = models.PositiveIntegerField(default=10, help_text="Staff see a warning at or below this number.")
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["product__position", "position", "id"]
        constraints = [models.UniqueConstraint(fields=["product", "size", "base"], name="one_variant_per_size_and_base")]

    @property
    def low(self):
        return self.stock <= self.low_at

    def __str__(self):
        return f"{self.product}, {self.size}{f', {self.get_base_display().lower()}' if self.base else ''}"


class Discount(models.Model):
    code = models.CharField(max_length=20, unique=True, validators=[RegexValidator(r"^[A-Z0-9]+$", "Capital letters and digits only.")])
    percent = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(50)])
    minimum = models.PositiveIntegerField(default=0, help_text="Smallest order in cents")
    ends = models.DateTimeField(null=True, blank=True)
    max_uses = models.PositiveIntegerField(null=True, blank=True)
    uses = models.PositiveIntegerField(default=0, editable=False)
    active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.code}, {self.percent}% off"


def order_number():
    """Short enough to read out over the phone, random enough that nobody can count our orders."""
    return "RT-" + "".join(secrets.choice("23456789ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(7))


class Order(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for payment"
        PAID = "paid", "Paid"
        MIXING = "mixing", "Being mixed"
        SHIPPED = "shipped", "Shipped"
        DELIVERED = "delivered", "Delivered"
        CANCELED = "canceled", "Canceled"
        EXPIRED = "expired", "Not paid in time"

    token = models.UUIDField(unique=True, default=uuid.uuid4, editable=False, help_text="Secret part of the customer's order link.")
    number = models.CharField(max_length=12, unique=True, default=order_number, editable=False)
    request_key = models.UUIDField(unique=True, help_text="Makes a repeated submission return the same order.")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="orders")
    status = models.CharField(max_length=9, choices=Status, default=Status.PENDING)
    email = models.EmailField()
    name = models.CharField(max_length=80)
    phone = models.CharField(max_length=24, blank=True)
    address1 = models.CharField(max_length=100)
    address2 = models.CharField(max_length=60, blank=True)
    city = models.CharField(max_length=60)
    state = models.CharField(max_length=2, choices=store.STATES)
    zip = models.CharField(max_length=10)
    note = models.CharField(max_length=300, blank=True)
    subtotal = models.PositiveIntegerField()
    discount = models.PositiveIntegerField(default=0)
    discount_code = models.CharField(max_length=20, blank=True)
    shipping = models.PositiveIntegerField()
    tax = models.PositiveIntegerField()
    total = models.PositiveIntegerField()
    payment_ref = models.CharField(max_length=120, blank=True, db_index=True)
    test_payment = models.BooleanField(default=True)
    refunded = models.BooleanField(default=False)
    tracking = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    hold_until = models.DateTimeField()
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "-created_at"]), models.Index(fields=["email"])]
        constraints = [models.CheckConstraint(
            condition=Q(total=models.F("subtotal") - models.F("discount") + models.F("shipping") + models.F("tax")), name="order_total_adds_up")]

    def get_absolute_url(self):
        return reverse("order", args=[self.token])

    @property
    def can_cancel(self):
        return self.status == self.Status.PAID

    def __str__(self):
        return self.number


class OrderItem(models.Model):
    """A copy of what was bought at the price it was bought for. Later catalog changes must not rewrite it."""
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey(Variant, null=True, on_delete=models.SET_NULL)
    color = models.ForeignKey(Color, null=True, blank=True, on_delete=models.SET_NULL)
    title = models.CharField(max_length=120)
    detail = models.CharField(max_length=120, blank=True)
    sku = models.CharField(max_length=24)
    price = models.PositiveIntegerField()
    quantity = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        ordering = ["id"]
        constraints = [models.CheckConstraint(condition=Q(quantity__gte=1, quantity__lte=store.MAX_PER_LINE), name="item_quantity_in_range")]

    @property
    def total(self):
        return self.price * self.quantity


class OrderEvent(models.Model):
    """What happened to an order and who did it. by is empty for the customer and for automatic steps."""
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="events")
    text = models.CharField(max_length=160)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["at", "id"]


class StockChange(models.Model):
    """Corrections and deliveries entered by staff. Sales are recorded on the orders themselves."""
    variant = models.ForeignKey(Variant, on_delete=models.CASCADE, related_name="changes")
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    amount = models.IntegerField()
    reason = models.CharField(max_length=80)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at"]


class SavedColor(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_colors")
    color = models.ForeignKey(Color, on_delete=models.CASCADE, related_name="+")
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at"]
        constraints = [models.UniqueConstraint(fields=["user", "color"], name="save_a_color_once")]


class Message(models.Model):
    class Topic(models.TextChoices):
        COLOR = "color", "Help choosing a color"
        ORDER = "order", "A question about my order"
        TRADE = "trade", "Trade or large project"
        OTHER = "other", "Something else"

    topic = models.CharField(max_length=6, choices=Topic)
    name = models.CharField(max_length=80)
    email = models.EmailField()
    text = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    answered_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class RateHit(models.Model):
    """Counter for one caller in one time window. Kept in the database so every worker shares it."""
    key = models.CharField(max_length=80)
    window = models.DateTimeField()
    hits = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["key", "window"], name="one_counter_per_window")]
