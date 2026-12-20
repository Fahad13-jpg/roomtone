from django.conf import settings

# Paying with Stripe is a form that redirects to its checkout page, so that one address is allowed as a form target.
FORMS = "'self' https://checkout.stripe.com" if settings.STRIPE_SECRET_KEY else "'self'"
CSP = "; ".join([
    "default-src 'none'", "script-src 'self'", "style-src 'self'", "img-src 'self' data:", "font-src 'self'",
    "connect-src 'self'", f"form-action {FORMS}", "base-uri 'none'", "frame-ancestors 'none'",
])


class SecurityHeadersMiddleware:
    """The site has no inline scripts or styles, so the policy needs no exceptions."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        return response
