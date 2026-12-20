from django.contrib import admin
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.urls import include, path, reverse


@login_not_required
def admin_login(request, extra_context=None):
    """Send admin sign-ins through the one rate-limited login page."""
    if request.user.is_authenticated and not request.user.is_staff:
        raise PermissionDenied
    return redirect_to_login(request.GET.get("next") or reverse("admin:index"), reverse("login"))


admin.site.login = admin_login
admin.site.site_header = admin.site.site_title = "Roomtone catalog"
admin.site.index_title = "Colors, products and discount codes"
admin.site.site_url = "/staff/"

urlpatterns = [path("catalog-admin/", admin.site.urls), path("", include("shop.urls"))]
