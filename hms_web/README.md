# HMS Dashboard (Django)

A web dashboard for the Hospital Management System. It follows [DASHBOARD_PLAN.md](../DASHBOARD_PLAN.md) in the parent folder. **Fictional data only; not a real hospital system.**

Status: **all 8 phases done** (setup, data, calculations, login and roles, Overview cards, period and layout controls, Reports, final QA), plus the Patients, Appointments, Admissions, Pharmacy, Billing and Emergency pages and a home page for every other role. 581 tests pass. See "Handover" at the end for what is and is not included.

## Run it (Windows PowerShell)

```powershell
cd "D:\saylani agentic ai\hms_web"
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py runserver 8001
```

Then open http://127.0.0.1:8001/ (home) or http://127.0.0.1:8001/admin/ (browse all the data).

Demo logins (created by `seed_demo`): `admin` / `admin123`, `reception1` / `rec123`, `drsmith` / `doc123`, `pharma1` / `pharm123`, `patient1` / `pat123`. Demo passwords only.

`seed_demo --reset` wipes the hospital data and creates it again; `--seed N` changes the random seed. Dates are relative to today, so there is always recent activity.

## Run the tests

```powershell
.\.venv\Scripts\python.exe manage.py test
```

581 tests (about 20 seconds): the smoke tests, one test per business rule on the models, checks that the demo data obeys the notebook's rules, the dashboard calculations, the login, lockout, role-access and page-shell tests, the Overview tests, the phase 6 tests and the Reports tests (below), and the colour-contrast and query-count checks. Tests use a fast password hasher, only when run with `manage.py test`.

## Put it online (Vercel with a Neon Postgres database)

Vercel runs the app as a serverless function. Its disk is read-only and wiped between runs, so the data lives in a free Neon Postgres database instead of the SQLite file. Locally nothing changes: with no Postgres address set, the app keeps using `db.sqlite3`.

1. **Project:** import the GitHub repository in Vercel and set **Root Directory** to `hms_web`.
2. **Database:** in the Vercel project, open **Storage**, create a **Neon** (Postgres) database and connect it to the project. This adds `DATABASE_URL` (pooled, used by the site) and `DATABASE_URL_UNPOOLED`.
3. **Secret key:** under **Settings > Environment Variables**, add `DJANGO_SECRET_KEY` with a long random value. This command makes one:
   ```powershell
   .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(50))"
   ```
4. **Tables and demo data:** run these once from your computer, pointed at Neon. Copy the `DATABASE_URL_UNPOOLED` value from Vercel (Storage > your database > .env.local) into the first line:
   ```powershell
   $env:DJANGO_DATABASE_URL = "postgresql://...paste the unpooled address here..."
   .\.venv\Scripts\python.exe manage.py migrate
   .\.venv\Scripts\python.exe manage.py seed_demo
   Remove-Item Env:DJANGO_DATABASE_URL
   ```
   Run `migrate` again the same way after any change that adds a migration.
5. **Deploy:** push to GitHub (or press **Redeploy**). The site opens at your `*.vercel.app` address.

How the settings behave on Vercel (Vercel sets `VERCEL=1`; see `config/settings.py`):

| Setting | On Vercel | Locally |
|---------|-----------|---------|
| `DEBUG` | off unless `DJANGO_DEBUG=1`, so error pages never show code or settings | on |
| `DJANGO_SECRET_KEY` | required; the site refuses to start without it | a fixed development key |
| Database | `DJANGO_DATABASE_URL`, else `DATABASE_URL`; must be a Postgres address or the site refuses to start | `db.sqlite3` (a non-Postgres `DATABASE_URL` left by other tools is ignored) |
| Allowed hosts | every `*.vercel.app` address, plus any in `DJANGO_ALLOWED_HOSTS` (comma separated, for a custom domain) | localhost only |
| Static files | served by WhiteNoise | served by Django |

**The demo logins are public.** They are printed above, so anyone who finds the site can sign in as `admin`. That is fine for fictional demo data, but never put real information in it. To lock it down, change the passwords in `/admin/` after seeding.

## The Overview (phases 5 and 6)

Sign in as `admin` and open `/`. Nine cards for a period (the last 30 days by default) compared with the period before it, or with something else you choose (see "Phase 6 controls"). The page uses the whole window: there is no maximum width, and on big screens the text grows a little. The cards share a 12-column grid; a short card slides up beside a tall one, and when everything is shorter than the window the spare height is shared out so there is no gap at the bottom.

| Card | What it shows |
|------|---------------|
| Appointments (funnel) | Booked, Showed up, Visit recorded, Billed, Paid in full, with the conversion and drop-off at each step. Hover or focus a step for its tooltip; the step that loses the most is highlighted first and named underneath. |
| Billing | Invoiced, the change against the previous period, the mix of charges, what was received, and what is still unpaid. |
| Returning patients | A step line: each day, week or month (follows the Daily / Weekly / Monthly switch), the share of patients seen who had visited before. |
| Activity over time | Completed visits and money received per day, week or month as bars, with a mark for the compared period at the same position. A switch picks Visits or Money received. |
| Appointments / New patients by weekday | Two dot-matrix cards with the peak day and the change against the previous period. |
| Insights | Up to three plain, rule-based observations that are true right now (emergencies, low stock, expiry, no-show trend, bed occupancy, unpaid money). |
| Bed occupancy | A ring with occupied, available and maintenance beds. |
| Needs attention | Open emergency cases, low stock and expiry lists. The bell in the header counts the same alerts. |

- **Period.** Use the period button (it opens quick choices, two date pickers and a "Compared to" menu), or put `?start=YYYY-MM-DD&end=YYYY-MM-DD` in the address. The longest period is two years. A mistaken value shows what was wrong and falls back to the closest valid choice.

### Phase 6 controls

- **Compared to:** the previous period (default), the same period last year, or a period you choose (`?compare=previous|year|custom&cstart=&cend=`). Every "vs" figure and badge names what it is compared with.
- **Daily / Weekly / Monthly** (`?gran=daily|weekly|monthly`). Weeks are blocks of 7 days counted from the start of the period; months are calendar months cut to the period. A period with more than 120 bars is drawn with weekly (or monthly) bars and says so.
- **No page reload.** Changing the period, the comparison or the detail refreshes the cards in place and updates the address (the Back button works). Plain links and a plain form do the same with a reload if JavaScript is off. This is a few lines of JavaScript (`static/js/overview.js`) instead of HTMX, so nothing is downloaded from another website.
- **Customize and Add widget.** *Customize* shows arrows and a cross on every card: move a card earlier or later, or remove it. *Add widget* lists the cards that are not shown. Each person's choice is saved on the server (`DashboardLayout`, one row per Admin) and *Reset layout* returns to the default. The server checks every saved layout against the card list (unknown or repeated cards are refused), the endpoints (`POST /layout/` and `/layout/reset/`) are Admin-only and need the CSRF token.
- **Small screens.** Down to a phone the grid becomes two columns, then one; the period button wraps; nothing scrolls sideways.
- **Command bar** (floating at the bottom, or press `/` anywhere). Type a word such as `billing` or `stock`, or `/` to list everything: `/funnel`, `/billing`, `/beds`, `/attention`... jump to a card, `/7d` `/30d` `/90d` change the period, `/daily` `/weekly` `/monthly` change the detail, `/compare-year` `/compare-previous` change the comparison, `/customize` turns on layout editing, `/dark` `/light` change the theme. It is keyword matching, not AI.
- **One list drives everything.** `dashboard/registry.py` lists the cards once; the page, a card-by-card HTML endpoint (`/widgets/<card>/`, used by *Add widget*) and a JSON endpoint (`/api/widgets/<card>/`) all use it, so they cannot disagree. All three are Admin-only.
- **Drawn without a chart library.** The charts are inline SVG and CSS (`dashboard/viewmodels.py` works out the shapes, the templates in `dashboard/templates/dashboard/widgets/` draw them), so the page still loads nothing from other websites, and the shapes can be tested without a browser.
- **Every chart is also written out.** Each has its numbers in a hidden table or in text, a label for screen readers, and never relies on colour alone. Animations respect "reduce motion".

## Reports (phase 7)

Admins open **Reports** in the top navigation (`/reports/`). One tab per area: Summary, Appointments, Admissions, Pharmacy, Billing, Emergency, each with key figures and tables for a period.

- **Period:** quick choices (Today, Last 7 / 30 days, This month, Last month) or any two dates (`?tab=billing&start=YYYY-MM-DD&end=YYYY-MM-DD`). A mistake is explained and the Summary / last 30 days are shown instead.
- **Heatmap:** the Appointments tab shows busiest hours by weekday; every cell prints its number as well as its shade.
- **Export CSV:** downloads the tab being viewed (`/reports/export/`) with every row (the page shows at most 200 per table). Money is written as plain numbers so a spreadsheet can add it up, and text that starts with `=`, `+`, `-` or `@` is quoted so it cannot run as a formula.
- **Generate report:** opens the print dialog (choose "Save as PDF"). The print layout drops the header, tabs and buttons and keeps rows from splitting across pages.
- The page and the CSV are built from the same function (`dashboard/services/reports.py`), so they cannot disagree. Both are Admin-only.

## Patients page

Open **Patients** in the navigation (`/patients/`). The notebook's patient rules, on a web page:

- **Find:** one box matches an exact ID, part of a name, or part of a phone number; a filter shows Active (default), Archived or All; 20 per page.
- **Register / edit** (Admin and Receptionist): name, age, gender, blood group, contact (10 to 15 digits), address and an optional emergency contact. Errors are listed next to each field and nothing is saved until everything is valid. The ID (P001, P002...), registration date and status are set by the system and cannot be typed or changed, so every appointment, visit and bill stays with the same person.
- **Patient page** (Admin, Receptionist, Doctor): details, recent appointments and admissions; visit records only for Admin and Doctor; bills only for Admin and Receptionist.
- **Archive / restore** (Admin only, by a POST button): nobody is deleted, and a patient with a current admission cannot be archived. Everything is checked on the server for every request, not only by hiding buttons.

## Appointments page

Open **Appointments** in the navigation (`/appointments/`). The notebook's section 07, on a web page:

- **List:** today and the next 6 days by default; quick choices (Today, Next 7 days, Last 30 days, Next 30 days, All dates), any two dates, a patient or appointment search, a doctor and a status filter, 25 per page.
- **Book** (Admin and Receptionist): patient ID, doctor, date and time. The patient must be Active; the doctor must be Active with working days and time slots, work that weekday and offer that time; a doctor cannot have two Booked / Checked-in / Completed appointments at the same time (Cancelled and No-show free the slot). Once a doctor and date are chosen, the free times appear as buttons; without JavaScript you type HH:MM. The database enforces the one-appointment-per-slot rule too, so two people booking at the same moment cannot both succeed. Like the notebook, booking a date in the past is not blocked.
- **Appointment page:** details and history, with only the buttons that role may press right now: Check in, Mark no-show, Cancel and Reschedule (Admin and Receptionist); Complete (Admin and Doctor). Booked goes to Checked-in, Completed, No-show or Cancelled; Checked-in to Completed or Cancelled; finished ones cannot be changed. A stale page cannot change a finished appointment: the status is re-read under a lock.
- **From a patient's page** the *Book appointment* button fills in the patient ID.

## Admissions page

Open **Admissions** in the navigation (`/admissions/`, Admin and Receptionist). The notebook's section 09:

- **Three views:** *In hospital now* (oldest stay first, with a Discharge button), *All admissions* (search by patient, admission ID or bed; filter by status) and *Beds* (every ward with each bed's status, daily rate and who is in it).
- **Admit:** patient ID, an Available bed, an Active doctor, a reason and a date (today by default). The patient must be Active and not already admitted. The bed becomes Occupied, and the bed type's daily rate is saved on the admission (`core/constants.py` has the rates). The patient page and each free bed have shortcuts that fill in the form. The database also refuses two active admissions for one patient or one bed, and the bed is locked while admitting, so two people cannot take the same bed.
- **Discharge:** the page previews billable days (days between the dates, at least 1) and the room charge before you confirm; a date before admission is refused. The days and charge are saved on the admission for billing, and the bed becomes Available.
- **Beds (Admin only):** add a bed (the ID is typed, e.g. B210, and must be new) and put an Available bed under maintenance or back. An occupied bed cannot go under maintenance.
- Doctors, Pharmacists and Patients get a 403 page here, as in the notebook.

## Pharmacy page

Open **Pharmacy** in the navigation (`/pharmacy/`, Admin and Pharmacist). The notebook's section 10:

- **Medicines:** search by ID or part of a name; filter All, Low stock (below 10), Expired (expiry before today) or Expiring soon (within 30 days). The chips at the top show the same counts the dashboard's alerts use. Rows are tagged Low stock, Out of stock, Expired, Expires soon.
- **Add / edit:** name, category, price, opening stock, expiry and supplier. Quantity can never be edited: it changes only through **Add stock** and **Issue**, and every change writes a stock movement (opening stock, stock in or issue) with the balance afterwards, the unit price at the time, the date and who did it. Each medicine page lists its latest 50 movements.
- **Issue (sale):** the quantity must be positive and no more than the stock on hand; an expired medicine cannot be issued (one that expires today still can).
- **Prescriptions:** open one by ID (or from the recent list). Only prescriptions from completed visit records are shown, with the medicines only, never the diagnosis. For each pending line the pharmacist picks the matching catalogue medicine and the units; each line can be dispensed only once (recorded as `RX001#1`). Doctors may view a prescription but not dispense it.
- Stock changes lock the medicine and prescription while they run, so two people cannot issue the same stock or the same line at once.

## Billing page

Open **Billing** in the navigation (`/billing/`, Admin and Receptionist). The notebook's section 11:

- **Invoices:** newest first; search by invoice ID, patient ID or name; filter Unpaid, Partially Paid or Paid. Paid, balance and status are always worked out from the payments (rounded to cents, so float noise cannot mislabel an invoice).
- **New invoice** (two steps): enter the patient, then see the charges already collected for them: the doctor's fee for each Completed appointment, the room charge for each Discharged admission, and each medicine dispensed against their prescriptions. Each charge remembers its source and can be billed only once (the database enforces it). Add other charges (e.g. Laboratory) on up to four lines, switch automatic collection off if you wish, and the discount (Admin only, at most 20% of the subtotal; a Receptionist has no discount field and the server refuses one anyway). Charges cannot be negative; quantities are whole numbers of at least 1.
- **Invoice page:** charges, subtotal, discount, total, paid and still owed, the payments, and a Print button. The total never changes when a payment is made.
- **Record a payment:** above zero, no more than the balance, dated no earlier than the invoice, by Cash, Card, Bank Transfer or Mobile Wallet (only the method is recorded; no real payment is taken). The invoice is locked while the payment is checked, so two people cannot overpay together.

## Emergency page

Open **Emergency** in the navigation (`/emergency/`, Admin, Receptionist and Doctor). The notebook's section 12. It is a practice simulation: staff choose the priority, and the system does not judge how serious a case is.

- **Queue:** the open cases (Waiting, Assigned, In Treatment), most urgent first (Critical, High, Medium, Low), then earliest arrival, then the order they were registered. It shows how long each case has waited and a count per priority. **All cases** lists every case, including Transferred and Closed ones, newest first, with search and a status filter.
- **Register a case** (Admin, Receptionist, Doctor): an existing patient ID, or a name for a walk-in who is not registered; the reported reason; the priority; the arrival time (blank means now).
- **Clinical steps** (Admin and Doctor only; a Receptionist sees the case but not the buttons, and the server refuses them anyway): assign an active doctor (while Waiting or Assigned), start treatment (only once a doctor is assigned), change the priority (while the case is open), transfer to a named place, and close with an optional outcome note.
- **Allowed moves:** Waiting to Assigned, Transferred or Closed; Assigned to In Treatment, Transferred or Closed; In Treatment to Transferred or Closed; Transferred to Closed. A closed case cannot change. Each step is added to the case history, and the case is locked while it changes.

## Home pages for the other roles

Every role except Admin starts at `/welcome/`, which shows that role's own page (the notebook's section 14 role dashboards). The figures come from `dashboard/services/roles.py`; nothing is stored, and each page runs the same number of queries however many records there are.

- **Doctor** (only their own records): today's appointments and who is checked in and waiting, bookings for the next 7 days, visit records still in Draft and the latest completed ones (with the prescription), their open emergency cases and how many cases are waiting for any doctor.
- **Receptionist:** today's appointments and who is still to arrive, beds free and occupied, patients admitted now, bills not fully paid (oldest first, with the total owed) and the emergency queue. Buttons to register a patient, book an appointment and register an emergency case.
- **Pharmacist:** prescriptions from completed visits with lines nobody has dispensed yet (oldest first), the low-stock report (below 10), expired medicines and those expiring within 30 days, and what was issued today.
- **Patient** (only their own record): profile, upcoming and earlier appointments, prescriptions from completed visits with each medicine marked Dispensed or Not yet collected, and bills with paid, still owed and status. The diagnosis and visit notes are never shown, and there are no links to staff pages.

## Login and access (phase 4)

- **Sign in** at `/login/`. The five demo logins work; the login page lists them only while `DEBUG` is on (a developer's own computer).
- **Same message for everything wrong.** A wrong password and an unknown username both say "Invalid username or password." An inactive account is named as inactive only when the password was right.
- **Three-strike lock (the notebook's rule).** Three wrong passwords in a row lock the account for 15 minutes (`core/constants.py`); while locked, even the correct password is refused. A success in between resets the count. An Admin can unlock accounts from the admin site ("Unlock selected accounts").
- **Roles are checked on the server.** `accounts/permissions.py` has `@role_required(...)` and `RoleRequiredMixin`. The Overview is Admin-only: a visitor is sent to the login page, a signed-in person with another role gets a 403 page. Role changes and deactivations take effect on the very next request.
- **After login** an Admin goes to the Overview; every other role goes to their own home page at `/welcome/` (see "Home pages for the other roles").
- **Returning to a page after login.** If you were sent to the login page from another page, you go back to it, but only when it is a page of this site that your role may open (`accounts.permissions.can_open` reads each page's role rule). Otherwise you go to your own home page, so nobody lands on a "not allowed" page.
- **Sessions** end when the browser closes and after 8 hours. Signing out is a POST form (CSRF-protected).
- **Shell:** top navigation per role (each role sees only the pages it may use), avatar menu, and a light/dark toggle that remembers your choice and never flashes the wrong colours. Nothing is loaded from other websites.
- `manage.py check --deploy` still warns about HTTPS, HSTS and the dev secret key. That is expected on a developer's computer; set `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0` and serve over HTTPS before any real hosting.

## The dashboard calculations

`dashboard/services/` holds every figure the dashboard will show. It has no web code, so a view only has to draw what it returns. Nothing is stored: it is all counted from the records.

```python
from dashboard.services import DateRange, build_dashboard, make_report, appointment_funnel

build_dashboard()                               # the admin snapshot (the notebook's build_dashboard)
make_report(DateRange.month('2030-01'))         # counts and totals for a range (the notebook's make_report)
appointment_funnel(DateRange.last_days(30))     # Booked > Showed up > Visit recorded > Billed > Paid in full
```

| Function | Feeds this card |
|----------|-----------------|
| `build_dashboard`, `make_report`, `daily_report`, `monthly_report` | Overview figures and the Reports page |
| `appointment_funnel` | Funnel (five steps, each a subset of the one before) |
| `appointments_by_weekday`, `new_patients_by_weekday` | The two dot-matrix cards, with the change against the previous period |
| `billing_summary` | Billing card: invoiced, received, charge mix, outstanding |
| `return_patient_rate` | Return-patient line chart (share of each month's patients who had visited before) |
| `busiest_hours` | Heatmap (hour of day by weekday) |
| `bed_occupancy`, `alerts`, `insights` | Occupancy ring, the alert bell, and the Insights card (rule-based, only what is true now) |

Rules carried over from the notebook, and tested against its hand-counted data: a cancelled appointment is never counted as completed; money received comes from payments, not invoice totals; every date range includes both end dates; the "previous period" is the same length and ends the day before. When there is nothing to compare with, a percentage is `None`, never an invented number.

## Layout

| App | What it holds |
|-----|---------------|
| `accounts` | Custom `User` with a role (Admin, Doctor, Receptionist, Pharmacist, Patient) and the link to a doctor or patient record |
| `patients`, `doctors` | Patient register (archived, never deleted) and doctor profiles with working days and time slots |
| `appointments` | Appointments; the database refuses two active bookings for the same doctor, date and time |
| `clinical` | Visit records and prescriptions (lines) |
| `inpatient` | Beds and admissions; one active admission per patient and per bed |
| `pharmacy` | Medicines and stock movements (quantity is explained by the movements) |
| `billing` | Invoices, charges and payments; paid, balance and status are always worked out from the payments |
| `emergency` | Emergency cases with priority and status |
| `core` | Shared code: readable codes (P001, INV012...), validators, constants, the `seed_demo` command and the data/model tests |
| `dashboard` | The dashboard pages (placeholder for now) |
| `config/`, `templates/`, `static/` | Settings and URLs, project-wide templates, design tokens (`static/css/tokens.css`) |

## Things to know

- **Rules live in the database.** The notebook checked its rules in Python; here the important ones are constraints (unique active slot, one active admission, no negative prices, payments above zero, each automatic charge billed once...), so no code path can break them.
- **Money and SQLite.** SQLite adds decimal columns as floating-point numbers, which leaves tiny errors (`0.1 + 0.7` is `0.7999999999999999`). Always round summed money to cents before comparing it (see `Invoice.paid`). PostgreSQL does not have this problem.
- **Readable codes.** Records keep the notebook's IDs (`P001`, `A001`, `INV001`, `MV0001`...), generated by `core.models.CodedModel`.
- Settings read `DJANGO_SECRET_KEY` and `DJANGO_DEBUG` from the environment; the defaults are for local learning use only.


## Handover (phase 8)

**Checked in the final pass**
- `manage.py test`: 353 tests pass; `makemigrations --check` finds nothing missing.
- **Query counts:** the Overview stays within 70 queries and each Reports tab within 40, and adding more records does not add queries (tests add 25 appointments, invoices and payments and compare).
- **Colour contrast (WCAG AA):** a test reads `tokens.css` and checks body and muted text on every surface, trend colours, button and navigation text and the focus ring, in both themes. Changing a colour re-runs it.
- **Keyboard and screen readers:** one `h1` per page, every card labelled by its heading, every chart also written out as text or a hidden table, every button and field named, a visible focus ring, "skip to content", and "reduce motion" respected. Checked on the Overview and each Reports tab.
- **Screens:** looked at in the browser at 3440, 2560 and 1920 wide, tablet and phone, in light and dark. Nothing scrolls sideways and nothing is loaded from another website.

**Not included (later work)**
- Every page in the navigation is built. Doctor records, staff logins and visit records are still edited in `/admin/`.
- The Overview and Reports are Admin-only; the other roles have the simpler home pages above.
- Visit records have no page of their own yet; an Admin enters them in `/admin/`.
- The Print / "Generate report" button opens the browser's print dialog; there is no server-made PDF.
- SQLite is used. Moving to PostgreSQL means changing `DATABASES` in `config/settings.py` and re-running `migrate` and `seed_demo`.
- The command bar is keyword matching, not AI.

**Before using it anywhere real**
`manage.py check --deploy` lists what to change; with the defaults it reports the six development-only warnings. Set `DJANGO_SECRET_KEY` to a long random value and `DJANGO_DEBUG=0` (that also turns on secure cookies), add the real host to `ALLOWED_HOSTS`, serve it over HTTPS, and replace the demo passwords. The demo data is fictional.

**Where things live**
`dashboard/services/` (all calculations, including `reports.py`), `dashboard/viewmodels.py` (shapes for the drawings), `dashboard/registry.py` (the list of cards), `dashboard/layout.py` (saved layouts), `dashboard/views.py`, `dashboard/templates/`, `static/css`, `static/js`, and `dashboard/tests/` (the notebook's hand-counted data set is `fixtures.py`).
