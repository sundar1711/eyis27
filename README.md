# EYIS-2k'27 — State Level Inter-Collegiate Meet Web Application
**Department of Information Technology | Virudhunagar Hindu Nadars' Senthikumara Nadar College (Autonomous), Virudhunagar – 626001**

## Tech Stack
- **Frontend:** HTML5, CSS3 (Midnight Black `#030407`, Pure Black `#000000`, Electric Cobalt Blue `#1558C9` with GPU-composited fluid animation), Vanilla JavaScript
- **Backend:** Python 3.12 + Flask 3.0
- **Database:** MySQL / MariaDB (`PyMySQL`) — works with local XAMPP MySQL and cloud MySQL (`DATABASE_URL` or `MYSQL_HOST` + SSL)
- **PDF & Certificates:** ReportLab (`pdf_generator.py`)
- **Email Dispatch:** SMTP (`mailer.py`) with Gmail App Password support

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
- `FLASK_SECRET_KEY` (set a strong random string in production)
- `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DB`
- `SMTP_USERNAME` & `SMTP_PASSWORD` (your Gmail address and 16-character Google App Password — can also be configured inside the Admin Panel under **Certificates & Mail**)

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
- Creates all tables (`colleges`, `departments`, `events`, `settings`, `teams`, `event_registrations`, `email_logs`)
- Seeds the 6 initial colleges, departments, 7 events, overall rules, and payment instructions.

Open in browser:
- **Public Landing Page:** `http://127.0.0.1:5000/`
- **Team Registration:** `http://127.0.0.1:5000/register`
- **Team Login (Email Only):** `http://127.0.0.1:5000/login`
- **Admin Panel:** `http://127.0.0.1:5000/admin/login`

---

## Cloud Deployment Guide (Render / Railway / Aiven / VPS)
1. Provision a cloud MySQL database (e.g., **Aiven for MySQL**, **Railway MySQL**, or **AWS RDS**).
2. Set environment variables on your host:
   - `DATABASE_URL=mysql://USER:PASSWORD@HOST:PORT/DB_NAME` (or individual `MYSQL_*` variables + `MYSQL_SSL_CA` if required)
   - `FLASK_SECRET_KEY`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`
   - `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`
3. Start with Gunicorn (already configured in `Procfile`):
   ```bash
   gunicorn --bind 0.0.0.0:$PORT --workers 2 app:app
   ```
*(Note: For ephemeral cloud filesystems like Render free tier, mount a persistent disk at `/app/uploads` so uploaded payment receipts and `.pptx` files persist across restarts.)*
