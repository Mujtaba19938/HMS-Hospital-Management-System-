# Hospital Management System (HMS) – plan and status

**Status: complete.** All PRD v1.0 modules are built in [hms.ipynb](hms.ipynb), connected through role-based menus, and tested (437 of 437 tests pass, all 15 PRD core cases T01-T15 pass).

## What the PRD asks for
An educational, menu-driven Hospital Management System in pure Python inside a Jupyter Notebook, with in-memory lists and dictionaries (no database, files or third-party packages), fictional data only. Five roles (Admin, Receptionist, Doctor, Pharmacist, Patient), ten modules, 15 core test cases, and a notebook that runs top to bottom.

## How it was built (one step at a time, each tested before the next)
| Step | Section in the notebook | Tests |
|------|-------------------------|-------|
| 1 | 02-03 Data setup and first main menu | - |
| 2-4 | 05 Patient registration, search, recorded tests (PRD Appendix A) | 18 |
| 5 | 04 Authentication, lockout, `require_role()` | 14 |
| 6 | 06 Doctors and availability | 28 |
| 7 | 07 Appointments | 51 |
| 8 | 08 Medical records and prescriptions | 42 |
| 9 | 09 Admissions, discharge, beds | 42 |
| 10 | 10 Pharmacy and inventory | 49 |
| 11 | 11 Billing and payments | 44 |
| 12 | 12 Emergency queue | 37 |
| 13 | 13 Admin dashboard and reports | 28 |
| 14 | 14 Integration part 1: staff accounts, patient update/archive/profile, patient portal | 56 |
| 14 | 14 Integration part 2: main menu, role dashboards, full workflow | 28 |
| 15 | Final review: test summary, PRD checklist, design choices | - |

## Final review (what was checked and changed)
- The whole notebook was executed top to bottom in a fresh kernel (about 3 seconds, no errors), then **twice in a row in one kernel** to prove it can be re-run safely (identical results, sample data does not pile up).
- **Run All now finishes.** Interactive menus are opt-in through `RUN_INTERACTIVE_DEMOS` (default `False`); the last cell starts the real system.
- Sections were put in PRD order (04 Authentication now comes before 05 Patients) and the per-module test headings were made sub-sections of one "15 - Testing summary".
- The summary cell collects every suite's results and matches the PRD's T01-T15 to the notebook tests that cover them.
- Sample output is saved in the notebook.

## Gaps found and closed during integration
The PRD requires staff account management, patient update/archive/profile and the patient portal; these were not part of the earlier steps and were added in section 14.

## Choices made where the PRD was silent
Listed at the end of the notebook ("Choices made where the PRD was silent"): contact rule (10-15 digits), slot-blocking statuses, expiry rule, made-up room rates, 20% admin-only discount cap, Transferred emergency cases leave the queue, plain-text demo passwords.

## How to run it
1. Open `hms.ipynb` in Jupyter and choose Run > Run All Cells.
2. Run the last cell to start the system and sign in with a demo account (`admin` / `admin123`, `reception1` / `rec123`, `drsmith` / `doc123`, `pharma1` / `pharm123`, `patient1` / `pat123`).
3. `.claude/launch.json` starts a local Jupyter server for this folder (no token, localhost only).

## Not included (PRD version 2.0 ideas)
Saving to JSON/CSV, SQLite/MySQL, classes, a Flask/Django interface, password hashing and audit logs, reminders and printable invoices.
