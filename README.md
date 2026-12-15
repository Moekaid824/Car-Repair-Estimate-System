# Car Repair Estimate System

A full-stack Python/Flask automotive repair estimating and shop-management application. Designed around a repair-shop workflow, from vehicle intake and technician-reviewed AI estimates to authorization, invoicing and payment records.

## Features

- Customer and vehicle profiles, VIN decoding via NHTSA vPIC, reusable repair history and linked supplements.
- Gemini-assisted damage photo analysis, structured component inspection, editable repair descriptions, itemized estimates, evidence review and configurable economy/advanced modes.
- Separate mechanical, body, paint and materials rates; parts classifications, documented price and labor references, configurable tax categories, live totals.
- PDF estimates and invoices, authorization records, immutable issued invoice snapshots, partial payment records, balances and reports.
- Administrator and staff access, scrypt password hashes, session expiry and revocation, CSRF tokens, login throttling, local activity log and consistent SQLite backups.
- Responsive web interface with Times New Roman typography. PDF exports use locally installed Times New Roman when available, otherwise standard Times fonts.

AI results are draft suggestions, not verified supplier quotes, manufacturer labor-guide times, or safety determinations. Payments are recorded, not processed. Authorization records are not an electronic-signature service. No live supplier pricing integration is included.

## Technology

Python, Flask, SQLite, HTML/Jinja, CSS, JavaScript, Google Gemini API, NHTSA vPIC, Pillow, ReportLab, Waitress, Git/GitHub.

## Local Windows setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python manage.py create-admin
python app.py
```

Open http://127.0.0.1:5000 and sign in using the administrator account you created. Passwords are entered through a hidden terminal prompt and must be at least 6 characters (maximum 128). Use a longer unique password for real customer data. If activation is blocked, use `.\.venv\Scripts\python.exe` instead of `python` for every command. The app uses a local SQLite file by default. Gemini is optional: configure `GEMINI_API_KEY` in your environment or local `.env` using `.env.example` as a reference. Do not commit credentials or customer databases. AI Settings controls the active model; the default is Gemini 2.5 Flash for a new configuration.

## Tests

```powershell
python -m unittest discover -s tests -v
```

Tests use disposable data, not the shop database. No live AI calls are required. See [Phase 7 deployment guide](PHASE-7.md) for access control, backup, recovery and private multi-device setup.

## Portfolio demonstration

Use fictional customers and sample vehicle details. Show the dashboard, AI damage workbench, itemized estimate, invoice, and administrator page. Do not publish credentials, real customers, invoice details, VINs or private server URLs. A private repository link is not viewable by people without access.

## Current scope

Local/private-network application, not a publicly hosted or independently audited production system. Before handling real customer information, verify access, encrypted storage, backups, tax treatment, customer authorization requirements and data-sharing permissions for AI use. The host must remain online for remote users.
