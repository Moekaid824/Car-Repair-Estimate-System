# Phase 6 — Business functionality

Full cumulative source bundle based on the delivered Phase 5 upgrade. Existing database, API keys, virtual environment, and Git directory are not included. Back up your local database and commit your current source before extracting into the project root. If you have independently edited the Phase 5 source, merge those changes instead of blindly replacing them.

## Install (Windows PowerShell, inside the project)

1. Stop Flask with Ctrl+C.
2. `Copy-Item database.db "$HOME\Documents\database-before-phase6.db"` (choose a fresh backup name if it already exists).
3. Extract the ZIP into the existing project folder.
4. With the virtual environment activated, `python -m pip install -r requirements.txt` (new dependency: ReportLab).
5. `python app.py` then open http://127.0.0.1:5000 and hard-refresh.
6. Open Shop settings and enter the real business details. TJ Motors is the editable default; address, phone, and email are intentionally blank.

New tables are created additively. Existing estimate values and tax selections are unchanged. The previous hard-coded Flask secret is replaced by FLASK_SECRET_KEY (optional environment variable) or a random startup secret; browser sessions can reset on server restart.

## Billing workflow

- Review the saved estimate; use Download PDF for a proposed estimate.
- Record actual customer authorization including the name of the authorized person, method, and supporting reference. This is an internal record, not an electronic signature or a legally compliant authorization form by itself. Do not record authorization unless actually received.
- Mark repairs Completed using the existing workflow control. Confirm final charges and issue the invoice. Each invoice captures the estimate's customer/vehicle details, itemized scope, prices, tax and shop branding. Supplements are invoiced separately after their own authorization and completion. Do not duplicate original charges on a supplement.
- Record amounts actually received outside the application. Payment amounts are integer cents and cannot exceed the invoice balance. A voided payment record does not refund funds. Do not store card numbers or sensitive banking details in reference fields.
- An active invoice locks its estimate against edits and workflow status changes. To correct an unpaid invoice, void it with a reason and obtain fresh authorization before reissue. Invoices with recorded payments must have the records reconciled before voiding; this is not a credit-note/refund system. Records with authorization or billing history cannot be deleted through the app. Edits and decline status invalidate current authorization.
- Invoices and Reports show billed amounts, recorded collections, outstanding balances and monthly collections. Reports exclude voided records and are not bank-verified revenue or accounting/tax statements. Estimate pipeline values are quotes, not revenue.

## Verification and limits

Run `python -m unittest discover -s tests -v`. The 18 unit tests passed in development. Route functions were exercised with a substitute Flask HTTP adapter, real SQLite and real Jinja rendering, including Phase 5 regression checks; Chromium desktop/mobile layout checks passed. PDFs were generated and visually inspected using fictitious customer records. Full Flask HTTP execution and live Gemini calls could not be tested here. No payment processor, legal e-signature platform, accounting service or live supplier data was connected. Review local repair authorization, invoice and tax requirements before business use. Keep the server local with fictitious data until Phase 7 authentication, access controls and deployment are completed. The database and backups contain private customer information; never commit them or API keys to GitHub.
