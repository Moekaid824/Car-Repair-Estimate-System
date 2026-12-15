# Phase 7 — Security, typography and private deployment

## Upgrade from Phase 6

1. Stop the existing server (Ctrl+C) and commit only source files. Do not commit your database, secrets, backups or customer images.
2. With the app stopped, copy `database.db` to a private folder outside the repository. If you configured `REPAIR_DB_PATH`, back up that database instead. Protect the backup like the original.
3. Extract the complete Phase 7 ZIP into the project folder. The ZIP does not contain a database, credentials, virtual environment or font files.
4. Run `python -m pip install -r requirements.txt` in the activated environment. Flask 3.1+ and Waitress are required. Existing requirements include Pillow and ReportLab.
5. Run `python manage.py create-admin`. Pick a username, display name and strong password (6–128 characters accepted; longer unique passwords are recommended for real customer data). Never use a shared administrator account. This command initializes the additive database migration. There is no public registration or default password.
6. Run `python app.py`, then open http://127.0.0.1:5000. Sign in. Ctrl+F5 refreshes the CSS.

## Access model

All business pages, PDFs and APIs require employee sign-in. Administrator access is required for shop and AI settings, reports, estimate deletion, voiding invoices and payments, account management and backups. Staff can work with estimates, customers, vehicles, authorizations, invoices and record payments. Staff can change their own password. Administrators may create staff/admin accounts, disable access and reset passwords. An admin cannot disable or demote their own account from the website. Changes to access or passwords invalidate older sessions. Passwords are hashed with scrypt. Sessions expire after eight hours. The login throttle is ten attempts within 15 minutes by account or source address; a reverse proxy may cause users to share a source address. Only the trusted host operator should be able to run the CLI.

The secret is generated once in `instance/session.key` unless `FLASK_SECRET_KEY` is explicitly configured. Protect it with Windows account permissions. Do not rotate or delete it casually; doing so invalidates sessions. CSRF protection applies to POST forms and AI JSON/upload requests. The AI estimate review now uses POST. Debug mode is off. Security headers and host allowlisting are configured. The activity log records auth/account events and HTTP request outcomes, not a tamper-proof business audit trail or proof of successful changes.

## One shared application on two computers

Use one always-on shop computer as the host, with the SQLite database on its local disk. Other computers open the website in their browser. **Do not put the live SQLite database in OneDrive, a network share or GitHub, and do not run a second independent copy expecting automatic synchronization.** Code can still be cloned on both machines for development.

For a private deployment, `python serve.py` uses Waitress on 127.0.0.1:5000. To access it from other devices, use a private HTTPS reverse proxy. One optional approach is Tailscale Serve. Install and configure Tailscale on both computers, authorize only trusted users/devices and limit access with your tailnet policy. In a separate terminal on the host, run `tailscale serve 5000` to obtain the HTTPS hostname (see official documentation below). Stop the app and set these environment variables before starting Waitress again, replacing the hostname with the actual returned name:

```powershell
$env:REPAIR_HTTPS = "1"
$env:REPAIR_ALLOWED_HOSTS = "localhost,127.0.0.1,YOUR-HOST.YOUR-TAILNET.ts.net"
python serve.py
```

Browse to the actual `https://...ts.net` URL from the second authorized computer and sign in. When secure cookies are enabled, use HTTPS rather than the plain local HTTP URL. Do not enable Funnel, open router ports or expose the Flask debug server. Verify that access fails from a device outside the private network. Keep the host running, patched and protected; HTTPS and login alone do not establish production readiness. Tailscale setup and real multi-device access have not been tested in this environment. Official documentation: https://tailscale.com/docs/features/tailscale-serve and https://tailscale.com/docs/reference/tailscale-cli/serve.

## Backup and recovery

Administrator > Security & backups > Create database backup uses SQLite's online backup API and checks database integrity. You can also run `python manage.py backup` on the host. Default location: `instance/backups/`. Backups are not encrypted by the app; use encrypted local/off-device storage and access controls. Schedule copies with your operating system if needed. No public download endpoint is provided. To restore, stop the app, preserve the current database in a separate private folder, copy the desired backup over the configured database path, and restart. If SQLite sidecar files exist, preserve them with the old database and ensure no stale WAL/SHM files remain beside the restored copy before restart. Test restoration using a disposable database first. The restored database includes employee password hashes and permissions as of that backup; review accounts after restoring. Do not share backups or place them in GitHub.

If you lose an administrator password, run `python manage.py reset-password` on the trusted host. It prompts for a username and new password without printing it.

## Times New Roman

All website pages and form controls use Times New Roman with a serif fallback. PDF generation uses the Windows system `times.ttf` and `timesbd.ttf` when available; `REPAIR_FONT_DIR` can point at a locally installed font directory. Otherwise ReportLab uses Times-Roman and Times-Bold. Fonts are not distributed in this package.

## Verification before real use

Run `python -m unittest discover -s tests -v`; sign in as administrator, create a staff test account, check that staff cannot access `/security` or `/shop-settings`, verify estimate creation, AI photo analysis, AI review, printing, PDF exports, payments, logout, backup/restore and private-network access. Use fictional data. Live Gemini, real Flask integration and real HTTPS deployment must be verified on the host. Before real customers, independently review security, privacy/data retention, supplier data licensing, repair authorization and applicable tax requirements. SQLite remains a single-host database; no cloud synchronization or public hosting is included.
