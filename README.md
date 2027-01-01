# EYIS-2k'27 — State Level Inter-Collegiate Meet Web Application
**Department of Information Technology | Virudhunagar Hindu Nadars' Senthikumara Nadar College (Autonomous), Virudhunagar – 626001**

## Tech Stack
- **Frontend:** HTML5, CSS3 (Midnight Black `#030407`, Pure Black `#000000`, Electric Cobalt Blue `#1558C9` with GPU-composited fluid animation + Light/Dark Mode toggle), Vanilla JavaScript
- **Backend:** Python 3.12 + Flask 3.0
- **Database:** MySQL / MariaDB (`PyMySQL`) — works with local XAMPP MySQL and cloud MySQL (`DATABASE_URL` / `MYSQL_URL` or `MYSQL_HOST` + SSL)
- **PDF, Receipts & Certificates:** ReportLab (`pdf_generator.py`) + Pillow (`qr_cropper.py`)
- **Email Dispatch:** Standard SMTP + HTTPS Port 443 Transports (`mailer.py` — Google Apps Script Webhook, Brevo API, Resend API)
- **Automated Backups:** Full ZIP backups (`backup_manager.py` — receipts, PPTs, team data & SQL schema) with 12-hour auto-backup & 24-hour retention pruning

---

## Key Features & Latest Updates
- **Landing & General Rules Flow:** Configurable home page invitation (Greeting Title, Venue, Date, Inauguration Time, Invitation Message), dedicated `/rules` page shown before registration (and read-only view for pending teams), and Light/Dark mode toggle.
- **Team Registration (`/register`):**
  - Supports multiple teams from the same college across **different UG departments** (only duplicate College + Department pairs are blocked once approved), plus **Other College** and **Other Department** (e.g., `B.Sc Data Science/AI/ML`) inputs.
  - 7 default events (Software Contest, Software Debugging, Quiz, Word Hunt, Treasure Hunt, Paper Presentation, As You Like It) + Admin-creatable custom events.
  - `₹236` per participant (tax inclusive; 1 event per participant; max 15 participants per team).
  - Auto-cropped **Payment QR**, **Pay via UPI App** deep link, Demo Payment Screenshot, and `< 15 MB` immediate upload validation.
  - **Optional One-Time PPT Upload (`.ppt` / `.pptx` only):** Immediate format and `< 15 MB` checks with remove (`×`) button; teams in Paper Presentation can also upload **once** later (before 6th January 2027) via Team Login after approval.
- **Team Login & Dashboard (`/login`, `/team`):** Email-only login showing live verification status, allotted Lot Number, automatic **Join WhatsApp Group** popup, one-time PPT upload, event rules/schedules/venues (Prelims + Finals + Valedictory), optional Coordinator display, and Feedback submission.
- **Dedicated Feedback (`/feedback`):** Event-wise star ratings & comments + General Feedback, locked per Lot Number after first submission (requires Team Leader email verification), plus Detailed Feedback PDF and list of teams not yet submitted.
- **2-Step Multi-Admin Panel (`/admin/login`, `/admin`):**
  - Protected by Username/Password and `ADMIN_SECRET_CODE` (`itdepteyis`), assigning a unique **Admin ID** (`ADM-XXXXXX`) to each admin login session.
  - **Real-Time Multi-Admin Alerts & History:** Isolated 10-second polling banner when another admin login ID modifies data + Activity History modal with Admin ID filtering and Clear History.
  - **Verification Desk:** Single & Bulk Checkbox Approval (with 2-step double confirmation), Reject/Delete (double verification enforced on all deletions), Event WhatsApp Group Link, and HTML **Admin Verification Alert Emails** (up to 2 admin email fields with payment SS attachment).
  - **Approved Teams & PPT Management:** Edit participant names, update College/Department, download **All Receipts (ZIP)** & **All PPTs (ZIP)** (`Lot_<lot>_<CollegeName>.<ext>`), and manage missing PPT uploads manually.
  - **Staff B&W PDF Reports:** Event-wise attendance PDFs, **Supplementary Reports** for late-registered teams (From Lot No. / Select Lots), Winners List PDF, Participations List PDF, Team Verification Checklist PDF, and **separate Admin toggles to hide Coordinator details** in Reports and on the Team Login page.
  - **Certificates, Official Payment Receipts & Mail:** Redesigned Merit & Participation Certificates + colorized Official Payment Receipts (`Lot_<lot>_Payment_Receipt.pdf`), **HOD & Principal Signature Upload** (auto-enhanced), **Async Background ZIP Preparation** (with progress bar, CSV checklist & receipt toggle to prevent 25+ team timeout/OOM), editable/savable Mail Subject & Body, Winners-Only / Participation-Only / Full publish modes, and per-team custom attachments.
  - **Competition Control & Shutdown:** Edit Competition Title (`EYIS-2k'28`, etc.), Toggle Team Login, **Start the Event (Live Mode)**, **Overall Championship Winners (By Lot Number)**, **Winners Page Background Music** (upload audio, volume slider, ON/OFF toggle, participant mute button), **Shutdown (Event Ended)** vs **Show Results (Animated Showcase)**, **12-Hour Auto-Backup** toggle & Full System Backup ZIP export.

---

## Step-by-Step Execution Guide (Local Windows / XAMPP)

### 1. Start Local MySQL Server
1. Open **XAMPP Control Panel**.
2. Click **Start** next to **MySQL** (ensure port `3306` is active).
   *(Alternatively, if using MySQL Community Server, ensure the MySQL service is running.)*

### 2. Configure Environment Variables (`.env`)
A `.env` file is already created in `d:\intercollege\.env` (template in `.env.example`).
Update these values before live deployment:
- `ADMIN_USERNAME` / `ADMIN_PASSWORD` (default: `admin` / `eyis27`)
- `ADMIN_SECRET_CODE` (default: `itdepteyis`)
- `FLASK_SECRET_KEY` (set a strong random string in production)
- `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DB`
- `SMTP_USERNAME` & `SMTP_PASSWORD` (or configure `MAIL_TRANSPORT` / API keys in `.env` or inside Admin Panel → **Certificates, Receipts & Mail**)

### 3. Install Dependencies (if moving to a new machine)
```powershell
cd d:\intercollege
pip install -r requirements.txt
```

### 4. Run the Application
```powershell
cd d:\intercollege
python app.py
```
On startup, `ensure_database_and_tables()` automatically:
- Creates database `eyis27` (if it does not exist)
- Creates all tables (`colleges`, `departments`, `events`, `settings`, `teams`, `event_registrations`, `event_feedback`, `general_feedback`, `email_logs`, `admin_audit_logs`)
- Seeds the 6 initial colleges, UG departments, 7 events, overall rules, home invitation settings, and payment instructions.

Open in browser:
- **Public Landing Page:** `http://127.0.0.1:5000/`
- **Symposium General Rules:** `http://127.0.0.1:5000/rules`
- **Team Registration:** `http://127.0.0.1:5000/register`
- **Team Login (Email Only):** `http://127.0.0.1:5000/login`
- **Event Feedback:** `http://127.0.0.1:5000/feedback`
- **Admin Panel:** `http://127.0.0.1:5000/admin/login`

---

## Cloud Deployment Guide (Railway / Render / Aiven / VPS)
1. Provision a cloud MySQL database (e.g., **Railway MySQL**, **Aiven for MySQL**, or **AWS RDS**).
2. Set environment variables on your host:
   - `MYSQL_URL` or `DATABASE_URL=mysql://USER:PASSWORD@HOST:PORT/DB_NAME` (or individual `MYSQL_*` variables + `MYSQL_SSL_CA` / `MYSQL_SSL_DISABLED=true`)
   - `FLASK_SECRET_KEY`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `ADMIN_SECRET_CODE`
   - `MAIL_TRANSPORT` / `SMTP_*` / `MAIL_API_KEY` / `MAIL_WEBHOOK_URL`
3. Start with Gunicorn (configured in `Procfile`):
   ```bash
   gunicorn --bind 0.0.0.0:$PORT --workers 2 --timeout 180 app:app
   ```
   *(On 0.5 GB RAM free tiers like Railway Free Plan, `--workers 1 --threads 4 --timeout 180` is recommended to avoid OOM during bulk PDF/ZIP generation.)*
*(See [RAILWAY_SETUP_GUIDE.md](RAILWAY_SETUP_GUIDE.md) and [RAILWAY_TEMPLATE_GUIDE.md](RAILWAY_TEMPLATE_GUIDE.md) for full beginner deployment steps.)*
