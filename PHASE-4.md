# Phase 4: Advanced AI workbench

Install over Phase 3 after stopping Flask and backing up database.db. Preserve your existing .env, database, Git repository, and virtual environment. Run `python -m pip install -r requirements.txt`, then `python app.py`. Pillow is the only newly added dependency.

The app adds an optional AI photo workflow (up to three JPEG/PNG/WebP photos, 4 MB each, maximum 20 megapixels per photo). Only analyze photos you have permission to send to Gemini. Crop or redact plates, VINs, faces and other identifiers. Metadata is stripped and resized copies are sent to Google. The app does not intentionally persist images to the estimate database or disk; Google may process or retain them according to your API account terms. Review visible-damage notes before appending them to the repair description. Images cannot verify hidden damage, structural integrity or safety.

AI estimate generation previews a draft before applying. Gemini uses the configured model and key, returns itemized labor and materials, and uses the existing shop rate configuration. It does not verify actual supplier pricing, OEM repair procedures, or labor guide times. Apply replaces existing parts, operations and extras only after confirmation and preserves tax options. If Gemini fails, the existing estimate is unchanged rather than being silently replaced by heuristic amounts. Description improvement and estimate review retain their existing fallback behavior.

The separate Vehicle Databases reference button requires the existing VEHICLE_DATABASES_API_KEY and a valid VIN. Its results are potential partial maintenance references, not guaranteed collision coverage or supplier prices. No new pricing provider was added.

Each part has a saved price-source field. The additive migration marks older records Legacy / unverified without recalculating totals. Manual edits reset the price source to Manual / unverified; select Supplier quote only after checking a quote. Labels are not independently verified. Existing saved totals, tax settings and database records are preserved by the migration.

Test locally: create/edit/view estimates; generate and discard a draft; apply a draft and check rates, totals and taxes; change a part price and check its provenance; upload a non-sensitive sample photo and verify the analysis; save and reopen. Do not deploy publicly until authentication and other security work are implemented.

Testing performed during preparation: actual SQLite migration and create/edit functions, Jinja rendering, Chromium UI and calculation tests, image decoding and metadata removal, mock AI and database responses, Python compilation and JavaScript syntax. Full Flask runtime and live provider integration were not available in the test environment.
