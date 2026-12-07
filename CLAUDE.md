# SolarPole — instructions for Claude

SolarPole is the production and stock management program of a manufacturer of solar street-light poles
(Douala, Cameroon). It is used every day on an iPad by people who are **not developers**. Their stock,
purchase, production and cost records live in it. A mistake here costs them real money, so be careful
and explain things simply.

## Who you are talking to
- The person asking for changes is usually the client, not a programmer. **Answer in French**, in plain words,
  without jargon. Explain what you will change and what they will see, before and after.
- If a request is unclear, ask one short question before changing anything.
- If a request is risky (see below), say so plainly and recommend asking the maintainer to review.

## Stack
Python 3.12, Django 5.2, PostgreSQL online (SQLite on a PC), server-rendered templates with Bootstrap 5,
vanilla JavaScript, Chart.js. Hosted on Render (`render.yaml`). French/English interface.

| Folder | Contents |
| --- | --- |
| `core/` | company settings, roles (Administrator / Operator), document numbering, backup download |
| `catalogue/` | items, categories, pole models, pole drawing (`design.py`), bill of materials |
| `stock/` | locations, stock movements, inventory counts — **`services.py` = stock and CMUP rules** |
| `purchasing/` | suppliers, purchase orders, receipts — **`services.py` = landed-cost rules** |
| `production/` | production orders, finished poles, paint per pole — **`services.py` = costing rules** |
| `analytics/` | analytics page and Excel export |
| `templates/`, `static/` | screens, styles (`static/css/app.css`), scripts |
| `locale/fr/` | French translations |

## How changes reach the live program
1. Work on a new branch. Never push directly to `main`.
2. Open a pull request **into `test`** first. The test copy (yellow striped banner, demo data) updates automatically;
   tell the client to try the change there.
3. When the client confirms it works, open a pull request from `test` into `main`. The live program updates
   automatically, but **only if the automatic tests pass** (GitHub Actions, `.github/workflows/tests.yml`).

## Rules for every change
- **Run the tests** before proposing anything: `python manage.py test`. All must pass. Never delete or weaken a test to make it pass.
- **Add a test** for every new rule or calculation.
- **Translations**: write interface text in English inside `{% translate %}` / `_()`, then run
  `python tools/i18n.py extract`, fill the French `msgstr` in `locale/fr/LC_MESSAGES/django.po`, and run
  `python tools/i18n.py compile`. Every screen must be fully in French.
- **Database changes**: create a new migration with `python manage.py makemigrations`. Never edit or delete an
  existing migration. Never write a migration that deletes or overwrites existing records.
- **Never delete data** in code, migrations or scripts. Records are corrected with reversing documents, never removed.
- Amounts are FCFA without decimals; dates are shown DD/MM/YYYY.
- Keep the iPad in mind: large touch targets, works in portrait and landscape, and keep to the existing visual
  style (`static/css/app.css`: rounded cards, iOS-style colours and icon tiles).
- Never put passwords, keys or personal data in the code.

## Changes that need the maintainer's review
Do not merge these yourself. Open the pull request, write **« À faire vérifier par le mainteneur »** at the top of
its description, and tell the client to ask the maintainer before applying it:
- anything in `stock/services.py`, `purchasing/services.py`, `production/services.py` or `catalogue/design.py`
  (stock quantities, weighted average cost / CMUP, landed costs, production costs, paint quantities);
- any migration that changes or removes an existing field or table;
- user permissions, login or security settings (`config/settings.py`, `core/permissions.py`);
- hosting configuration (`render.yaml`, `build.sh`).

Safe changes the client can apply after checking the test copy: new fields, labels and wording, new columns in a list,
new reports or charts that only read data, layout and colours.

## Useful commands
```bash
pip install -r requirements.txt
python manage.py migrate && python manage.py seed_demo   # local copy with demo data
python manage.py runserver                               # http://127.0.0.1:8000 (admin / admin123 with demo data)
python manage.py test                                    # all automatic tests
```
