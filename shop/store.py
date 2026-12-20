"""Facts and rules of the shop. Pages, emails and checks all read them from here."""
import re

NAME = "Roomtone"
EMAIL = "hello@roomtone.example"
PHONE = "(717) 555-0148"
ADDRESS = "410 Foundry Street, Lancaster, PA 17603"
HOURS = "Monday to Friday, 9 AM to 5 PM Eastern"

# Coverage and calculator
COVERAGE = 375           # square feet per gallon and coat, on smooth primed walls
QUART_COVERAGE = 94
DOOR_AREA, WINDOW_AREA = 21, 15

# Money is always whole cents.
SHIPPING = 1200
FREE_SHIPPING_FROM = 15000
SAMPLE_SHIPPING = 400
FREE_SAMPLES_FROM = 5
# We collect sales tax only where the shop is based. In Pennsylvania delivery is taxed too.
TAX_PERMILLE = {"PA": 60}

MAX_PER_LINE, MAX_LINES = 20, 30
HOLD_MINUTES = 40        # how long stock is kept for an unpaid order
KEEP_DAYS = 730          # personal details on old orders are erased after this

STATES = {
    "AL": "Alabama", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado", "CT": "Connecticut",
    "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
PO_BOX = re.compile(r"\b(p\.?\s*o\.?\s*box|post\s+office\s+box)\b", re.I)

ROOMS = {
    "bedroom": ("Bedroom", "wide", "a bedroom with paneled walls, a low bed with a rust throw, and a tall window"),
    "living": ("Living room", "wide", "a living room with a pink velvet sofa, a chandelier and paneled walls"),
    "sitting": ("Fireplace wall", "wide", "a sitting room with a white fireplace and a blue tufted sofa"),
    "kitchen": ("Kitchen", "wide", "a kitchen with a painted brick wall, white cabinets and open shelves"),
    "office": ("Studio", "tall", "a studio corner with an oak bench, a tan leather sofa and a cactus"),
    "corner": ("Reading corner", "tall", "a reading corner with a pale blue chaise beside a tall window"),
}

FINISHES = {
    "matte": ("Matte", "Bedrooms, living rooms, ceilings with flaws to hide", "Soft and flat. Hides dents best, wipes clean gently."),
    "eggshell": ("Eggshell", "Kitchens, halls, kids' rooms, anywhere that gets touched", "A low glow. Washable, and our pick if you only want one."),
    "semi-gloss": ("Semi-gloss", "Trim, doors, cabinets, bathrooms", "Shiny and tough. Shows every bump, so sand first."),
}
