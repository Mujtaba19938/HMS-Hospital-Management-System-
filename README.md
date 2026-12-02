# Hospital Management System (HMS)

A learning project that builds the same Hospital Management System twice, from one requirements document (PRD v1.0):

1. **[`hms.ipynb`](hms.ipynb)**: a menu-driven console system in pure Python inside a Jupyter notebook. Data lives in memory, and each module is tested as it is built (478 tests).
2. **[`hms_web/`](hms_web/)**: a Django web app that moves the notebook's rules into a database, with an admin dashboard, reports, a page for every module and a home page for every role (581 tests).

> **Fictional data only.** This is a practice project, not a real hospital system. Never enter real patient information. The demo passwords are deliberately simple.

## What it covers

Five roles (Admin, Receptionist, Doctor, Pharmacist, Patient), each limited to what that role may do, and these modules:

| Module | Notebook | Web app |
|--------|:--------:|:-------:|
| Login, three-strike lockout, role checks | yes | yes |
| Patients (register, search, edit, archive) | yes, with CNIC and Pakistani mobile numbers | yes |
| Doctors, their working days and times, and the conditions they treat (matched at booking) | yes | admin site |
| Appointments (book, check in, complete, cancel, no-show, reschedule) | yes | yes |
| Visit records and prescriptions | yes | admin site |
| Admissions, beds and discharge with room charges | yes | yes |
| Pharmacy stock, dispensing and expiry and low-stock alerts | yes | yes |
| Billing, discounts and payments | yes | yes |
| Emergency queue (a practice simulation, not real triage) | yes | yes |
| Admin dashboard and reports | yes | yes, with charts and CSV export |
| Patient portal | yes | yes |

## Run the web app

You need Python 3.12 or newer and Git. On Windows PowerShell:

```powershell
git clone https://github.com/Mujtaba19938/HMS-Hospital-Management-System-.git
cd HMS-Hospital-Management-System-\hms_web
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py runserver 8001
```

Then open http://127.0.0.1:8001/ and sign in with a demo login:

| Role | Username | Password |
|------|----------|----------|
| Admin | `admin` | `admin123` |
| Doctor | `drsmith` | `doc123` |
| Receptionist | `reception1` | `rec123` |
| Pharmacist | `pharma1` | `pharm123` |
| Patient | `patient1` | `pat123` |

`seed_demo` creates months of fictional patients, appointments, admissions, medicines, invoices and emergency cases, with dates relative to today. Run `seed_demo --reset` to start again.

On macOS or Linux, use `.venv/bin/python` instead of `.\.venv\Scripts\python.exe`.

To run the tests:

```powershell
.\.venv\Scripts\python.exe manage.py test
```

## Run the notebook

Open [`hms.ipynb`](hms.ipynb) in Jupyter and choose **Run > Run All Cells**. Every section runs its own tests as it goes. Then run the last cell to start the menu system and sign in with one of the demo logins above. The notebook needs only Python and Jupyter, with no other packages.

## Where to read more

| File | What it is |
|------|------------|
| [`hms_web/README.md`](hms_web/README.md) | The web app in detail: every page, the rules each one enforces, how access works, the calculations behind the dashboard, and what is not included |
| [`DASHBOARD_PLAN.md`](DASHBOARD_PLAN.md) | The plan the web app was built from, and its progress, page by page |
| [`PLAN.md`](PLAN.md) | How the notebook was built step by step, its test counts, and the choices made where the PRD was silent |

## Project layout

```
hms.ipynb            the notebook version
PLAN.md              the notebook's plan and status
DASHBOARD_PLAN.md    the web app's plan and progress
hms_web/             the Django project
  accounts/          users, roles, login and the role home pages
  dashboard/         Overview, Reports and every dashboard calculation
  patients/ appointments/ inpatient/ pharmacy/ billing/ emergency/   one app per module
  doctors/ clinical/ models edited in the admin site
  core/              shared code, constants and the seed_demo command
  templates/ static/ shared templates, CSS and JavaScript
```

## Built with

Python, Jupyter, Django, SQLite (locally) and Postgres (online, see [Put it online](hms_web/README.md#put-it-online-vercel-with-a-neon-postgres-database)). The web pages use plain HTML, CSS and a little JavaScript: no front-end framework, and nothing is loaded from other websites. They support light and dark themes, work at phone width and can be used with the keyboard alone.
