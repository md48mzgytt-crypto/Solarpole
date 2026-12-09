# SolarPole — production & stock management for solar street-light poles

Offline, bilingual (FR/EN) application for a manufacturer of public solar street-light poles.
Built with Python / Django and SQLite; runs on one Windows PC and opens in the browser.

**Status: phases 1 and 2 (stock, purchasing, pole designer, production, analytics).**

## What phase 1 contains

| Module | Screens |
| --- | --- |
| Dashboard | Stock value, items under minimum, open orders, amounts owed, overdue supplier invoices, latest movements |
| Catalogue | Items (FR/EN names, units, minimum stock, CMUP), categories, pole models with bill of materials (read-only view) |
| Stock | Stock by location, stock card per item with running balance, movements journal, opening stock, adjustments, scrap, transfers, inventory counts with printable count sheet |
| Purchasing | Suppliers, purchase orders (FCFA or foreign currency), goods receipts with landed-cost allocation, supplier invoices and payments, printable purchase order |
| Pole designer | Draw each pole model section by section (straight or conical tubes, lengths, diameters, wall thickness, joints: welded, sleeve, slip-fit with overlap, flange), brackets, LED heads and solar panel; up to two paints in any colour or RAL, same or different, two-colour poles; live height, steel weight, paint surface and litres; copy a model to make a variant; printable drawing |
| Production | Bill of materials per model (versioned, tubes added from the drawing), standard hours, hourly rates and overhead rule; production orders: draft → released (shortage check) → in progress (materials issued, extra issues, returns, extra costs) → completed (actual hours, **paint actually used per coat**, scrap, quality check); finished poles with serial numbers, actual cost and **litres of each paint used on each pole**; standard vs actual cost |
| Analytics | Period 3/6/12/24 months: purchases and payments, poles produced, production cost by component, actual vs standard cost per pole, month-end stock value, consumption by category, purchases by supplier, cost per model with paint per pole, most used items, slow-moving stock; each chart has a data table; Excel export (6 sheets) |
| Sales & distribution | Customers; sales orders for pole models and stocked items (lamps, panels, kits); delivery notes with poles chosen by serial number and items taken out of stock at CMUP; partial deliveries; payments and deposits; margin on delivered goods; printable order confirmation and delivery note |
| Lamp catalogue | Product page per lamp series (RoadSmart ranges pre-loaded: all-in-one, all-in-two, split): photo gallery, description, key features, configuration table (power, lumens, panel, battery, mounting height, pole top, autonomy), stock per configuration, recommended poles; photos uploaded from the iPad or fetched from the manufacturer's site, stored in the database |
| Administration | Company details and logo, users and roles (Administrator / Operator) |

Spec requirements covered: CAT-01/02 (data model), MAT-01/02/03, STK-01 → STK-06, ACH-01 → ACH-06, NF-01, NF-02, NF-04, NF-05.

### Production costing
- **Standard cost per pole** = BOM materials at current CMUP + paint planned from the drawing (painted surface ÷ coverage, per coat) + standard hours × workstation rates + overhead (percentage of direct cost or fixed amount per pole). Frozen on the order at release.
- **Actual cost per pole** = (materials issued + paint actually used + actual hours × rates + overhead + extra costs) ÷ poles produced. Frozen at completion.
- **Paint**: at completion, the litres of each coat actually used are entered for the whole order, taken out of paint stock, and shared equally between the poles produced; each pole keeps its litres and cost per coat and colour.

### Business rules implemented
- **Stock = sum of movements.** Nobody types a stock quantity; every change is a dated, signed movement with its user. Movements are never edited or deleted — mistakes are corrected with an opposite movement.
- **CMUP (weighted average cost)** recalculated at each receipt across all locations: `(Q_stock × CMUP_old + Q_in × cost_in) / (Q_stock + Q_in)`. Issues, transfers and adjustments are valued at the current CMUP and do not change it.
- **Landed costs**: freight, customs, transit and other costs (FCFA) are spread over receipt lines in proportion to each line's value in FCFA, so imported panels and batteries carry their true cost.
- **No negative stock** by default (setting in Company settings).
- **Gap-free numbering** per year: `BC-2026-0001` (purchase orders), `REC-…` (receipts), `INV-…` (inventories).
- Purchase order status follows receipts automatically: sent → partly received → fully received.
- Inventory: blind count sheet (system quantity not printed), differences posted as adjustments on validation (Administrator only).

## Online (iPad) — recommended

SolarPole runs online on Render, with a PostgreSQL database, https and automatic updates from GitHub. It is used on the iPad through Safari, added to the home screen so it opens full-screen like an app.
Everything is prepared: `render.yaml` (live program + database + test copy), `build.sh`, the GitHub Actions tests, and `CLAUDE.md` (the rules Claude Code follows when the client asks for changes).
**Step-by-step setup: see [DEPLOY.md](DEPLOY.md).**

## Installation on a Windows PC (offline alternative)

1. Install **Python 3.12 or newer** from python.org (tick “Add python.exe to PATH”).
2. Copy the `solarpole` folder to e.g. `C:\SolarPole`.
3. Double-click **`setup.bat`** (needs internet once, to download Django). It creates the database and asks for the administrator username and password.
4. Double-click **`start.bat`** every day. The browser opens on http://127.0.0.1:8000. Close the black window to stop the application.

After installation, internet is no longer needed.

### Demonstration
**`demo.bat`** starts a separate demo database with fictitious items, suppliers and orders (port 8001), without touching real data.
Logins: `admin` / `admin123` (administrator) and `magasin` / `magasin123` (operator).

### Backups
**`backup.bat`** copies the database to `backups\` and keeps the last 30 copies. `backup.bat E:\SolarPole` copies to a USB key.
Schedule it daily with the Windows Task Scheduler until the automatic backup of phase 4 is delivered.
All data lives in the `data\` folder (`solarpole.sqlite3`, uploaded logo, secret key).

## First steps for the client
1. **Company settings**: name, address, NIU, RCCM, logo.
2. **Users**: create one account per person (Administration → Users), choose role and language in the profile.
3. **Items**: create the items (or send the list for import).
4. **Opening stock**: New movement → “Opening stock”, with quantity and unit cost for each item.
5. Then work normally: purchase orders → receipts → stock.

## For developers

```bash
python -m venv .venv && .venv\Scripts\activate      # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate && python manage.py seed_demo
set SOLARPOLE_DEBUG=1 && python manage.py runserver
python manage.py test                                 # business-rule tests (CMUP, landed costs, inventory…)
```

Project layout:

```
config/       settings, URLs, FR/EN date & number formats
core/         company settings, roles, document numbering, language, template helpers
catalogue/    items, categories, pole models, bills of materials
stock/        locations, movements, inventory counts; stock/services.py = posting rules & CMUP
purchasing/   suppliers, purchase orders, receipts, supplier invoices; purchasing/services.py = landed costs
templates/    screens (Bootstrap 5, served locally — no internet needed)
locale/fr/    French translations (django.po)
tools/        serve.py (start), backup.py, i18n.py (translations without gettext)
```

### Translations
Interface strings are written in English in the code and translated in `locale/fr/LC_MESSAGES/django.po`.
After changing texts: `python tools/i18n.py extract`, fill the empty `msgstr` lines, then `python tools/i18n.py compile`.

### Moving to several users later
Install PostgreSQL on a server, put the database settings in `config/local_settings.py`, add the server's address to `ALLOWED_HOSTS`, and run the app behind a proper web server. No data model change is needed.

## Next phases
- **Phase 3 — Sales & pricing**: customers, quote → order → delivery → invoice, payments, price lists, margin warnings, bilingual print-outs.
- **Phase 4 — Packaging**: PDF exports, audit log, Windows installer, scheduled backups; sales and margin analytics once Sales exists.
