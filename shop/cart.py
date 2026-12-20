"""The cart lives in the server-side session as {"variant:color": quantity}. Prices are never stored in it."""
from . import store
from .models import Color, Variant
from .pricing import Line

KEY, CODE = "cart", "discount"


class CartError(Exception):
    pass


def read(request):
    """Current lines. Anything no longer sold is dropped, and quantities above the stock are reported by the views."""
    raw = request.session.get(KEY, {})
    pairs = [(tuple(map(int, key.split(":"))), n) for key, n in raw.items()]
    variants = Variant.objects.select_related("product").filter(product__active=True).in_bulk({v for (v, _), _ in pairs})
    colors = Color.objects.filter(active=True).in_bulk({c for (_, c), _ in pairs if c})
    return [Line(variants[v], colors.get(c), n) for (v, c), n in pairs if v in variants and (not c or c in colors)]


def count(request):
    return sum(request.session.get(KEY, {}).values())


def write(request, lines):
    request.session[KEY] = {line.key: line.quantity for line in lines}


def left_for(line, lines):
    """Two colors can share one base, so stock is compared with everything in the cart that uses it."""
    return line.variant.stock - sum(x.quantity for x in lines if x.variant.pk == line.variant.pk and x.key != line.key)


def add(request, variant, color, quantity):
    if bool(color) != variant.product.tinted or (color and variant.base and variant.base != color.base):
        raise CartError("That combination is not available.")
    lines = read(request)
    line = next((x for x in lines if x.variant.pk == variant.pk and x.color == color), None)
    if line is None:
        if len(lines) >= store.MAX_LINES:
            raise CartError("Your cart is full. Please order this first, or write to us about a large project.")
        line = Line(variant, color, 0)
        lines.append(line)
    wanted = line.quantity + quantity
    left = left_for(line, lines)
    if left <= 0:
        raise CartError("That size is out of stock right now.")
    if wanted > left:
        raise CartError(f"We have only {left} left in that size.")
    if wanted > store.MAX_PER_LINE:
        raise CartError(f"The limit is {store.MAX_PER_LINE} of one item. Write to us for larger projects.")
    line.quantity = wanted
    write(request, lines)
    return line


def change(request, key, quantity):
    lines = read(request)
    line = next((x for x in lines if x.key == key), None)
    if line is None:
        return None
    if quantity <= 0:
        lines.remove(line)
    else:
        left = min(left_for(line, lines), store.MAX_PER_LINE)
        line.quantity = min(quantity, max(left, 1))
    write(request, lines)
    return line


def clear(request):
    request.session.pop(KEY, None)
    request.session.pop(CODE, None)
