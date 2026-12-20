import hashlib
import logging
import uuid

import stripe
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.core.management import call_command
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.crypto import constant_time_compare
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import cache_control, never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import cart, mail, orders, payments, store
from .calculator import estimate
from .forms import CalculatorForm, CheckoutForm, MessageForm, NewPasswordForm, SignInForm, SignUpForm, TrackForm
from .limits import allow, client_ip
from .models import Color, Order, Product, SavedColor, Variant
from .pricing import quote

log = logging.getLogger("shop")
get_or_post = require_http_methods(["GET", "HEAD", "POST"])
HERO = ["billiard-hall", "calamine", "blueprint", "dijon", "porch-fern", "beet-salad", "clear-morning"]
DEPTHS = {"light": ("Light", 55, 101), "mid": ("Medium", 18, 55), "deep": ("Deep", 0, 18)}
LIGHTS = {"north": "North", "south": "South", "east": "East", "west": "West"}


def too_many(request):
    return render(request, "notice.html", {
        "title": "Too many attempts", "message": f"Please wait a few minutes and try again, or call us on {store.PHONE}."}, status=429)


def wants_fragment(request):
    return request.headers.get("X-Requested-With") == "fetch"


def all_colors():
    return Color.objects.filter(active=True)


# Colors as a stylesheet

def palette_version():
    version = cache.get("palette")
    if not version:
        rows = "".join(f"{slug}{hex_}" for slug, hex_ in Color.objects.values_list("slug", "hex"))
        version = hashlib.sha256(rows.encode()).hexdigest()[:12]
        cache.set("palette", version, 60)
    return version


@require_safe
def palette(request, version):
    """One class per paint color. The content policy forbids inline styles, and this caches well."""
    rules = "".join(f".c-{c.slug}{{--c:{c.hex};--on:{'#fff' if c.dark else '#0b1a33'}}}\n" for c in Color.objects.all())
    response = HttpResponse(rules, content_type="text/css")
    fresh = version == palette_version()
    response["Cache-Control"] = "public, max-age=31536000, s-maxage=31536000, immutable" if fresh else "no-cache"
    return response


# Looking around

@require_safe
def home(request):
    colors_ = {c.slug: c for c in all_colors()}
    everything = list(colors_.values())
    scenes = (("living", "ballet-flat"), ("kitchen", "butter-dish"), ("office", "new-jeans"), ("corner", "fig-jam"))
    return render(request, "home.html", {
        "hero": [colors_[s] for s in HERO if s in colors_] or everything[:7], "wall": everything,
        "scenes": [(room, store.ROOMS[room], colors_.get(slug) or everything[0]) for room, slug in scenes] if everything else [],
        "compare": [colors_.get("flowerpot"), colors_.get("deep-end")],
        "kit": Product.objects.filter(slug="everything-kit", active=True).prefetch_related("variants").first(),
    })


def filtered(params):
    """Every filter is checked against a known list, so odd addresses simply show more colors."""
    chosen = {
        "family": params.get("family") if params.get("family") in Color.Family.values else "",
        "undertone": params.get("undertone") if params.get("undertone") in Color.Undertone.values else "",
        "depth": params.get("depth") if params.get("depth") in DEPTHS else "",
        "light": params.get("light") if params.get("light") in LIGHTS else "",
        "q": params.get("q", "").replace("\x00", "").strip()[:40],
    }
    rows = all_colors()
    if chosen["family"]:
        rows = rows.filter(family=chosen["family"])
    if chosen["undertone"]:
        rows = rows.filter(undertone=chosen["undertone"])
    if chosen["depth"]:
        _, low, high = DEPTHS[chosen["depth"]]
        rows = rows.filter(lrv__gte=low, lrv__lt=high)
    if chosen["light"]:
        # North and east light is blue or gray for most of the day, so it flatters warm colors. South and west light is yellow.
        rows = rows.exclude(undertone="cool" if chosen["light"] in ("north", "east") else "warm")
    if chosen["q"]:
        rows = rows.filter(name__icontains=chosen["q"]) | rows.filter(code__icontains=chosen["q"])
    return rows, chosen


@require_safe
def colors(request):
    rows, chosen = filtered(request.GET)
    context = {"colors": rows, "chosen": chosen, "filtering": any(chosen.values()), "total": all_colors().count()}
    if wants_fragment(request):
        return render(request, "_color_grid.html", context)
    return render(request, "colors.html", {
        **context, "families": Color.Family.choices, "undertones": Color.Undertone.choices,
        "depths": [(k, v[0]) for k, v in DEPTHS.items()], "lights": LIGHTS.items()})


def light_notes(color_):
    i = {"warm": 0, "neutral": 1, "cool": 2}[color_.undertone]
    return [(side, light, notes[i]) for side, light, notes in (
        ("North", "Bluish light all day.", ("Keeps its warmth here.", "Stays close to the card, a touch cooler.", "Looks cooler and a step darker. Sample it first.")),
        ("East", "Golden early, gray after lunch.", ("Glows at breakfast and calms down by afternoon.", "Changes less than most over the day.", "Best if you use the room in the morning.")),
        ("South", "Strong, yellow light.", ("Can look stronger than the card at midday.", "Bright and true for most of the day.", "The sun evens it out. A very good match.")),
        ("West", "Flat until late, then golden.", ("Very rich at sunset.", "Plain by day and cozy at sunset.", "Quiet by day, balanced by the evening sun.")),
    )]


@require_safe
def color(request, slug):
    c = get_object_or_404(all_colors().select_related("trim", "partner", "accent"), slug=slug)
    near = sorted(all_colors().exclude(pk=c.pk), key=lambda x: sum((int(x.hex[i:i + 2], 16) - int(c.hex[i:i + 2], 16)) ** 2 for i in (1, 3, 5)))[:6]
    paints = []
    for p in Product.objects.filter(active=True, kind="paint").prefetch_related("variants"):
        paints.append({"product": p, "finish": store.FINISHES.get(p.slug.split("-wall")[0].split("-trim")[0]),
                       "sizes": [v for v in p.variants.all() if v.base == c.base]})
    return render(request, "color.html", {
        "color": c, "near": near, "paints": paints, "first": next((p for p in paints if "eggshell" in p["product"].slug), paints[0] if paints else None),
        "sample": Variant.objects.filter(product__kind="sample", product__active=True).select_related("product").first(),
        "lights": light_notes(c), "saved": c.slug in saved_slugs(request), "rooms": store.ROOMS.items()})


@require_safe
def visualizer(request):
    everything = list(all_colors())
    if not everything:
        raise Http404
    by_slug = {c.slug: c for c in everything}
    room = request.GET.get("room") if request.GET.get("room") in store.ROOMS else "living"
    a = by_slug.get(request.GET.get("a")) or by_slug.get("billiard-hall") or everything[0]
    return render(request, "visualizer.html", {
        "colors": everything, "families": Color.Family.choices, "room": room, "rooms": store.ROOMS.items(),
        "a": a, "b": by_slug.get(request.GET.get("b")),
        "sample": Variant.objects.filter(product__kind="sample", product__active=True).select_related("product").first()})


# Calculator

def calculate(form):
    data = form.cleaned_data
    result = estimate(length=data["length"], width=data["width"] if data["shape"] == "room" else 0, height=data["height"],
                      doors=data["doors"], windows=data["windows"], coats=data["coats"], primer=data["primer"])
    base = data["color"].base if data["color"] else "light"
    variants = {v.size: v for v in data["finish"].variants.filter(base=base).select_related("product")}
    rows = [(variants[size], data["color"], n) for size, n in (("Gallon", result.gallons), ("Quart", result.quarts)) if n and size in variants]
    if result.primer_gallons:
        primer = Variant.objects.filter(product__slug="wall-primer", size="Gallon").select_related("product").first()
        if primer:
            rows.append((primer, None, result.primer_gallons))
    return result, rows


@get_or_post
def calculator(request):
    if request.method == "POST":
        form = CalculatorForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Please check the measurements.")
            return redirect("calculator")
        if not form.cleaned_data["color"]:
            messages.error(request, "Choose a color first, then add the paint to your cart.")
            return redirect("calculator")
        try:
            for variant, c, n in calculate(form)[1]:
                cart.add(request, variant, c, n)
        except cart.CartError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, "The paint for your room is in the cart.")
        return redirect("cart")
    start = {"shape": "room", "length": 14, "width": 12, "height": 8, "doors": 1, "windows": 2, "coats": 2, "finish": "eggshell-wall-paint"}
    given = {k: v for k, v in request.GET.items() if k in CalculatorForm.base_fields}
    form = CalculatorForm(given if "length" in given else {**start, **given})
    result, rows = calculate(form) if form.is_valid() else (None, [])
    context = {"form": form, "result": result, "rows": rows, "cost": sum(v.price * n for v, _, n in rows),
               "picked": form.cleaned_data.get("color") if form.is_valid() else None, "coverage": store.COVERAGE}
    return render(request, "_estimate.html" if wants_fragment(request) else "calculator.html", context)


# Products

@require_safe
def products(request):
    rows = list(Product.objects.filter(active=True).prefetch_related("variants"))
    for p in rows:
        p.from_price = min((v.price for v in p.variants.all()), default=0)
    return render(request, "products.html", {"groups": [(kind, label, [p for p in rows if p.kind == kind]) for kind, label in (
        ("paint", "Wall and trim paint"), ("primer", "Primer and ceiling"), ("tool", "Tools"))],
        "sample": next((p for p in rows if p.kind == "sample"), None)})


@require_safe
def product(request, slug):
    p = get_object_or_404(Product.objects.filter(active=True).prefetch_related("variants"), slug=slug)
    if p.kind == "sample":
        return redirect("colors")
    sizes = [v for v in p.variants.all() if not p.tinted or v.base == "light"]
    return render(request, "product.html", {
        "product": p, "sizes": sizes, "colors": all_colors() if p.tinted else [],
        "others": Product.objects.filter(active=True, kind="tool").exclude(pk=p.pk).prefetch_related("variants")[:4]})


# Cart

def current_quote(request, state=""):
    return quote(cart.read(request), request.session.get(cart.CODE, ""), state)


def drawer(request, added=None, error=""):
    response = render(request, "_drawer.html", {"q": current_quote(request), "added": added, "error": error}, status=409 if error else 200)
    response["X-Cart-Count"] = cart.count(request)
    return response


def whole(value, low, high):
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return None


@never_cache
@require_POST
def cart_add(request):
    quantity = whole(request.POST.get("quantity", "1"), 1, store.MAX_PER_LINE)
    color_ = all_colors().filter(slug=request.POST.get("color", "")).first()
    item = Product.objects.filter(active=True, slug=request.POST.get("product", "")).first()
    if not item or quantity is None or (item.tinted and not color_):
        return HttpResponseBadRequest("Please go back and choose a color, a size and a quantity.", content_type="text/plain")
    rows = Variant.objects.select_related("product").filter(product=item)
    if item.kind == Product.Kind.PAINT:
        rows = rows.filter(base=color_.base)
    sizes = {v.size: v for v in rows}
    variant = sizes.get(request.POST.get("size")) or (next(iter(sizes.values())) if len(sizes) == 1 else None)
    if not variant:
        return HttpResponseBadRequest("Please go back and choose a size.", content_type="text/plain")
    try:
        line = cart.add(request, variant, color_ if item.tinted else None, quantity)
    except cart.CartError as error:
        if wants_fragment(request):
            return drawer(request, error=str(error))
        messages.error(request, str(error))
        return redirect("cart")
    if wants_fragment(request):
        return drawer(request, added=line)
    messages.success(request, f"Added to your cart: {line.title}.")
    return redirect("cart")


@never_cache
@require_safe
def cart_page(request):
    q = current_quote(request)
    short = []
    for line in q.lines:
        left = max(0, cart.left_for(line, q.lines))
        if left < line.quantity:
            short.append((line, left))
    has_paint = any(line.variant.product.kind == "paint" for line in q.lines)
    in_cart = {line.variant.product_id for line in q.lines}
    extras = []
    if has_paint:
        extras = Product.objects.filter(active=True, slug__in=["everything-kit", "angled-brush", "blue-tape", "canvas-drop-cloth"]
                                        ).exclude(pk__in=in_cart).prefetch_related("variants")[:3]
    return render(request, "cart.html", {"q": q, "short": short, "extras": extras, "code": request.session.get(cart.CODE, "")})


@never_cache
@require_POST
def cart_change(request):
    quantity = whole(request.POST.get("quantity"), 0, store.MAX_PER_LINE)
    if quantity is not None:
        line = cart.change(request, request.POST.get("key", "")[:40], quantity)
        if line and quantity and line.quantity < quantity:
            messages.error(request, f"We have only {line.quantity} of {line.title} left.")
    return redirect("cart")


@never_cache
@require_POST
def cart_code(request):
    if request.POST.get("remove"):
        request.session.pop(cart.CODE, None)
        return redirect("cart")
    if not allow("code", client_ip(request), 20, 3600):
        return too_many(request)
    code = request.POST.get("code", "").replace("\x00", "").strip().upper()[:20]
    q = quote(cart.read(request), code)
    if q.code:
        request.session[cart.CODE] = code
        messages.success(request, f"{code} saves you {mail.cents(q.discount)}.")
    else:
        request.session.pop(cart.CODE, None)
        messages.error(request, q.code_error or "Enter a code first.")
    return redirect("cart")


# Checkout and payment

def is_customer(user):
    """Staff and the shared demo login never own orders. Otherwise one demo visitor could read the address of another."""
    return user.is_authenticated and not user.is_staff and not user.has_perm("shop.view_order")


@never_cache
@get_or_post
def checkout(request):
    lines = cart.read(request)
    if not lines:
        return redirect("cart")
    buyer = request.user if is_customer(request.user) else None
    initial = {"request_key": uuid.uuid4()}
    if buyer:
        last = buyer.orders.exclude(email="").first()
        initial.update({"email": buyer.email, "name": buyer.first_name})
        if last:
            initial.update({f: getattr(last, f) for f in ("name", "address1", "address2", "city", "state", "zip", "phone")})
    state = request.POST.get("state", initial.get("state", ""))
    state = state if state in store.STATES else ""
    if request.method == "POST" and wants_fragment(request):  # tax depends on the state, so the summary follows it
        return render(request, "_summary.html", {"q": current_quote(request, state)})
    if request.method == "POST" and not allow("checkout", client_ip(request), 30, 3600):
        return too_many(request)
    form = CheckoutForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = {k: v for k, v in form.cleaned_data.items() if k not in ("request_key", "policy")}
        try:
            order = orders.place(request_key=form.cleaned_data["request_key"], lines=lines, code=request.session.get(cart.CODE, ""), user=buyer, data=data)
            return redirect(payments.start(order, request) if order.status == Order.Status.PENDING else order)
        except (orders.OrderError, payments.PaymentError) as error:
            form.add_error(None, str(error))
    return render(request, "checkout.html", {"form": form, "q": current_quote(request, state)}, status=422 if form.is_bound else 200)


def tell_customer(request, order):
    order.refresh_from_db()
    mail.order_paid(order, request.build_absolute_uri(order.get_absolute_url()))


@never_cache
@get_or_post
def pay(request, token):
    """The shop's own test payment. It exists only while Stripe is not set up, and it never asks for a card."""
    order = get_object_or_404(Order, token=token)
    if payments.enabled() or order.status != Order.Status.PENDING:
        return redirect(order)
    if request.method == "POST":
        if request.POST.get("result") == "approve":
            if orders.mark_paid(order.pk, ref="test-page", test=True):
                tell_customer(request, order)
            return redirect(order)
        orders.abandon(order.pk)
        messages.error(request, "The test payment was declined. Your cart is still here, so you can try again.")
        return redirect("cart")
    return render(request, "pay.html", {"order": order})


@csrf_exempt
@require_POST
def stripe_webhook(request):
    if not payments.enabled():
        raise Http404
    try:
        event = payments.read_webhook(request.body, request.headers.get("Stripe-Signature", ""))
    except (ValueError, stripe.SignatureVerificationError):
        return HttpResponseBadRequest("Invalid signature", content_type="text/plain")
    if event["type"] not in ("checkout.session.completed", "checkout.session.expired"):
        return HttpResponse("ignored", content_type="text/plain")
    session = event["data"]["object"]
    try:
        order = Order.objects.filter(token=uuid.UUID(session["client_reference_id"] or "")).first()
    except (KeyError, ValueError):
        order = None
    if not order:
        log.warning("Webhook for an unknown order")
    elif event["type"].endswith("expired"):
        orders.abandon(order.pk)
    elif session["payment_status"] == "paid":
        if session["amount_total"] != order.total or session["currency"] != "usd":
            log.error("Webhook amount does not match order %s", order.number)
        elif orders.mark_paid(order.pk, ref=session["payment_intent"], test=not event["livemode"]):
            tell_customer(request, order)
    return HttpResponse("ok", content_type="text/plain")


@never_cache
@require_safe
def order_page(request, token):
    order = get_object_or_404(Order.objects.prefetch_related("items__color", "events"), token=token)
    S = Order.Status
    if order.status == S.PAID and request.session.get("cleared") != str(order.token):
        # On the first visit after paying, empty the cart if it still holds what was just bought.
        if {f"{i.variant_id}:{i.color_id or 0}" for i in order.items.all()} == set(request.session.get(cart.KEY, {})):
            cart.clear(request)
        request.session["cleared"] = str(order.token)
    steps = [(S.PAID, "Paid"), (S.MIXING, "Being mixed"), (S.SHIPPED, "Shipped"), (S.DELIVERED, "Delivered")]
    reached = next((i for i, (s, _) in enumerate(steps) if s == order.status), -1)
    return render(request, "order.html", {"order": order, "on_track": reached >= 0,
                                          "steps": [(label, i <= reached, i == reached) for i, (_, label) in enumerate(steps)]})


@never_cache
@require_POST
def order_cancel(request, token):
    order = get_object_or_404(Order, token=token)
    try:
        order = orders.cancel(order.pk, refund=payments.refund)
    except (orders.OrderError, payments.PaymentError) as error:
        messages.error(request, str(error))
    else:
        mail.order_canceled(order)
        messages.success(request, "Your order is canceled and the payment is reversed.")
    return redirect(order)


@never_cache
@get_or_post
def track(request):
    form = TrackForm(request.POST or None)
    if request.method == "POST":
        if not allow("track", client_ip(request), 15, 900):
            return too_many(request)
        if form.is_valid():
            order = Order.objects.filter(number=form.cleaned_data["number"], email__iexact=form.cleaned_data["email"]).first()
            if order:
                return redirect(order)
            form.add_error(None, "No order matches that number and email together. Check both for typos.")
    return render(request, "track.html", {"form": form}, status=422 if form.is_bound else 200)


# Saved colors and accounts

def saved_slugs(request):
    if request.user.is_authenticated:
        return set(request.user.saved_colors.values_list("color__slug", flat=True))
    return set(request.session.get("saved", []))


@require_POST
def save_color(request, slug):
    c = get_object_or_404(all_colors(), slug=slug)
    if request.user.is_authenticated:
        row, created = SavedColor.objects.get_or_create(user=request.user, color=c)
        if not created:
            row.delete()
    else:
        saved_ = request.session.get("saved", [])
        created = slug not in saved_
        request.session["saved"] = ([*saved_, slug] if created else [s for s in saved_ if s != slug])[-60:]
    if wants_fragment(request):
        return JsonResponse({"saved": created})
    return redirect(c)


@never_cache
@require_safe
def saved(request):
    return render(request, "saved.html", {"colors": all_colors().filter(slug__in=saved_slugs(request))})


def keep_saved(request, slugs):
    """Colors saved before signing in move into the account."""
    for c in all_colors().filter(slug__in=slugs):
        SavedColor.objects.get_or_create(user=request.user, color=c)
    request.session.pop("saved", None)


@method_decorator(never_cache, name="dispatch")
class SignIn(LoginView):
    template_name = "account/login.html"
    authentication_form = SignInForm
    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        # Per address to slow guessing, per account to slow guessing from many addresses.
        by_ip = allow("login-ip", client_ip(request), 10, 900)
        by_user = allow("login-user", request.POST.get("username", "")[:150].lower(), 30, 900)
        return super().post(request, *args, **kwargs) if by_ip and by_user else too_many(request)

    def form_valid(self, form):
        slugs = self.request.session.get("saved", [])
        response = super().form_valid(form)
        keep_saved(self.request, slugs)
        return response

    def get_default_redirect_url(self):
        return reverse("staff_overview" if self.request.user.has_perm("shop.view_order") else "account")


@never_cache
@get_or_post
def sign_up(request):
    if request.user.is_authenticated:
        return redirect("account")
    following = request.POST.get("next") or request.GET.get("next", "")
    if not url_has_allowed_host_and_scheme(following, {request.get_host()}, request.is_secure()):
        following = ""
    form = SignUpForm(request.POST or None)
    if request.method == "POST":
        if not allow("signup", client_ip(request), 10, 3600):
            return too_many(request)
        if form.is_valid():
            slugs = request.session.get("saved", [])
            login(request, form.save(), backend="django.contrib.auth.backends.ModelBackend")
            keep_saved(request, slugs)
            return redirect(following or "account")
    return render(request, "account/signup.html", {"form": form, "next": following}, status=422 if form.is_bound else 200)


@never_cache
@login_required
@require_safe
def account(request):
    if not is_customer(request.user):
        return redirect("staff_overview" if request.user.has_perm("shop.view_order") else "home")
    return render(request, "account/home.html", {
        "orders": request.user.orders.exclude(status=Order.Status.EXPIRED).prefetch_related("items__color")[:50],
        "colors": all_colors().filter(slug__in=saved_slugs(request))})


@never_cache
@login_required
@get_or_post
def password(request):
    if not request.user.has_usable_password():
        raise Http404
    form = NewPasswordForm(request.user, request.POST or None)
    if request.method == "POST":
        if not allow("password", str(request.user.pk), 10, 900):
            return too_many(request)
        if form.is_valid():
            update_session_auth_hash(request, form.save())  # signs out every other device
            messages.success(request, "Your password is changed. Other devices have been signed out.")
            return redirect("account")
    return render(request, "account/password.html", {"form": form}, status=422 if form.is_bound else 200)


# Words

@get_or_post
def contact(request):
    form = MessageForm(request.POST or None, initial={"topic": request.GET.get("topic", "")})
    if request.method == "POST":
        if not allow("message", client_ip(request), 5, 3600):
            return too_many(request)
        if form.is_valid():
            if not form.cleaned_data["website"]:
                mail.new_message(form.save())
            messages.success(request, "Thank you. Your message is with us, and we answer within one working day.")
            return redirect("contact")
    return render(request, "contact.html", {"form": form}, status=422 if form.is_bound else 200)


def page(template):
    @require_safe
    def view(request):
        return render(request, template, {"finishes": store.FINISHES.values(), "about_color": all_colors().filter(slug="porch-fern").first() or all_colors().first()})
    return view


guide, help_page, about, privacy, terms = (page(f"{name}.html") for name in ("guide", "help", "about", "privacy", "terms"))


@require_safe
@cache_control(max_age=86400)
def robots(request):
    return HttpResponse("User-agent: *\nDisallow: /staff/\nDisallow: /catalog-admin/\nDisallow: /cart/\nDisallow: /checkout/\nDisallow: /order/\n"
                        f"Sitemap: {request.build_absolute_uri(reverse('sitemap'))}\n", content_type="text/plain")


@require_safe
@cache_control(max_age=86400)
def sitemap(request):
    paths = [reverse(n) for n in ("home", "colors", "visualizer", "calculator", "products", "guide", "help", "about", "contact")]
    paths += [c.get_absolute_url() for c in all_colors()] + [p.get_absolute_url() for p in Product.objects.filter(active=True).exclude(kind="sample")]
    rows = "".join(f"<url><loc>{request.build_absolute_uri(p)}</loc></url>" for p in paths)
    return HttpResponse(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{rows}</urlset>',
                        content_type="application/xml")


@never_cache
@require_safe
def daily(request):
    """Run once a day by the host's scheduler. Releases unpaid orders, erases old details and, on the demo, adds sample orders."""
    if not settings.CRON_SECRET or not constant_time_compare(request.headers.get("Authorization", ""), f"Bearer {settings.CRON_SECRET}"):
        raise Http404
    call_command("purge_old")
    if settings.DEMO_MODE:
        call_command("seed", sample_orders=True)
    return HttpResponse("done", content_type="text/plain")
