import json
import re
import threading
import uuid
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import Permission, User
from django.core import mail as outbox
from django.core.management import call_command
from django.db import IntegrityError, connection, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import orders, payments, store
from .calculator import estimate
from .models import Color, Discount, Message, Order, Product, SavedColor, Variant
from .pricing import Line, quote

S = Order.Status
BUYER = {"email": "dana@example.com", "name": "Dana Reed", "address1": "12 Walnut St", "address2": "", "city": "Austin",
         "state": "TX", "zip": "78701", "phone": "", "note": ""}


def paint(size="Gallon", slug="blueprint", finish="eggshell-wall-paint"):
    color = Color.objects.get(slug=slug)
    return Variant.objects.get(product__slug=finish, size=size, base=color.base), color


def place(n=1, **kw):
    variant, color = paint()
    return orders.place(request_key=kw.pop("key", uuid.uuid4()), lines=[Line(variant, color, n)], code=kw.pop("code", ""), user=kw.pop("user", None), data={**BUYER, **kw})


class Shop(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed", verbosity=0)
        cls.staff = User.objects.create_user("worker", password="a long enough phrase", is_staff=True)
        cls.staff.user_permissions.set(Permission.objects.filter(content_type__app_label="shop"))

    def add(self, **data):
        return self.client.post(reverse("cart_add"), {"product": "eggshell-wall-paint", "color": "blueprint", "size": "Gallon", "quantity": 1, **data})

    def check_out(self, **data):
        return self.client.post(reverse("checkout"), {**BUYER, "request_key": uuid.uuid4(), "policy": "on", **data})


class Pages(Shop):
    def test_every_public_page_opens(self):
        names = ["home", "colors", "visualizer", "calculator", "products", "cart", "track", "saved", "login", "signup", "guide", "help", "about",
                 "contact", "privacy", "terms", "robots", "sitemap"]
        paths = [reverse(n) for n in names] + [c.get_absolute_url() for c in Color.objects.all()[::6]] + [p.get_absolute_url() for p in Product.objects.exclude(kind="sample")]
        for path in paths:
            with self.subTest(path):
                self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.get("/nothing-here/").status_code, 404)

    def test_no_inline_code_and_strict_headers(self):
        for path in [reverse("home"), reverse("visualizer"), reverse("color", args=["dijon"]), reverse("calculator")]:
            response = self.client.get(path)
            self.assertNotRegex(response.content.decode(), r"(?i)<style|\sstyle=|\son[a-z]+=\"|<script(?![^>]*src=)")
            self.assertIn("default-src 'none'", response["Content-Security-Policy"])
            self.assertNotIn("unsafe", response["Content-Security-Policy"])
            self.assertEqual(response["X-Frame-Options"], "DENY")

    def test_palette_holds_every_color(self):
        path = re.search(r"/palette-[\w-]+\.css", self.client.get("/").content.decode()).group()
        css = self.client.get(path).content.decode()
        for c in Color.objects.all():
            self.assertIn(c.hex, css)

    def test_text_on_every_color_is_readable(self):
        from .models import luminance
        for c in Color.objects.all():
            light = luminance(c.hex)
            ratio = 1.05 / (light + .05) if c.dark else (light + .05) / .0596
            with self.subTest(c.name):
                self.assertGreaterEqual(ratio, 4.5)

    def test_filters(self):
        found = self.client.get(reverse("colors"), {"family": "blue", "depth": "deep"}).context["colors"]
        self.assertTrue(found)
        self.assertTrue(all(c.family == "blue" and c.depth == "deep" for c in found))
        self.assertEqual([c.slug for c in self.client.get(reverse("colors"), {"q": "dijon"}).context["colors"]], ["dijon"])
        self.assertEqual(self.client.get(reverse("colors"), {"family": "' OR 1=1", "q": "\x00<b>"}).status_code, 200)


class Calculator(Shop):
    def test_doors_windows_and_rounding(self):
        e = estimate(length=14, width=12, height=8, doors=1, windows=2, coats=2)
        self.assertEqual((e.area, e.gallons, e.quarts), (365, 2, 0))
        self.assertEqual(estimate(length=8, width=0, height=8, doors=0, windows=0, coats=1).cans, "1 quart")
        self.assertGreater(estimate(length=5, width=0, height=8, doors=9, windows=9, coats=1).area, 0)

    def test_the_cans_always_cover_the_wall(self):
        for length in range(4, 40, 3):
            for coats in (1, 2, 3):
                e = estimate(length=length, width=10, height=8, doors=1, windows=1, coats=coats)
                self.assertGreaterEqual(e.gallons * store.COVERAGE + e.quarts * store.QUART_COVERAGE + 1, e.to_cover)

    def test_page_and_adding_to_cart(self):
        data = {"shape": "room", "length": "14.5", "width": "12", "height": "8", "doors": 1, "windows": 2, "coats": 2, "finish": "eggshell-wall-paint", "color": "dijon", "primer": "on"}
        self.assertContains(self.client.get(reverse("calculator"), data), "gallon")
        self.assertRedirects(self.client.post(reverse("calculator"), data), reverse("cart"))
        self.assertGreaterEqual(len(self.client.session["cart"]), 2)
        self.assertEqual(self.client.get(reverse("calculator"), {"length": "banana", "shape": "room"}).status_code, 200)


class Prices(Shop):
    def lines(self, n, slug="eggshell-wall-paint"):
        v, c = paint(finish=slug)
        return [Line(v, c, n)]

    def test_shipping_and_tax(self):
        q = quote(self.lines(1), state="PA")
        self.assertEqual((q.subtotal, q.shipping, q.tax, q.total), (6600, 1200, 468, 8268))
        self.assertEqual(quote(self.lines(1), state="TX").tax, 0)
        self.assertEqual(quote(self.lines(3)).shipping, 0)

    def test_samples(self):
        v, c = Variant.objects.get(product__kind="sample"), Color.objects.first()
        self.assertEqual(quote([Line(v, c, 4)]).shipping, 400)
        self.assertEqual(quote([Line(v, c, 5)]).shipping, 0)

    def test_code(self):
        self.assertEqual(quote(self.lines(1), "FIRSTCOAT").discount, 660)
        self.assertIn("works on orders", quote([Line(Variant.objects.get(product__slug="blue-tape", size="One roll"), None, 1)], "FIRSTCOAT").code_error)
        Discount.objects.update(ends=timezone.now() - timedelta(days=1))
        self.assertTrue(quote(self.lines(1), "FIRSTCOAT").code_error)

    def test_free_shipping_counts_after_the_discount(self):
        q = quote(self.lines(2) + [Line(Variant.objects.get(product__slug="everything-kit"), None, 1)], "FIRSTCOAT")
        self.assertEqual(q.shipping, 0 if q.goods >= 15000 else 1200)


class Cart(Shop):
    def test_the_base_follows_the_color_whatever_the_browser_sends(self):
        self.add(base="light", price=1)
        variant = Variant.objects.get(pk=next(iter(self.client.session["cart"])).split(":")[0])
        self.assertEqual(variant.base, "deep")
        self.assertContains(self.client.get(reverse("cart")), "$66")

    def test_bad_input(self):
        for bad in ({"product": "x"}, {"color": ""}, {"color": "x"}, {"size": "Bucket"}, {"quantity": "many"}):
            with self.subTest(bad):
                self.assertEqual(self.add(**bad).status_code, 400)
        self.assertNotIn("cart", self.client.session)
        self.add(quantity=-5)
        self.assertEqual(list(self.client.session["cart"].values()), [1])

    def test_stock_is_shared_by_colors_on_one_base(self):
        variant, _ = paint()
        Variant.objects.filter(pk=variant.pk).update(stock=3)
        self.add(quantity=2)
        self.add(quantity=2, color="night-bus")
        self.assertEqual(sum(self.client.session["cart"].values()), 2)

    def test_change_and_remove(self):
        self.add()
        key = next(iter(self.client.session["cart"]))
        self.client.post(reverse("cart_change"), {"key": key, "quantity": 4})
        self.assertEqual(self.client.session["cart"][key], 4)
        self.client.post(reverse("cart_change"), {"key": key, "quantity": 0})
        self.assertEqual(self.client.session["cart"], {})


class Checkout(Shop):
    def test_buy_pay_and_cancel(self):
        variant, _ = paint()
        self.add(quantity=2)
        response = self.check_out()
        order = Order.objects.get()
        self.assertRedirects(response, reverse("pay", args=[order.token]))
        variant.refresh_from_db()
        before = variant.stock
        self.assertEqual((order.status, order.total), (S.PENDING, 13200 + 1200))
        self.client.post(reverse("pay", args=[order.token]), {"result": "approve"})
        order_page = self.client.get(order.get_absolute_url())
        self.assertContains(order_page, "Thank you")
        self.assertIn("no-store", order_page["Cache-Control"])
        self.assertNotIn("cart", self.client.session)
        self.client.post(reverse("order_cancel", args=[order.token]))
        order.refresh_from_db()
        variant.refresh_from_db()
        self.assertEqual((order.status, order.refunded, variant.stock), (S.CANCELED, True, before + 2))
        self.client.post(reverse("order_cancel", args=[order.token]))
        variant.refresh_from_db()
        self.assertEqual(variant.stock, before + 2)

    def test_the_order_page_can_send_its_own_forms(self):
        """A no-referrer page makes browsers send "Origin: null", which the forgery check rightly refuses."""
        page = self.client.get(place().get_absolute_url())
        self.assertNotIn("no-referrer", page.content.decode() + page["Referrer-Policy"])

    def test_declined(self):
        variant, _ = paint()
        self.add()
        self.check_out()
        order = Order.objects.get()
        self.client.post(reverse("pay", args=[order.token]), {"result": "decline"})
        order.refresh_from_db()
        self.assertEqual((order.status, Variant.objects.get(pk=variant.pk).stock), (S.EXPIRED, variant.stock))
        self.assertTrue(self.client.session["cart"])

    def test_the_server_checks_every_field(self):
        self.add()
        for bad in ({"email": "nope"}, {"name": ""}, {"state": "HI"}, {"zip": "1234"}, {"address1": "P.O. Box 12"}, {"policy": ""}, {"request_key": "x"}, {"city": ""}):
            with self.subTest(bad):
                self.assertEqual(self.check_out(**bad).status_code, 422)
        self.assertFalse(Order.objects.exists())

    def test_prices_in_the_form_are_ignored(self):
        self.add()
        self.check_out(total=1, subtotal=1, status="paid", shipping=0)
        order = Order.objects.get()
        self.assertEqual((order.total, order.status), (7800, S.PENDING))

    def test_sending_twice_makes_one_order(self):
        self.add()
        key = uuid.uuid4()
        self.check_out(request_key=key)
        self.check_out(request_key=key)
        self.assertEqual(Order.objects.count(), 1)

    def test_sold_out_at_checkout(self):
        variant, _ = paint()
        self.add(quantity=2)
        Variant.objects.filter(pk=variant.pk).update(stock=1)
        self.assertContains(self.check_out(), "sold out", status_code=422)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock, 1)

    def test_unpaid_orders_give_the_stock_back(self):
        variant, _ = paint()
        order = place(2)
        Order.objects.update(hold_until=timezone.now() - timedelta(minutes=1))
        self.assertEqual((orders.release_expired(), orders.release_expired()), (1, 0))
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock, variant.stock)
        self.assertTrue(orders.mark_paid(order.pk, ref="late", test=True))
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock, variant.stock - 2)

    def test_the_database_refuses_a_wrong_total(self):
        order = place()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Order.objects.filter(pk=order.pk).update(total=1)

    def test_code_is_counted_and_returned(self):
        order = place(code="FIRSTCOAT")
        self.assertEqual(Discount.objects.get(code="FIRSTCOAT").uses, 1)
        orders.abandon(order.pk)
        self.assertEqual(Discount.objects.get(code="FIRSTCOAT").uses, 0)

    def test_tracking_needs_number_and_email(self):
        order = place()
        self.assertEqual(self.client.post(reverse("track"), {"number": order.number, "email": "other@example.com"}).status_code, 422)
        self.assertRedirects(self.client.post(reverse("track"), {"number": order.number[3:].lower(), "email": "DANA@example.com"}), order.get_absolute_url())


@override_settings(STRIPE_SECRET_KEY="sk_test_x", STRIPE_WEBHOOK_SECRET="whsec_test")
class Stripe(Shop):
    def send(self, order, amount=None, kind="completed", secret="whsec_test"):
        import hashlib
        import hmac
        import time
        body = json.dumps({"id": "evt_1", "object": "event", "livemode": False, "type": f"checkout.session.{kind}", "data": {"object": {
            "object": "checkout.session", "client_reference_id": str(order.token), "payment_status": "paid", "currency": "usd",
            "amount_total": order.total if amount is None else amount, "payment_intent": "pi_1"}}})
        at = int(time.time())
        sign = hmac.new(secret.encode(), f"{at}.{body}".encode(), hashlib.sha256).hexdigest()
        return self.client.post(reverse("stripe_webhook"), body, content_type="application/json", headers={"Stripe-Signature": f"t={at},v1={sign}"})

    def test_only_signed_messages_with_the_right_amount_count(self):
        order = place()
        self.assertEqual(self.send(order, secret="whsec_wrong").status_code, 400)
        self.send(order, amount=1)
        order.refresh_from_db()
        self.assertEqual(order.status, S.PENDING)
        for _ in range(2):  # Stripe repeats its messages
            self.assertEqual(self.send(order).status_code, 200)
        order.refresh_from_db()
        self.assertEqual((order.status, order.payment_ref, order.events.count()), (S.PAID, "pi_1", 2))

    def test_the_test_page_is_off(self):
        order = place()
        self.client.post(reverse("pay", args=[order.token]), {"result": "approve"})
        order.refresh_from_db()
        self.assertEqual(order.status, S.PENDING)

    def test_no_refund_no_cancel(self):
        order = place()
        orders.mark_paid(order.pk, ref="pi_1", test=False)
        with mock.patch.object(payments, "refund", side_effect=payments.PaymentError("no")):
            self.client.post(reverse("order_cancel", args=[order.token]))
        order.refresh_from_db()
        self.assertEqual(order.status, S.PAID)


class Accounts(Shop):
    def test_sign_up_keeps_saved_colors_and_fills_in_checkout(self):
        self.client.post(reverse("save_color", args=["dijon"]))
        data = {"name": "Dana", "email": "Dana@Example.com", "password": "seven small blue doors"}
        self.assertRedirects(self.client.post(reverse("signup"), data), reverse("account"))
        self.assertEqual(SavedColor.objects.get().color.slug, "dijon")
        self.add()
        self.assertContains(self.client.get(reverse("checkout")), "dana@example.com")

    def test_weak_passwords_and_outside_redirects(self):
        self.assertEqual(self.client.post(reverse("signup"), {"name": "D", "email": "d@example.com", "password": "short"}).status_code, 422)
        response = self.client.post(reverse("signup"), {"name": "D", "email": "d@example.com", "password": "seven small blue doors", "next": "https://evil.example/"})
        self.assertRedirects(response, reverse("account"))

    def test_password_guessing_is_slowed(self):
        codes = [self.client.post(reverse("login"), {"username": "worker", "password": "x"}).status_code for _ in range(12)]
        self.assertEqual(codes[-1], 429)

    def test_forms_need_a_token(self):
        client = self.client_class(enforce_csrf_checks=True)
        for name in ("cart_add", "cart_change", "contact", "signup", "staff_demo"):
            with self.subTest(name):
                self.assertEqual(client.post(reverse(name)).status_code, 403)

    def test_contact_trap(self):
        data = {"topic": "other", "name": "D", "email": "d@example.com", "text": "Hello there"}
        self.client.post(reverse("contact"), {**data, "website": "spam"})
        self.assertFalse(Message.objects.filter(name="D").exists())
        self.client.post(reverse("contact"), {**data, "text": "<script>alert(1)</script>"})
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse("staff_inbox")), "&lt;script&gt;")


class Staff(Shop):
    def test_pages_are_closed_to_customers(self):
        order = place()
        paths = [reverse(n) for n in ("staff_overview", "staff_orders", "staff_mixing", "staff_stock", "staff_inbox")] + [reverse("staff_order", args=[order.number])]
        for path in paths:
            self.assertEqual(self.client.get(path).status_code, 302)
        self.client.force_login(User.objects.create_user("shopper", password="x"))
        for path in paths:
            self.assertEqual(self.client.get(path).status_code, 403)
        self.client.force_login(self.staff)
        for path in paths:
            with self.subTest(path):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_an_order_moves_one_step_at_a_time(self):
        self.client.force_login(self.staff)
        order = place()
        step = lambda **d: (self.client.post(reverse("staff_order_step", args=[order.number]), d), order.refresh_from_db())[1]
        step(to="shipped", tracking="1Z1")
        self.assertEqual(order.status, S.PENDING)
        orders.mark_paid(order.pk, ref="t", test=True)
        step(to="mixing")
        step(to="shipped")
        self.assertEqual(order.status, S.MIXING)
        self.client.post(reverse("order_cancel", args=[order.token]))  # too late for the customer
        order.refresh_from_db()
        self.assertEqual(order.status, S.MIXING)
        step(to="shipped", tracking="1Z 999")
        self.assertEqual((order.status, order.tracking), (S.SHIPPED, "1Z999"))
        self.assertEqual(order.events.last().by, self.staff)

    def test_mixed_paint_is_not_put_back(self):
        variant, _ = paint()
        order = place(2)
        orders.mark_paid(order.pk, ref="t", test=True)
        orders.advance(order.pk, S.MIXING, by=self.staff)
        orders.cancel(order.pk, refund=payments.refund, by=self.staff)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock, variant.stock - 2)

    def test_stock_cannot_go_below_zero(self):
        variant, _ = paint()
        self.client.force_login(self.staff)
        self.client.post(reverse("staff_stock_change"), {"variant": variant.pk, "amount": -9999, "reason": "Damaged"})
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock, variant.stock)
        self.client.post(reverse("staff_stock_change"), {"variant": variant.pk, "amount": 5, "reason": "Delivery"})
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock, variant.stock + 5)

    @override_settings(DEMO_MODE=True)
    def test_demo_sees_no_details_and_changes_nothing(self):
        order = place(note="Ring twice")
        orders.mark_paid(order.pk, ref="t", test=True)
        self.client.post(reverse("staff_demo"))
        for path in (reverse("staff_orders"), reverse("staff_order", args=[order.number])):
            page = self.client.get(path).content.decode()
            for private in ("Dana", "dana@", "Walnut", "78701", "Ring twice", str(order.token)):
                self.assertNotIn(private, page)
        self.assertNotContains(self.client.get(reverse("staff_orders"), {"q": "dana"}), order.number)
        self.assertEqual(self.client.post(reverse("staff_order_step", args=[order.number]), {"to": "mixing"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("staff_stock_change")).status_code, 403)
        self.assertNotEqual(self.client.get("/catalog-admin/").status_code, 200)

    @override_settings(DEMO_MODE=True)
    def test_demo_visitors_cannot_see_each_others_orders(self):
        self.client.post(reverse("staff_demo"))
        self.add()
        self.check_out()
        self.assertIsNone(Order.objects.get().user)
        other = self.client_class()
        other.post(reverse("staff_demo"))
        other.post(reverse("cart_add"), {"product": "blue-tape", "size": "One roll"})
        self.assertNotContains(other.get(reverse("checkout")), "Walnut")
        self.assertRedirects(other.get(reverse("account")), reverse("staff_overview"))

    def test_demo_is_off_by_default(self):
        with override_settings(DEMO_MODE=False):
            self.assertEqual(self.client.post(reverse("staff_demo")).status_code, 404)


class Upkeep(Shop):
    def test_no_server_side_cursors(self):
        """They fail at random behind a connection pooler, and only when several people visit at once."""
        self.assertTrue(connection.vendor == "sqlite" or connection.settings_dict["DISABLE_SERVER_SIDE_CURSORS"])

    def test_daily_needs_the_secret(self):
        self.assertEqual(self.client.get(reverse("daily")).status_code, 404)
        with override_settings(CRON_SECRET="s3cret", DEMO_MODE=False):
            self.assertEqual(self.client.get(reverse("daily"), headers={"Authorization": "Bearer no"}).status_code, 404)
            self.assertEqual(self.client.get(reverse("daily"), headers={"Authorization": "Bearer s3cret"}).status_code, 200)

    def test_old_details_are_erased(self):
        order = place()
        Order.objects.update(created_at=timezone.now() - timedelta(days=store.KEEP_DAYS + 1), status=S.DELIVERED)
        call_command("purge_old", verbosity=0)
        order.refresh_from_db()
        self.assertNotIn("Dana", order.name)
        self.assertNotIn("Walnut", order.address1)
        self.assertEqual(order.total, 7800)

    def test_seeding_twice_changes_nothing(self):
        Variant.objects.update(stock=1)
        call_command("seed", verbosity=0)
        self.assertEqual((Color.objects.count(), set(Variant.objects.values_list("stock", flat=True))), (48, {1}))

    @override_settings(EMAIL_HOST="smtp.example")
    def test_order_email(self):
        self.add()
        self.check_out()
        order = Order.objects.get()
        self.client.post(reverse("pay", args=[order.token]), {"result": "approve"})
        self.assertEqual(len(outbox.outbox), 1)
        self.assertIn(order.number, outbox.outbox[0].subject + outbox.outbox[0].body)


class Race(TransactionTestCase):
    def run_all(self, jobs):
        gate, results = threading.Barrier(len(jobs)), []

        def go(job):
            gate.wait()
            try:
                results.append(job())
            except orders.OrderError:
                results.append(None)
            finally:
                connections.close_all()
        threads = [threading.Thread(target=go, args=(j,)) for j in jobs]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(len(results), len(jobs))
        return results

    def setUp(self):
        call_command("seed", verbosity=0)

    def test_eight_people_want_the_last_three_cans(self):
        variant, _ = paint()
        Variant.objects.filter(pk=variant.pk).update(stock=3)
        won = [r for r in self.run_all([place] * 8) if r]
        variant.refresh_from_db()
        self.assertEqual((len(won), variant.stock, Order.objects.count()), (3, 0, 3))

    def test_paid_once_and_canceled_once(self):
        order = place()
        variant, _ = paint()
        self.assertEqual(sum(self.run_all([lambda: orders.mark_paid(order.pk, ref="t", test=True)] * 5)), 1)
        self.assertEqual(len([r for r in self.run_all([lambda: orders.cancel(order.pk, refund=payments.refund)] * 5) if r]), 1)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock, variant.stock + 1)
