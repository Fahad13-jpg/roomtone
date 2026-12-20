import re

from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password

from . import store
from .models import Color, Message, Product, Variant


class Described:
    """Connects each field to its error text for screen readers and limits what the browser lets people type."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if self.is_bound and name in self.errors:
                field.widget.attrs.update({"aria-invalid": "true", "aria-describedby": f"{name}-error"})


def one_line(value):
    """Names and addresses end up in emails and on labels. Line breaks and control characters do not belong there."""
    if any(ord(c) < 32 for c in value):
        raise forms.ValidationError("Please remove line breaks and special characters.")
    return value


class CheckoutForm(Described, forms.Form):
    request_key = forms.UUIDField(widget=forms.HiddenInput)
    email = forms.EmailField(max_length=254, widget=forms.EmailInput(attrs={"autocomplete": "email"}),
                             error_messages={"required": "Enter your email so we can find your order.", "invalid": "That email address looks incomplete."})
    name = forms.CharField(label="Full name", max_length=80, validators=[one_line], widget=forms.TextInput(attrs={"autocomplete": "name"}),
                           error_messages={"required": "Enter the name for the delivery."})
    address1 = forms.CharField(label="Street address", max_length=100, validators=[one_line], widget=forms.TextInput(attrs={"autocomplete": "address-line1"}),
                               error_messages={"required": "Enter the street and house number."})
    address2 = forms.CharField(label="Apartment or unit", max_length=60, required=False, validators=[one_line],
                               widget=forms.TextInput(attrs={"autocomplete": "address-line2"}))
    city = forms.CharField(max_length=60, validators=[one_line], widget=forms.TextInput(attrs={"autocomplete": "address-level2"}),
                           error_messages={"required": "Enter the city."})
    state = forms.ChoiceField(choices=[("", "Choose a state"), *store.STATES.items()], widget=forms.Select(attrs={"autocomplete": "address-level1"}),
                              error_messages={"required": "Choose the state."})
    zip = forms.RegexField(r"^\d{5}(-\d{4})?$", label="ZIP code", max_length=10, widget=forms.TextInput(attrs={"autocomplete": "postal-code", "inputmode": "numeric"}),
                           error_messages={"required": "Enter the ZIP code.", "invalid": "Use five digits, like 17603."})
    phone = forms.RegexField(r"^[0-9 ()+.\-]{7,24}$", max_length=24, required=False, widget=forms.TextInput(attrs={"autocomplete": "tel", "inputmode": "tel", "type": "tel"}),
                             error_messages={"invalid": "Use digits, spaces, dashes and brackets only."})
    note = forms.CharField(label="Note for the driver", max_length=300, required=False, validators=[one_line])
    policy = forms.BooleanField(label="I understand that mixed paint cannot be returned.", error_messages={"required": "Please confirm this before you pay."})

    def clean_address1(self):
        value = self.cleaned_data["address1"]
        if store.PO_BOX.search(value):
            raise forms.ValidationError("The carrier cannot deliver paint to a P.O. box. Please use a street address.")
        return value


class CalculatorForm(Described, forms.Form):
    """Shared limits for the page, the saved link and the add-to-cart button."""
    shape = forms.ChoiceField(choices=[("room", "A whole room"), ("wall", "One wall")], widget=forms.RadioSelect, initial="room")
    length = forms.DecimalField(label="Length", min_value=1, max_value=100, decimal_places=1, initial=14)
    width = forms.DecimalField(label="Width", min_value=1, max_value=100, decimal_places=1, initial=12, required=False)
    width.needed = True  # for a room; the form checks it
    height = forms.DecimalField(label="Wall height", min_value=4, max_value=30, decimal_places=1, initial=8)
    doors = forms.IntegerField(min_value=0, max_value=20, initial=1)
    windows = forms.IntegerField(min_value=0, max_value=20, initial=2)
    coats = forms.TypedChoiceField(choices=[(1, "One"), (2, "Two"), (3, "Three")], coerce=int, initial=2, widget=forms.RadioSelect)
    primer = forms.BooleanField(label="Add primer, for bare drywall or a big color change", required=False)
    color = forms.ModelChoiceField(Color.objects.filter(active=True), to_field_name="slug", required=False, empty_label="Not decided yet")
    finish = forms.ModelChoiceField(Product.objects.filter(active=True, kind="paint"), to_field_name="slug", empty_label=None)

    def clean(self):
        data = super().clean()
        if data.get("shape") == "room" and not data.get("width") and "width" not in self.errors:
            self.add_error("width", "Enter the width, or choose one wall.")
        return data


class MessageForm(Described, forms.ModelForm):
    website = forms.CharField(required=False, widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}))  # a trap that only bots fill in

    class Meta:
        model = Message
        fields = ["topic", "name", "email", "text"]
        labels = {"topic": "What is it about?", "text": "Your message"}
        widgets = {"text": forms.Textarea(attrs={"rows": 6, "maxlength": 2000}), "name": forms.TextInput(attrs={"autocomplete": "name"}),
                   "email": forms.EmailInput(attrs={"autocomplete": "email"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["topic"].choices = [("", "Choose a topic"), *Message.Topic.choices]

    def clean_name(self):
        return one_line(self.cleaned_data["name"])


class TrackForm(Described, forms.Form):
    number = forms.CharField(label="Order number", max_length=14, widget=forms.TextInput(attrs={"placeholder": "RT-XXXXXXX", "autocomplete": "off", "autocapitalize": "characters"}))
    email = forms.EmailField(label="Email on the order", max_length=254, widget=forms.EmailInput(attrs={"autocomplete": "email"}))

    def clean_number(self):
        value = re.sub(r"[^A-Z0-9]", "", self.cleaned_data["number"].upper())
        return f"RT-{value.removeprefix('RT')}"


class SignUpForm(Described, forms.Form):
    name = forms.CharField(label="Your name", max_length=80, validators=[one_line], widget=forms.TextInput(attrs={"autocomplete": "name"}))
    email = forms.EmailField(max_length=150, widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    password = forms.CharField(max_length=128, strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}), help_text="At least 12 characters. A short sentence works well.")

    def clean_email(self):
        value = self.cleaned_data["email"].lower()
        if User.objects.filter(username=value).exists():
            raise forms.ValidationError("There is already an account with this email. Sign in instead.")
        return value

    def clean(self):
        data = super().clean()
        if data.get("password"):
            try:
                validate_password(data["password"], User(username=data.get("email", ""), first_name=data.get("name", "")))
            except forms.ValidationError as error:
                self.add_error("password", error)
        return data

    def save(self):
        data = self.cleaned_data
        return User.objects.create_user(username=data["email"], email=data["email"], password=data["password"], first_name=data["name"][:80])


class SignInForm(Described, AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "Email"
        self.fields["username"].widget.attrs.update({"autocomplete": "username", "autofocus": False})
        self.error_messages["invalid_login"] = "That email and password do not match."


class NewPasswordForm(Described, PasswordChangeForm):
    pass


class StockForm(forms.Form):
    variant = forms.ModelChoiceField(Variant.objects.all())
    amount = forms.IntegerField(min_value=-9999, max_value=9999)
    reason = forms.ChoiceField(choices=[(r, r) for r in ("Delivery", "Count correction", "Damaged", "Returned")])

    def clean_amount(self):
        if not self.cleaned_data["amount"]:
            raise forms.ValidationError("Enter a number other than zero.")
        return self.cleaned_data["amount"]
