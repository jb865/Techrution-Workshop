# Techrution Institute of Technology — Workshop Portal

## Quick preview
Open `preview.html` in a browser. This is a self-contained offline page with no invented schedules or registration processing. The payment form is disabled in this file. The application itself runs on a local or hosted Python server.

## Windows: start the actual app
**Easiest option:** Extract the entire ZIP, then double-click `Open_Admin.bat` to launch the actual server and open the admin login once it is ready. Double-click `Start_Portal.bat` instead to open the student page. Keep the server window open. Python 3.11+ and internet for the first dependency installation are required. If you already have an existing portal database, preserve its `data/` folder.

Manual setup:
1. Install Python 3.11 or newer from python.org; select Add Python to PATH.
2. Extract the ZIP, open PowerShell inside the `techrution_workshops` folder, and run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/ for the student page. Open http://127.0.0.1:8000/admin for the admin dashboard. The requested initial local password is `7322`. Override it with a strong unique `ADMIN_PASSWORD` before hosting or accepting real bookings.

For macOS/Linux, run `python3 -m venv .venv`, `source .venv/bin/activate`, `pip install -r requirements.txt`, then `uvicorn app:app --host 127.0.0.1 --port 8000`.

## Set your workshop schedule
- Nine workshop cards are included: Etsy, Amazon, eBay, Shopify, TikTok Shop, Daraz, Digital Marketing, Freelancing and WordPress. The six added topics and agendas are proposed, not verified against the institute catalog; review and edit them in **Manage workshops** before publishing their schedules.
- Enter the first date and time (Pakistan time) for each workshop and save. Each workshop repeats every five days from its own first date and time. Use different initial dates if you want staggered sessions. Actual dates are intentionally blank until you publish them. Bookings are not accepted for unpublished schedules.
- Every workshop has a fixed fee of PKR 499, payable to the supplied Easypaisa account: 03136024723, Muhmammad Junaid Ali Qureshi. Confirm the exact registered account title before going live. The app does not collect Easypaisa PINs, OTPs or banking credentials.
- The confirmed brand scheme is white and blue. The exact blue (#1760C8) is an approximation, because the original logo file and reference website could not be accessed. The header, footer and admin pages use plain institute text until the real logo file is placed at `static/brand-logo.png`. See `BRANDING.md`. Marketplace wordmarks are stylized text, not official logo assets.

## Payment workflow
Student selects the workshop, enters name/phone/email, pays independently via Easypaisa, and uploads a valid image (JPG, PNG or WEBP, up to 4 MB). The booking remains pending. The admin reviews the screenshot and independently verifies that the payment actually arrived in Easypaisa before approving or rejecting it. A screenshot alone is not proof of settled payment. The dashboard shows each record and private screenshot. Only approved bookings can be exported or synchronized. There is no automated Easypaisa API, automatic email/SMS notification, seat-capacity management, or public status lookup.

## Google Sheets: connect your own sheet
The integration code is included; no real Google account is connected yet.
1. In Google Cloud Console, create or select a project, enable Google Sheets API, and create a dedicated service account. If your organization's policies allow it, generate a JSON service-account key and keep it in a secure location outside this project and outside any public web directory. Prefer a managed secret store for production.
2. Create a private Google Sheet with a dedicated empty tab called `Approved`. Give the service account's email address Editor access to this sheet only. Do not share the sheet publicly.
3. Find the spreadsheet ID in its URL (the segment after `/d/`). In PowerShell set the variables below before starting the server:

```powershell
$env:GOOGLE_SHEET_ID = 'YOUR_SPREADSHEET_ID'
$env:GOOGLE_APPLICATION_CREDENTIALS = 'C:\secure\service-account.json'
$env:GOOGLE_SHEET_TAB = 'Approved'
```

4. Restart the server. Approve a controlled test booking. The app writes column headers if the tab is empty and appends the approved booking using a unique booking ID. If the sync fails, the database retains the approved booking, the dashboard shows `Needs sync`, and you can use **Retry sync**. The approved CSV export remains available. Credentials, tab setup, and actual external API calls must be verified in your environment; the live Google Sheets integration has not been tested against your account.

## Deployment checklist
This is a runnable MVP, not a hosted or production-certified service. Before accepting real payments and personal data:
- Deploy behind HTTPS on a Python-capable host. Set `HTTPS_ONLY=1`, a strong random `SESSION_SECRET`, a strong `ADMIN_PASSWORD` and a persistent private `DATA_DIR` for local SQLite or a managed PostgreSQL `DATABASE_URL` for Vercel. Keep the SQLite database, private receipt images and credentials outside public web roots. Do not deploy the preview as the live site.
- The initial password 7322 is not suitable for public deployment. Basic sign-in throttling (5 failed attempts per IP per 15-minute window) is included; configure additional proxy request-size limits and login/booking rate limiting, monitored backups, and a data retention/deletion process. Review access permissions, privacy notice, payment dispute/refund policies, and operational security. Protect your approved sheet and receipts. Single-admin password login is intended for the initial MVP, not a substitute for a full identity system.
- Test schedule, duplicate receipt, failed sync, rejection, approvals and backup/restore on your actual host before publishing. The system blocks exact duplicate image bytes and repeated email per session, not all possible receipt fraud.
- For public deployment, the application must remain running on the host. SQLite data and the private session secret persist in `data/` by default on a local server. Do not delete this folder during local upgrades. Vercel requires a persistent PostgreSQL database and explicitly configured session secret.

## Files
- `app.py`: FastAPI backend, SQLite database, private payment images, scheduling, admin auth, approval, Sheets sync.
- `templates/`: public and admin HTML pages.
- `static/`: responsive styling and JavaScript.
- `preview.html`: standalone interactive public-page mockup, with no real submissions or invented session dates.
- `test_portal.py`: local automated flow test. Install `httpx` to run it (`python -m pip install httpx`), then `python test_portal.py`.

## Admin analytics
The admin-only dashboard shows the number of pseudonymous browser sessions, live activity in the last 90 seconds, referrals/UTM sources, page views, observed navigation transitions, booking funnel, submitted screenshots, verified payments and verified revenue. The 2D Pakistan map uses approximate IP-derived city coordinates and shows unknown locations separately. Vercel geolocation headers are used when available; for other hosts set `GEOIP_CITY_DB` to a local MaxMind-compatible city database. Counts start from deployment and are not historical traffic or unique human beings. The dashboard refreshes every 15 seconds. No raw visitor IP is stored by analytics. Publish an appropriate privacy notice, configure retention, and review whether consent is required before launch. Admin Education is not connected; its API/access and data schema are needed to integrate its separate traffic and payments.

## Vercel deployment
1. Extract the ZIP and use the `techrution_workshops` folder as the project root. Keep `app.py`, `requirements.txt`, `templates/` and `static/` together. Do not deploy `preview.html`.
2. Create a private Git repository and import it into Vercel, or run `vercel` from the project directory with the current Vercel CLI. Select the FastAPI framework. Vercel detects the `app.py` entrypoint.
3. Provision a persistent managed PostgreSQL database (for example Neon) and set `DATABASE_URL` to its connection string. Set a unique strong `ADMIN_PASSWORD` (at least 12 characters) and a random `SESSION_SECRET` (at least 32 characters) in Vercel's environment settings. The initial local password 7322 is deliberately not accepted in production. Never commit credentials. The app initializes its schema on startup.
4. Optionally configure `GOOGLE_SHEET_ID`, `GOOGLE_SHEET_TAB` and `GOOGLE_SERVICE_ACCOUNT_JSON` as environment secrets. Follow the Sheets setup above. Receipts are private in PostgreSQL; the 4 MB upload cap is intentionally below the standard Vercel payload limit.
5. Deploy a preview environment and test admin login, publish an approved schedule, booking, receipt upload, manual approval, Sheet sync, analytics and database persistence across redeploys. Only then promote to production and attach a domain. PostgreSQL and live Vercel deployment have not been tested here.

References: https://vercel.com/docs/frameworks/backend/fastapi and https://vercel.com/docs/headers/request-headers and https://vercel.com/docs/functions/limitations.
