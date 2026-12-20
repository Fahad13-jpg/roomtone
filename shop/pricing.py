"""All money is worked out here, on the server, from prices in the database. Nothing from the browser is trusted."""
from dataclasses import dataclass

from django.db.models import F, Q
from django.utils import timezone

from . import store
from .models import Discount


@dataclass
class Line:
    variant: object
    color: object
    quantity: int

    @property
    def key(self):
        return f"{self.variant.pk}:{self.color.pk if self.color else 0}"

    @property
    def total(self):
        return self.variant.price * self.quantity

    @property
    def title(self):
        return f"{self.color.name}, {self.variant.product.name.lower()}" if self.color else self.variant.product.name

    @property
    def detail(self):
        return f"{self.color.code}, {self.variant.size.lower()}" if self.color else self.variant.size

    def snapshot(self):
        return {"variant": self.variant, "color": self.color, "title": self.title, "detail": self.detail, "sku": self.variant.sku,
                "price": self.variant.price, "quantity": self.quantity}


@dataclass
class Quote:
    lines: list
    subtotal: int = 0
    discount: int = 0
    code: str = ""
    code_error: str = ""
    shipping: int = 0
    tax: int = 0
    tax_known: bool = False
    free_shipping_gap: int = 0
    samples_only: bool = False
    count: int = 0
    total: int = 0

    @property
    def goods(self):
        return self.subtotal - self.discount


def usable(code):
    now = timezone.now()
    return Discount.objects.filter(Q(ends=None) | Q(ends__gt=now), Q(max_uses=None) | Q(uses__lt=F("max_uses")), code=code, active=True)


def quote(lines, code="", state=""):
    q = Quote(lines=lines, subtotal=sum(line.total for line in lines), count=sum(line.quantity for line in lines))
    if code:
        found = usable(code).first()
        if not found:
            q.code_error = "That code is not valid or has ended."
        elif q.subtotal < found.minimum:
            q.code_error = f"{code} works on orders from ${found.minimum // 100}."
        else:
            q.code, q.discount = code, q.subtotal * found.percent // 100
    goods = q.goods
    q.samples_only = bool(lines) and all(line.variant.product.kind == "sample" for line in lines)
    if not lines:
        q.shipping = 0
    elif q.samples_only:
        q.shipping = 0 if q.count >= store.FREE_SAMPLES_FROM else store.SAMPLE_SHIPPING
    elif goods >= store.FREE_SHIPPING_FROM:
        q.shipping = 0
    else:
        q.shipping, q.free_shipping_gap = store.SHIPPING, store.FREE_SHIPPING_FROM - goods
    q.tax_known = bool(state)
    q.tax = ((goods + q.shipping) * store.TAX_PERMILLE.get(state, 0) + 500) // 1000
    q.total = goods + q.shipping + q.tax
    return q
