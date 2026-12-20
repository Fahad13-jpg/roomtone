"""Stripe in test mode when keys are set. Otherwise the shop's own test page, which never asks for a card."""
import logging
from datetime import timedelta

import stripe
from django.conf import settings
from django.urls import reverse
from django.utils import timezone

log = logging.getLogger("shop")


class PaymentError(Exception):
    pass


def enabled():
    return bool(settings.STRIPE_SECRET_KEY)


def client():
    return stripe.StripeClient(settings.STRIPE_SECRET_KEY, max_network_retries=2)


def start(order, request):
    """Address where the customer pays."""
    if not enabled():
        return reverse("pay", args=[order.token])
    link = request.build_absolute_uri
    try:
        session = client().checkout.sessions.create(params={
            "mode": "payment", "client_reference_id": str(order.token), "customer_email": order.email,
            "line_items": [{"quantity": 1, "price_data": {"currency": "usd", "unit_amount": order.total, "product_data": {
                "name": f"Roomtone order {order.number}", "description": f"{order.items.count()} items, shipping and tax included"}}}],
            "success_url": link(order.get_absolute_url()), "cancel_url": link(reverse("cart")),
            "payment_intent_data": {"metadata": {"order": order.number}},
            "expires_at": int((timezone.now() + timedelta(minutes=31)).timestamp()),
        }, options={"idempotency_key": f"order-{order.token}"})
    except stripe.StripeError as error:
        log.warning("Stripe checkout failed: %s", type(error).__name__)
        raise PaymentError("The payment page did not open. Nothing was charged. Please try again in a minute.") from error
    return session.url


def refund(order):
    if order.test_payment or not enabled():
        return
    try:
        client().refunds.create(params={"payment_intent": order.payment_ref}, options={"idempotency_key": f"refund-{order.token}"})
    except stripe.StripeError as error:
        log.warning("Stripe refund failed: %s", type(error).__name__)
        raise PaymentError("The refund did not go through, so the order was not canceled. Please try again.") from error


def read_webhook(body, signature):
    """Only messages signed with our secret are believed."""
    return stripe.Webhook.construct_event(body, signature, settings.STRIPE_WEBHOOK_SECRET)
