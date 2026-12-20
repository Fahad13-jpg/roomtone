from django.contrib import admin

from .models import Color, Discount, Order, OrderEvent, OrderItem, Product, StockChange, Variant


class ReadOnlyAdmin(admin.ModelAdmin):
    """Orders and stock change through the rules on the staff pages, never straight in the table."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Color)
class ColorAdmin(admin.ModelAdmin):
    list_display = ["name", "code", "hex", "family", "undertone", "lrv", "active"]
    list_editable = ["active"]
    list_filter = ["family", "undertone", "active"]
    search_fields = ["name", "code"]
    prepopulated_fields = {"slug": ["name"]}
    readonly_fields = ["lrv"]


class VariantInline(admin.TabularInline):
    model = Variant
    extra = 0
    readonly_fields = ["stock"]


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ["name", "kind", "active", "position"]
    list_editable = ["active", "position"]
    prepopulated_fields = {"slug": ["name"]}
    inlines = [VariantInline]


@admin.register(Discount)
class DiscountAdmin(admin.ModelAdmin):
    list_display = ["code", "percent", "minimum", "ends", "uses", "max_uses", "active"]


class ItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0


class EventInline(admin.TabularInline):
    model = OrderEvent
    extra = 0


@admin.register(Order)
class OrderAdmin(ReadOnlyAdmin):
    list_display = ["number", "created_at", "name", "status", "total"]
    list_filter = ["status"]
    search_fields = ["number", "name", "email"]
    exclude = ["token", "request_key"]  # whoever has the token can open the customer's order page
    inlines = [ItemInline, EventInline]


@admin.register(StockChange)
class StockChangeAdmin(ReadOnlyAdmin):
    list_display = ["at", "variant", "amount", "reason", "by"]
