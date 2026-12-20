from collections import Counter
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.models import Permission, User
from django.core.paginator import Paginator
from django.db.models import Count, F, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from . import mail, orders, payments
from .forms import StockForm
from .limits import allow, client_ip
from .models import Message, Order, OrderItem, StockChange, Variant
from .views import too_many

S = Order.Status
SOLD = [S.PAID, S.MIXING, S.SHIPPED, S.DELIVERED]


def page(permission):
    """Signed in, allowed, never cached."""
    def wrap(view):
        return never_cache(login_required(permission_required(permission, raise_exception=True)(view)))
    return wrap


@require_POST
def demo(request):
    """Sign in as a read-only user. Exists only in DEMO_MODE, and never sees real customer details."""
    if not settings.DEMO_MODE:
        raise Http404
    if not allow("demo", client_ip(request), 30, 3600):
        return too_many(request)
    user, created = User.objects.get_or_create(username="demo-viewer")
    if created:
        user.set_unusable_password()
        user.save()
    if not user.has_perm("shop.view_message"):
        user.user_permissions.set(Permission.objects.filter(content_type__app_label="shop", codename__in=["view_order", "view_variant", "view_message"]))
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return redirect("staff_overview")


def masked(order):
    """Replace personal details before they reach the template."""
    order.name = f"{order.name[:1]}. (name hidden)"
    order.email = order.phone = order.address2 = order.note = order.zip = order.city = ""
    order.address1 = "Address hidden"
    return order


def shell(request):
    """What the staff navigation needs on every page."""
    return {"new_messages": Message.objects.filter(answered_at=None).count(), "low_count": Variant.objects.filter(stock__lte=F("low_at")).count(),
            "to_mix": Order.objects.filter(status=S.PAID).count(), "may_edit": request.user.has_perm("shop.change_order")}


@page("shop.view_order")
@require_safe
def overview(request):
    first = timezone.localdate() - timedelta(days=29)
    sold = Order.objects.filter(status__in=SOLD, created_at__date__gte=first)
    per_day = Counter()
    for at, total in sold.values_list("created_at", "total"):
        per_day[timezone.localdate(at)] += total
    top = max(per_day.values(), default=0) or 1
    step = next(s for s in (2500, 5000, 10000, 20000, 25000, 50000, 100000, 200000, 500000, 10**9) if s * 4 >= top)
    revenue, count = sum(per_day.values()), sold.count()
    colors = list(OrderItem.objects.filter(order__in=sold, color__isnull=False, variant__product__kind="paint").values("color__name", "color__slug")
                  .annotate(cans=Sum("quantity")).order_by("-cans", "color__name")[:8])
    most = max((c["cans"] for c in colors), default=1)
    for c in colors:
        c["width"] = round(c["cans"] / most * 100)
    bars = []
    for i in range(30):
        day = first + timedelta(days=i)
        height = round(per_day[day] / (step * 4) * 200, 1)
        bars.append({"day": day, "total": per_day[day], "x": i * 24 + 4, "h": height, "y": round(200 - height, 1), "tick": i % 7 == 1})
    return render(request, "staff/overview.html", {
        **shell(request), "revenue": revenue, "count": count, "average": revenue // count if count else 0, "colors": colors, "bars": bars,
        "samples": OrderItem.objects.filter(order__in=sold, variant__product__kind="sample").aggregate(n=Sum("quantity"))["n"] or 0,
        "grid": [(step * n, 200 - n * 50) for n in range(5)]})


@page("shop.view_order")
@require_safe
def order_list(request):
    may_edit = request.user.has_perm("shop.change_order")
    status = request.GET.get("status") if request.GET.get("status") in S.values else ""
    rows = Order.objects.prefetch_related("items__color").annotate(pieces=Sum("items__quantity"))
    rows = rows.filter(status=status) if status else rows.exclude(status=S.EXPIRED)
    query = request.GET.get("q", "").replace("\x00", "").strip()[:100]
    if query:  # The demo user may search by order number only. Otherwise it could guess names.
        match = Q(number__icontains=query)
        if may_edit:
            match |= Q(name__icontains=query) | Q(email__icontains=query) | Q(zip__startswith=query)
        rows = rows.filter(match)
    shown = Paginator(rows.order_by("-created_at"), 25).get_page(request.GET.get("page"))
    if not may_edit:
        shown.object_list = [masked(o) for o in shown.object_list]
    counts = dict(Order.objects.order_by().values_list("status").annotate(Count("pk")))
    return render(request, "staff/orders.html", {
        **shell(request), "page": shown, "status": status, "query": query,
        "tabs": [("", "All", "")] + [(s.value, s.label, counts.get(s.value, 0)) for s in S if s != S.EXPIRED]})


@page("shop.view_order")
@require_safe
def order_detail(request, number):
    order = get_object_or_404(Order.objects.prefetch_related("items__color", "items__variant", "events__by"), number=number)
    may_edit = request.user.has_perm("shop.change_order")
    return render(request, "staff/order.html", {
        **shell(request), "order": order if may_edit else masked(order),
        "next": [s.value for s in orders.NEXT.get(order.status, [])] if may_edit else []})


@page("shop.change_order")
@require_POST
def order_step(request, number):
    order = get_object_or_404(Order, number=number)
    to, tracking = request.POST.get("to", ""), request.POST.get("tracking", "").replace(" ", "")[:40]
    try:
        if tracking and not (tracking.isascii() and tracking.isalnum()):
            raise orders.OrderError("A tracking number has only letters and digits.")
        if to == S.CANCELED:
            order = orders.cancel(order.pk, refund=payments.refund, by=request.user)
            mail.order_canceled(order)
        else:
            order = orders.advance(order.pk, to, by=request.user, tracking=tracking if to == S.SHIPPED else "")
            if to == S.SHIPPED:
                mail.order_shipped(order, request.build_absolute_uri(order.get_absolute_url()))
    except (orders.OrderError, payments.PaymentError) as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"{order.number}: {order.get_status_display().lower()}.")
    return redirect("staff_order", number=number)


@page("shop.view_order")
@require_safe
def mixing(request):
    """What the tinting machine has to make next, grouped so that one color is mixed once."""
    rows = list(OrderItem.objects.filter(order__status__in=[S.PAID, S.MIXING], variant__product__kind="paint", color__isnull=False).order_by()
                .values("color__name", "color__code", "color__slug", "variant__product__name", "variant__size", "variant__base")
                .annotate(cans=Sum("quantity"), orders=Count("order", distinct=True)).order_by("color__name", "variant__product__name", "variant__size"))
    return render(request, "staff/mixing.html", {**shell(request), "rows": rows, "cans": sum(r["cans"] for r in rows)})


@page("shop.view_variant")
@require_safe
def stock(request):
    only_low = request.GET.get("show") == "low"
    rows = [v for v in Variant.objects.select_related("product") if v.low or not only_low]
    return render(request, "staff/stock.html", {
        **shell(request), "rows": rows, "only_low": only_low, "form": StockForm(), "may_stock": request.user.has_perm("shop.change_variant"),
        "changes": StockChange.objects.select_related("variant__product", "by")[:12]})


@page("shop.change_variant")
@require_POST
def stock_change(request):
    form = StockForm(request.POST)
    if form.is_valid():
        data = form.cleaned_data
        try:
            orders.adjust_stock(data["variant"].pk, data["amount"], data["reason"], request.user)
            messages.success(request, f"{data['variant']}: {data['amount']:+d}.")
        except orders.OrderError as error:
            messages.error(request, str(error))
    else:
        messages.error(request, next(iter(form.errors.values()))[0])
    return redirect(f"{reverse('staff_stock')}{'?show=low' if request.POST.get('show') == 'low' else ''}")


@page("shop.view_message")
@require_safe
def inbox(request):
    rows = list(Message.objects.select_related("answered_by")[:100])
    rows.sort(key=lambda m: m.answered_at is not None)
    if not request.user.has_perm("shop.change_message"):
        for m in rows:
            m.name, m.email, m.text = f"{m.name[:1]}. (name hidden)", "", "Message hidden"
    return render(request, "staff/inbox.html", {**shell(request), "rows": rows, "may_answer": request.user.has_perm("shop.change_message")})


@page("shop.change_message")
@require_POST
def answer(request, pk):
    m = get_object_or_404(Message, pk=pk)
    m.answered_at, m.answered_by = (None, None) if m.answered_at else (timezone.now(), request.user)
    m.save(update_fields=["answered_at", "answered_by"])
    return redirect("staff_inbox")
