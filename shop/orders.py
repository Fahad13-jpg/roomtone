"""Every change to an order or to stock goes through these functions, so the rules hold for customers, staff and Stripe alike."""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from . import store
from .models import Discount, Order, OrderEvent, OrderItem, StockChange, Variant
from .pricing import quote, usable

S = Order.Status
# What staff may do next. Cancel also returns the stock and the money.
NEXT = {
    S.PAID: [S.MIXING, S.CANCELED],
    S.MIXING: [S.SHIPPED, S.CANCELED],
    S.SHIPPED: [S.DELIVERED],
}


class OrderError(Exception):
    pass


class OutOfStock(OrderError):
    def __init__(self, title):
        super().__init__(f"{title} has just sold out in the quantity you want. Please change your cart.")


def take(needed):
    """Take stock with one conditional update per row. Two buyers can never both get the last can."""
    for pk, amount in sorted(needed.items()):
        if not Variant.objects.filter(pk=pk, stock__gte=amount).update(stock=F("stock") - amount):
            raise OutOfStock(str(Variant.objects.get(pk=pk)))


def give_back(order):
    for item in order.items.exclude(variant=None).order_by("variant_id"):
        Variant.objects.filter(pk=item.variant_id).update(stock=F("stock") + item.quantity)


def event(order, text, by=None):
    OrderEvent.objects.create(order=order, text=text, by=by)


def place(*, request_key, lines, code, user, data):
    """Create an unpaid order and set its stock aside. Sending the same form twice returns the first order."""
    release_expired()
    existing = Order.objects.filter(request_key=request_key).first()
    if existing:
        return existing
    if not lines:
        raise OrderError("Your cart is empty.")
    try:
        with transaction.atomic():
            q = quote(lines, code, data["state"])
            if code and not q.code:
                raise OrderError(q.code_error)
            needed = {}
            for line in lines:
                needed[line.variant.pk] = needed.get(line.variant.pk, 0) + line.quantity
            take(needed)
            if q.code and not usable(q.code).update(uses=F("uses") + 1):
                raise OrderError("That code has just been used up.")
            order = Order.objects.create(
                request_key=request_key, user=user, subtotal=q.subtotal, discount=q.discount, discount_code=q.code,
                shipping=q.shipping, tax=q.tax, total=q.total,
                hold_until=timezone.now() + timedelta(minutes=store.HOLD_MINUTES), **data)
            OrderItem.objects.bulk_create([OrderItem(order=order, **line.snapshot()) for line in lines])
            event(order, "Order placed, waiting for payment.")
    except IntegrityError:  # the same form arrived twice at the same moment
        existing = Order.objects.filter(request_key=request_key).first()
        if existing:
            return existing
        raise
    return order


def _close(order, status, text, by=None):
    give_back(order)
    if order.discount_code:
        Discount.objects.filter(code=order.discount_code, uses__gt=0).update(uses=F("uses") - 1)
    order.status = status
    order.save(update_fields=["status"])
    event(order, text, by)


def release_expired():
    """Return stock held by orders that were never paid. Runs before each new order and once a day."""
    done = 0
    for pk in Order.objects.filter(status=S.PENDING, hold_until__lt=timezone.now()).values_list("pk", flat=True)[:50]:
        with transaction.atomic():
            order = Order.objects.select_for_update().get(pk=pk)
            if order.status == S.PENDING:
                _close(order, S.EXPIRED, "Not paid in time. The items went back on the shelf.")
                done += 1
    return done


def mark_paid(order_pk, *, ref, test):
    """Safe to call more than once: payment services repeat their messages. Returns True the first time only."""
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order_pk)
        if order.status not in (S.PENDING, S.EXPIRED):
            return False
        if order.status == S.EXPIRED:  # paid in the last second: take the stock again if we still can
            needed = {}
            for item in order.items.exclude(variant=None):
                needed[item.variant_id] = needed.get(item.variant_id, 0) + item.quantity
            try:
                with transaction.atomic():
                    take(needed)
            except OutOfStock:
                order.payment_ref, order.test_payment, order.paid_at = ref, test, timezone.now()
                order.save(update_fields=["payment_ref", "test_payment", "paid_at"])
                event(order, "Paid after the hold ran out and the items are gone. Refund this order.")
                return False
        order.status, order.payment_ref, order.test_payment, order.paid_at = S.PAID, ref, test, timezone.now()
        order.save(update_fields=["status", "payment_ref", "test_payment", "paid_at"])
        event(order, "Test payment approved. No money was charged." if test else "Payment received.")
        return True


def abandon(order_pk):
    """The customer turned the payment down, so the stock does not need to wait."""
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order_pk)
        if order.status == S.PENDING:
            _close(order, S.EXPIRED, "Payment was declined. Nothing was charged.")


def cancel(order_pk, *, refund, by=None):
    """refund(order) must return the money or raise. The order is only canceled if that worked."""
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order_pk)
        allowed = S.CANCELED in NEXT.get(order.status, []) if by else order.can_cancel
        if not allowed:
            raise OrderError("This order can no longer be canceled.")
        mixed = order.status == S.MIXING
        refund(order)
        if mixed:  # tinted paint cannot be sold again
            order.status = S.CANCELED
            order.save(update_fields=["status"])
            event(order, "Canceled after mixing had started. Stock was not returned.", by)
        else:
            _close(order, S.CANCELED, "Canceled by the customer before mixing." if not by else "Canceled by the shop.", by)
        order.refunded = True
        order.save(update_fields=["refunded"])
        event(order, "Test payment reversed." if order.test_payment else "Refund sent.", by)
        return order


def advance(order_pk, to, *, by, tracking=""):
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order_pk)
        if to not in NEXT.get(order.status, []) or to == S.CANCELED:
            raise OrderError("This order changed in the meantime. Check it and try again.")
        if to == S.SHIPPED and not tracking:
            raise OrderError("Enter the tracking number first.")
        order.status = to
        if tracking:
            order.tracking = tracking
        order.save(update_fields=["status", "tracking"])
        event(order, {S.MIXING: "Mixing started.", S.SHIPPED: f"Shipped. Tracking number {tracking}.", S.DELIVERED: "Delivered."}[to], by)
        return order


def adjust_stock(variant_pk, amount, reason, by):
    with transaction.atomic():
        changed = Variant.objects.filter(pk=variant_pk, stock__gte=max(0, -amount)).update(stock=F("stock") + amount)
        if not changed:
            raise OrderError("That would take the stock below zero.")
        StockChange.objects.create(variant_id=variant_pk, amount=amount, reason=reason, by=by)
