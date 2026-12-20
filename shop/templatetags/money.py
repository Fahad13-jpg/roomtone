from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from shop.icons import ICONS

register = template.Library()


@register.filter
def money(cents):
    """6400 becomes $64 and 6450 becomes $64.50."""
    cents = int(cents or 0)
    return f"${cents // 100:,}" if cents % 100 == 0 else f"${cents / 100:,.2f}"


@register.filter
def money2(cents):
    return f"${int(cents or 0) / 100:,.2f}"


@register.simple_tag
def icon(name, size=20):
    return format_html('<svg class="icon" width="{0}" height="{0}" viewBox="0 0 256 256" fill="currentColor" aria-hidden="true">{1}</svg>',
                       size, mark_safe(ICONS[name]))  # our own file, never user input
