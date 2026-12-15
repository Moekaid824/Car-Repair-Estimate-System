# Phase 4.5 — Estimating accuracy

Built on the Phase 4 pricing fix; no new Python dependencies. Use the existing Gemini key and working model.

## Installation
Stop Flask. Commit your existing working code. Back up database.db outside the project (do not commit customer data). Extract this ZIP into the project root, replacing included files. Run `python -m pip install -r requirements.txt` if needed, then `python app.py` and refresh with Ctrl+F5. The additive SQLite migration runs at startup.

## Changes
- Confirm vehicle identity before requesting a priced Gemini draft. If a VIN is supplied, the server checks it with NHTSA vPIC and rejects incomplete/error decodes or a year/make/model mismatch. No VIN is sent to Gemini by this draft endpoint. With no VIN, the estimator can manually confirm identity; fitment is still unverified. The configuration and part-type preference are draft-session fields, not stored in the database.
- Photo analysis can report a tentative vehicle mismatch; a warning resets confirmation. Photo findings are not proof of hidden damage or repairability.
- AI scope review distinguishes visible/reported evidence, repair/replace candidates and inspection-only items. Potential omissions/overlap and deterministic checks flag duplicates, unknown amounts, missing paint materials and combined scan/calibration lines. These are advisory, not a comprehensive labor-guide validation. Select which parts/operations to apply; exact textual matches against inspection-only scope are unchecked by default. Confirm the review before applying. Tax settings remain unchanged.
- Supplier catalog links plus manually recorded part number, supplier and quote reference/date. No live supplier pricing or part-number API is integrated. Quote records are user-entered, not independently verified. An edited estimate with missing supplier/reference or nonpositive quote price saves that line as manual/unverified; old estimates are otherwise unchanged by migration.
- Create Supplement on an original estimate starts a separate additional-work estimate with the original customer/vehicle details. Original totals are not changed; view the original and linked additional totals together. Identity fields are locked on linked estimates to avoid divergence. Supplements are additional charges only, not negative adjustments or revisions. Delete supplements before deleting the original. Customer/vehicle records are still per-estimate; shared profiles are planned for Phase 5.

## Verification and limits
Automated tests executed extracted backend functions against a disposable SQLite database, template rendering and Chromium with simulated API responses. Verified old total preservation, quote storage, supplement creation/parent deletion protection, simulated VIN mismatch, confirmation gating, and browser calculations. Full Flask runtime, live NHTSA, live Gemini and actual supplier quotes not tested here. No database, .env, customer records, credentials or virtual environment included. Use locally only; authentication and production deployment remain future work. Do not treat AI planning numbers as verified prices or repair procedures.

Supplier links: https://lkqcorp.com/buyparts/ ; https://www.car-part.com/ ; https://parts.ford.com/ ; https://www.partstrader.com/ . NHTSA VIN API: https://vpic.nhtsa.dot.gov/api/ .
