import logging

from django.conf import settings
from django.core.mail import EmailMessage

from . import store

log = logging.getLogger("shop")


def _send(subject, text, to, reply_to=None) -> bool:
    """Plain text, so customer input can never become markup. A failed email never undoes the work it reports."""
    if not settings.EMAIL_HOST or not to:
        return False
    try:
        EmailMessage(subject, text, to=[to], reply_to=[reply_to] if reply_to else None).send()
    except OSError as error:  # SMTP and network errors
        log.warning("Email failed: %s", type(error).__name__)
        return False
    return True


def cents(n):
    return f"${n / 100:,.2f}"


def order_paid(order, link):
    items = "\n".join(f"{i.quantity} x {i.title} ({i.detail})  {cents(i.total)}" for i in order.items.all())
    return _send(f"Your Roomtone order {order.number}",
                 f"Thank you. We have your order and will start mixing on the next working day.\n\n{items}\n\nTotal: {cents(order.total)}\n\n"
                 f"Follow or cancel it here:\n{link}\n\nYou can cancel until mixing starts. Anyone with this link can see the order, so keep it private.\n\n"
                 f"{store.NAME}, {store.PHONE}", order.email)


def order_shipped(order, link):
    return _send(f"Order {order.number} is on its way", f"Tracking number: {order.tracking}\n\nOrder details:\n{link}", order.email)


def order_canceled(order):
    return _send(f"Order {order.number} is canceled", f"We have canceled your order and returned {cents(order.total)}.", order.email)


def new_message(message):
    return _send(f"New message: {message.get_topic_display()}", f"From: {message.name}\n\n{message.text}", settings.ENQUIRY_EMAIL, reply_to=message.email)
