# Roomtone

An online paint store built with Django. The brand is fictional.

- **Shoppers** repaint six photographed rooms in any of 48 colors, compare two colors with a strip of tape, filter by undertone
  and window direction, and work out how many cans a room needs. Then they buy, pay, track and cancel.
- **Staff** see sales, move each order from paid to delivered, get a mixing list grouped by color, correct stock and answer messages.
- **The owner** edits colors, products, prices and discount codes in the catalog admin.
- **Visitors** can open a read-only staff demo with customer details hidden.

Payments are tests only. With Stripe test keys the shop uses Stripe Checkout. Without keys it shows its own test page, which never asks for a card.

## Run it

```
python -m venv .venv
.venv\Scripts\activate          # macOS or Linux: source .venv/bin/activate
pip install -r requirements.txt
python scripts/make_env.py      # writes .env with fresh secrets and an owner password
python manage.py migrate
python manage.py seed --sample-orders
python manage.py runserver
```

Run the tests with `python manage.py test`.

## How the walls change color

Each room is a photo whose walls were neutralized to near white, plus a traced mask of those walls. The page fills the mask with the
paint color and multiplies it over the photo, so shadows, panel edges and sunlight stay. Changing color costs no download.
`scripts/make_rooms.py` builds both files from the original photos.

## How paint stock works

Paint is tinted to order, so there is no stock of "Blueprint". There are cans of light, mid and deep base, and a color's light
reflectance decides which base it needs. Two colors can therefore compete for the same can, and the cart takes that into account.

Checkout takes stock with one conditional update per item (`stock >= wanted`), inside the transaction that creates the order. If two
people want the last can, the database lets one through. Unpaid orders hold stock for 40 minutes. The tests start eight buyers at
once for three cans and check that exactly three succeed.

## Security

| Risk | What the code does |
|---|---|
| Changed prices | Prices, shipping, tax and discounts are worked out on the server. A database constraint checks that each total adds up |
| Forged payment messages | Stripe signatures are verified, and the paid amount must match the order |
| Double submission | A request key makes a repeated checkout return the same order. Payment and cancellation each count once |
| Cross-site scripting | Templates escape output. The content security policy allows no inline script or style |
| Forged form posts | CSRF tokens on every form, and changes only through POST |
| Guessing order links | Links hold a random 122-bit token, stay out of caches and search, and are not sent to other sites |
| Password guessing | Argon2 hashing, with login limits per address and per account |
| Staff overreach | Permissions are checked in each view. Demo details are masked before they reach the template |
| Data kept too long | `purge_old` erases personal details after two years, as the privacy page says |
| Accountability | Order steps and stock corrections are recorded with who made them |

Production settings are the default. HTTPS redirect, HSTS and `__Host-` cookies are on unless `DEBUG=true`, and the app refuses to
start without a strong `SECRET_KEY` or with a live Stripe key.

## Deploy on Vercel and Neon

1. Create a Postgres database on Neon in AWS US East (N. Virginia) and copy its pooled connection string.
2. Import this repository on Vercel. `vercel.json` runs the migrations and the seed on each deploy, and a daily clean-up.
3. Add for **Production** only: `SECRET_KEY`, `DATABASE_URL`, `DEMO_MODE=true`, `TRUSTED_PROXY_COUNT=1`, `CRON_SECRET`,
   `OWNER_USERNAME` and `OWNER_PASSWORD`. Remove `OWNER_PASSWORD` once the account exists.

On any other host, set the values in `.env.example`, run `collectstatic`, `migrate` and `seed`, start `gunicorn config.wsgi`, and run
`python manage.py purge_old` once a day.

## Credits

Room photos from [Poly Haven](https://polyhaven.com), CC0. Icons from [Phosphor](https://phosphoricons.com), MIT. Typeface: Archivo, SIL Open Font License.
