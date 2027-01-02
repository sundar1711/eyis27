import csv
import hmac
import io
import ipaddress
import json
import mimetypes
import os
import re
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import wraps

import pymysql
from flask import (
    Flask,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from markupsafe import Markup, escape as html_escape
from PIL import Image, ImageOps
from werkzeug.utils import secure_filename

from config import Config
from db import (
    ensure_database_and_tables,
    get_connection,
    get_settings_dict,
)
from demo_receipt import extract_upi_id, generate_demo_payment_screenshot
from mailer import (
    _render_email_template,
    _resolve_smtp_config,
    open_smtp_connection,
    send_admin_approval_notification_email,
    send_admin_team_action_email,
    send_admin_verification_request_email,
    send_team_certificates_email,
    test_smtp_connection,
)
from pdf_generator import (
    enhance_signature_image,
    filter_certificate_registrations,
    generate_certificate_pdf,
    generate_detailed_feedback_pdf,
    generate_payment_receipt_pdf,
    generate_staff_event_report_pdf,
    generate_team_leader_summary_pdf,
    generate_team_participations_pdf,
    generate_team_verification_pdf,
    generate_winners_list_pdf,
)
from qr_cropper import crop_qr_image, detect_qr_crop_box
from backup_manager import (
    create_full_backup_zip,
    list_local_backups,
    load_backup_state,
    run_scheduled_backup_if_changed,
    save_backup_state,
)

app = Flask(__name__)
app.config.from_object(Config)
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 604800  # Cache static assets for 7 days

_STATIC_MTIME_CACHE = {}
_QR_BYTES_CACHE = {"mtime": None, "data": None}
_DEMO_SS_CACHE = {"key": None, "data": None}


@app.template_global("static_v")
def static_v(filename):
    """Returns a cache-busted static URL using file mtime so browsers cache images/assets cleanly."""
    clean_name = str(filename or "").lstrip("/")
    cached = _STATIC_MTIME_CACHE.get(clean_name)
    if cached is None:
        full_path = os.path.join(app.root_path, "static", clean_name.replace("/", os.sep))
        try:
            cached = int(os.path.getmtime(full_path))
        except OSError:
            cached = 0
        _STATIC_MTIME_CACHE[clean_name] = cached
    return url_for("static", filename=clean_name, v=cached) if cached else url_for("static", filename=clean_name)

os.makedirs(Config.RECEIPT_UPLOAD_FOLDER, exist_ok=True)
os.makedirs(Config.PPT_UPLOAD_FOLDER, exist_ok=True)
os.makedirs(Config.QR_UPLOAD_FOLDER, exist_ok=True)
os.makedirs(Config.MUSIC_UPLOAD_FOLDER, exist_ok=True)
os.makedirs(Config.SIGNATURE_UPLOAD_FOLDER, exist_ok=True)
os.makedirs(Config.BACKUP_FOLDER, exist_ok=True)

_db_init_lock = threading.Lock()
_db_initialized = False
_auto_backup_lock = threading.Lock()
_auto_backup_thread_started = False


def _is_auto_backup_enabled(settings):
    return str((settings or {}).get("auto_backup_enabled", "true")).strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _auto_backup_worker():
    interval = max(60, int(getattr(Config, "AUTO_BACKUP_INTERVAL_SECONDS", 43200) or 43200))
    while True:
        time.sleep(60)
        try:
            state = load_backup_state(Config.BACKUP_FOLDER)
            if not state.get("auto_backup_enabled", True):
                continue
            last_ts = float(state.get("last_check_ts") or 0)
            if (time.time() - last_ts) < interval:
                continue
            with _auto_backup_lock:
                # Re-check after acquiring lock
                state = load_backup_state(Config.BACKUP_FOLDER)
                if not state.get("auto_backup_enabled", True):
                    continue
                last_ts = float(state.get("last_check_ts") or 0)
                if (time.time() - last_ts) < interval:
                    continue
                conn = get_connection(autocommit=True)
                try:
                    settings = get_settings_dict(conn)
                    if not _is_auto_backup_enabled(settings):
                        state["auto_backup_enabled"] = False
                        save_backup_state(Config.BACKUP_FOLDER, state)
                        continue
                    ev_title = _get_event_title(settings)
                    run_scheduled_backup_if_changed(conn, Config, ev_title)
                finally:
                    conn.close()
        except Exception:
            pass


def _start_auto_backup_scheduler():
    global _auto_backup_thread_started
    if _auto_backup_thread_started:
        return
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return
    _auto_backup_thread_started = True
    state = load_backup_state(Config.BACKUP_FOLDER)
    if not state.get("last_check_ts"):
        # Record initial check timestamp on startup if none exists so first 12h check runs at +12h
        from backup_manager import save_backup_state
        state["last_check_ts"] = time.time()
        state["last_check_at"] = datetime.now().strftime("%d %b %Y, %I:%M %p")
        save_backup_state(Config.BACKUP_FOLDER, state)
    t = threading.Thread(target=_auto_backup_worker, name="HourlyAutoBackupThread", daemon=True)
    t.start()


@app.before_request
def _ensure_db_once():
    global _db_initialized
    if _db_initialized:
        return
    with _db_init_lock:
        if not _db_initialized:
            ensure_database_and_tables()
            _db_initialized = True
            _start_auto_backup_scheduler()


_VISITOR_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_RECENT_VISIT_CACHE = {}
_VISIT_CACHE_LOCK = threading.Lock()
_TRACKED_PAGE_LABELS = {
    "/": "Home Page",
    "/rules": "General Rules",
    "/register": "Team Registration",
    "/login": "Team Login",
    "/team": "Team Dashboard",
    "/feedback": "Event Feedback",
}


def _extract_client_ip():
    xff = (request.headers.get("X-Forwarded-For") or "").strip()
    if xff:
        first_ip = xff.split(",")[0].strip()
        if first_ip:
            return first_ip[:64]
    xri = (request.headers.get("X-Real-IP") or "").strip()
    if xri:
        return xri[:64]
    return (request.remote_addr or "")[:64]


_IP_GEO_CACHE = {}
_IP_GEO_LOCK = threading.Lock()
_INFLIGHT_GEO_IPS = set()


def _normalize_ip_for_geo(raw_ip):
    text = (raw_ip or "").strip()
    if not text:
        return "", False
    if text.startswith("[") and "]" in text:
        text = text[1:text.index("]")]
    elif text.count(":") == 1 and "." in text:
        text = text.split(":", 1)[0]
    try:
        ip_obj = ipaddress.ip_address(text)
    except ValueError:
        return "", False
    if getattr(ip_obj, "ipv4_mapped", None) is not None:
        ip_obj = ip_obj.ipv4_mapped
    is_local = (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    )
    return str(ip_obj), is_local


def _format_geo_parts(*parts):
    cleaned = []
    seen_low = set()
    for part in parts:
        val = " ".join(str(part or "").strip().split())
        if not val:
            continue
        low = val.lower()
        if low in seen_low:
            continue
        seen_low.add(low)
        cleaned.append(val)
    return ", ".join(cleaned)[:200]


def _extract_header_geo_location():
    cf_city = urllib.parse.unquote((request.headers.get("CF-IPCity") or "").strip())
    cf_region = urllib.parse.unquote((request.headers.get("CF-Region") or "").strip())
    cf_country = urllib.parse.unquote((request.headers.get("CF-IPCountry") or "").strip())
    if cf_country.upper() in ("XX", "T1"):
        cf_country = ""
    if cf_city or cf_region or cf_country:
        loc = _format_geo_parts(cf_city, cf_region, cf_country)
        if loc:
            return loc

    v_city = urllib.parse.unquote((request.headers.get("X-Vercel-IP-City") or "").strip())
    v_region = urllib.parse.unquote((request.headers.get("X-Vercel-IP-Country-Region") or "").strip())
    v_country = urllib.parse.unquote((request.headers.get("X-Vercel-IP-Country") or "").strip())
    if v_city or v_region or v_country:
        loc = _format_geo_parts(v_city, v_region, v_country)
        if loc:
            return loc
    return ""


def _get_cached_ip_location(raw_ip):
    clean_ip, is_local = _normalize_ip_for_geo(raw_ip)
    if not clean_ip:
        return "", True
    if is_local:
        return "Localhost / Private Network", True
    now_ts = time.time()
    with _IP_GEO_LOCK:
        entry = _IP_GEO_CACHE.get(clean_ip)
        if entry is not None:
            expires_at, loc = entry
            if expires_at > now_ts:
                return loc, True
            _IP_GEO_CACHE.pop(clean_ip, None)
    return "", False


def _cache_ip_location(clean_ip, location_str, ttl_seconds):
    now_ts = time.time()
    with _IP_GEO_LOCK:
        if len(_IP_GEO_CACHE) > 2500:
            expired = [k for k, (exp, _) in _IP_GEO_CACHE.items() if exp <= now_ts]
            for k in expired:
                _IP_GEO_CACHE.pop(k, None)
            if len(_IP_GEO_CACHE) > 2500:
                for k in list(_IP_GEO_CACHE.keys())[:500]:
                    _IP_GEO_CACHE.pop(k, None)
        _IP_GEO_CACHE[clean_ip] = (now_ts + ttl_seconds, location_str)


def _lookup_ip_location_remote(clean_ip):
    if not clean_ip:
        return ""
    encoded_ip = urllib.parse.quote(clean_ip, safe="")
    providers = [
        (
            f"https://ipwho.is/{encoded_ip}?fields=success,city,region,country",
            lambda d: _format_geo_parts(d.get("city"), d.get("region"), d.get("country"))
            if d.get("success") is True
            else "",
        ),
        (
            f"http://ip-api.com/json/{encoded_ip}?fields=status,city,regionName,country",
            lambda d: _format_geo_parts(d.get("city"), d.get("regionName"), d.get("country"))
            if str(d.get("status") or "").lower() == "success"
            else "",
        ),
        (
            f"https://ipapi.co/{encoded_ip}/json/",
            lambda d: _format_geo_parts(d.get("city"), d.get("region"), d.get("country_name"))
            if not d.get("error")
            else "",
        ),
    ]
    for url, parser in providers:
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "EYIS-Portal/1.0", "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                if getattr(resp, "status", 200) != 200:
                    continue
                payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(payload, dict):
                    loc = parser(payload)
                    if loc:
                        _cache_ip_location(clean_ip, loc, 43200)
                        return loc
        except Exception:
            continue
    _cache_ip_location(clean_ip, "", 600)
    return ""


def _resolve_ip_location_sync(raw_ip):
    clean_ip, is_local = _normalize_ip_for_geo(raw_ip)
    if not clean_ip:
        return ""
    if is_local:
        return "Localhost / Private Network"
    cached_loc, hit = _get_cached_ip_location(clean_ip)
    if hit:
        return cached_loc
    return _lookup_ip_location_remote(clean_ip)


def _schedule_visitor_location_lookup(raw_ip):
    clean_ip, is_local = _normalize_ip_for_geo(raw_ip)
    if not clean_ip or is_local:
        return
    with _IP_GEO_LOCK:
        if clean_ip in _INFLIGHT_GEO_IPS:
            return
        _INFLIGHT_GEO_IPS.add(clean_ip)

    def _worker():
        try:
            loc = _lookup_ip_location_remote(clean_ip)
            if loc:
                conn_geo = None
                try:
                    conn_geo = get_connection(autocommit=True)
                    with conn_geo.cursor() as cur_geo:
                        cur_geo.execute(
                            """
                            UPDATE page_visits
                            SET visitor_location = %s
                            WHERE (ip_address = %s OR ip_address = %s)
                              AND (visitor_location IS NULL OR visitor_location = '')
                            """,
                            (loc, raw_ip, clean_ip),
                        )
                except Exception:
                    pass
                finally:
                    if conn_geo is not None:
                        conn_geo.close()
        finally:
            with _IP_GEO_LOCK:
                _INFLIGHT_GEO_IPS.discard(clean_ip)

    threading.Thread(target=_worker, name="VisitorGeoLookupThread", daemon=True).start()


def _parse_user_agent(ua_raw):
    ua = (ua_raw or "").strip()
    ua_low = ua.lower()
    if not ua_low:
        return None, None
    for skip_kw in ("kube-probe", "healthcheck", "uptimerobot", "pingdom", "statuscake"):
        if skip_kw in ua_low:
            return None, None

    is_bot = any(kw in ua_low for kw in ("bot", "crawler", "spider", "slurp", "curl/", "python-requests", "wget/"))
    if is_bot:
        device_type = "Bot"
    elif "ipad" in ua_low or "tablet" in ua_low or ("android" in ua_low and "mobile" not in ua_low):
        device_type = "Tablet"
    elif "mobile" in ua_low or "iphone" in ua_low or "ipod" in ua_low or "windows phone" in ua_low:
        device_type = "Mobile"
    else:
        device_type = "Desktop"

    if "iphone" in ua_low or "ipad" in ua_low or "ipod" in ua_low:
        os_name = "iOS"
    elif "android" in ua_low:
        os_name = "Android"
    elif "windows" in ua_low:
        os_name = "Windows"
    elif "mac os x" in ua_low or "macintosh" in ua_low:
        os_name = "macOS"
    elif "cros" in ua_low:
        os_name = "ChromeOS"
    elif "linux" in ua_low:
        os_name = "Linux"
    else:
        os_name = "Other OS"

    if "edg/" in ua_low or "edga/" in ua_low or "edgios/" in ua_low:
        browser = "Edge"
    elif "opr/" in ua_low or "opera" in ua_low:
        browser = "Opera"
    elif "samsungbrowser" in ua_low:
        browser = "Samsung Browser"
    elif "firefox/" in ua_low or "fxios/" in ua_low:
        browser = "Firefox"
    elif "chrome/" in ua_low or "crios/" in ua_low:
        browser = "Chrome"
    elif "safari/" in ua_low:
        browser = "Safari"
    elif is_bot:
        browser = "Automated"
    else:
        browser = "Browser"

    return device_type, f"{browser} · {os_name}"


def _format_team_visitor_identity(team_row):
    if not team_row:
        return ""
    status = (team_row.get("verification_status") or "").upper()
    if status == "APPROVED" and team_row.get("lot_number") is not None:
        prefix = f"Lot #{team_row['lot_number']}"
    elif status == "PENDING":
        prefix = "Pending Verification"
    elif status == "REJECTED":
        prefix = "Rejected"
    else:
        prefix = "Team"
    col = (team_row.get("college_name") or "").strip()
    dept = (team_row.get("department_name") or "").strip()
    email = (team_row.get("leader_email") or "").strip()
    parts = [prefix]
    if col:
        parts.append(f"{col} ({dept})" if dept else col)
    if email:
        parts.append(email)
    return " · ".join(parts)[:255]


@app.after_request
def _track_public_page_visit(response):
    try:
        if request.method != "GET" or response.status_code != 200:
            return response
        if "text/html" not in (response.content_type or "").lower():
            return response
        path = request.path or "/"
        if path not in _TRACKED_PAGE_LABELS:
            return response

        ua_raw = (request.headers.get("User-Agent") or "")[:500]
        device_type, browser_os = _parse_user_agent(ua_raw)
        if device_type is None:
            return response

        raw_vid = (request.cookies.get("eyis_vid") or "").strip()
        if _VISITOR_TOKEN_RE.match(raw_vid):
            visitor_token = raw_vid
            needs_cookie = False
        else:
            visitor_token = uuid.uuid4().hex[:24]
            needs_cookie = True

        team_obj = getattr(g, "_visitor_team", None)
        team_id = team_obj.get("id") if isinstance(team_obj, dict) else session.get("team_id")
        if team_id and not isinstance(team_obj, dict):
            # Lightweight lookup only if logged-in team visits another tracked page like Home/Rules
            conn_t = None
            try:
                conn_t = get_connection(autocommit=True)
                with conn_t.cursor() as cur_t:
                    cur_t.execute(
                        "SELECT id, lot_number, verification_status, college_name, department_name, leader_email FROM teams WHERE id = %s",
                        (team_id,),
                    )
                    team_obj = cur_t.fetchone()
            except Exception:
                team_obj = None
            finally:
                if conn_t is not None:
                    conn_t.close()

        visitor_identity = _format_team_visitor_identity(team_obj) if team_obj else ""
        if path == "/team" and isinstance(team_obj, dict) and team_obj.get("verification_status") == "PENDING":
            page_label = "Pending Verification Desk"
        elif path == "/rules" and request.args.get("from") == "pending":
            page_label = "General Rules (Pending)"
        else:
            page_label = _TRACKED_PAGE_LABELS[path]

        cooldown_sec = 180 if path == "/team" else 45
        now_ts = time.time()
        cache_key = (visitor_token, path, int(team_id) if team_id else 0)
        with _VISIT_CACHE_LOCK:
            last_ts = _RECENT_VISIT_CACHE.get(cache_key)
            if last_ts is not None and (now_ts - last_ts) < cooldown_sec:
                if needs_cookie:
                    response.set_cookie(
                        "eyis_vid",
                        visitor_token,
                        max_age=60 * 60 * 24 * 30,
                        httponly=True,
                        samesite="Lax",
                    )
                return response
            if len(_RECENT_VISIT_CACHE) > 2500:
                cutoff = now_ts - 300
                stale = [k for k, v in _RECENT_VISIT_CACHE.items() if v < cutoff]
                for k in stale:
                    _RECENT_VISIT_CACHE.pop(k, None)
            _RECENT_VISIT_CACHE[cache_key] = now_ts

        if needs_cookie:
            response.set_cookie(
                "eyis_vid",
                visitor_token,
                max_age=60 * 60 * 24 * 30,
                httponly=True,
                samesite="Lax",
            )

        ip_address = _extract_client_ip()
        header_loc = _extract_header_geo_location()
        visitor_location, geo_cached = _get_cached_ip_location(ip_address)
        if not visitor_location and header_loc:
            visitor_location = header_loc
            clean_ip, is_local = _normalize_ip_for_geo(ip_address)
            if clean_ip and not is_local:
                _cache_ip_location(clean_ip, header_loc, 43200)
                geo_cached = True
        referrer = (request.referrer or "")[:300]
        utc_now = datetime.now(timezone.utc).replace(tzinfo=None)

        conn_v = None
        try:
            conn_v = get_connection(autocommit=True)
            with conn_v.cursor() as cur_v:
                cur_v.execute(
                    """
                    INSERT INTO page_visits (
                      visitor_token, page_path, page_label, ip_address, visitor_location,
                      device_type, browser_os, user_agent, referrer,
                      team_id, visitor_identity, visited_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        visitor_token,
                        path[:255],
                        page_label[:120],
                        ip_address,
                        visitor_location[:200],
                        device_type[:32],
                        (browser_os or "")[:120],
                        ua_raw,
                        referrer,
                        int(team_id) if team_id else None,
                        visitor_identity,
                        utc_now,
                    ),
                )
        finally:
            if conn_v is not None:
                conn_v.close()
        if not visitor_location and not geo_cached and ip_address:
            _schedule_visitor_location_lookup(ip_address)
    except Exception as exc:
        app.logger.debug("Page visit tracking skipped: %s", exc)
    return response

NAME_REGEX = re.compile(r"^[A-Za-z ]+$")
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ORDINAL_DATE_RE = re.compile(r"\b(\d+)(st|nd|rd|th)\b", re.IGNORECASE)
LOGO_PATH = os.path.join(app.root_path, "static", "images", "college_logo.png")


@app.template_filter("ordinal_sup")
def ordinal_sup_filter(value):
    escaped = str(html_escape(value or ""))
    return Markup(ORDINAL_DATE_RE.sub(r"\1<sup>\2</sup>", escaped))


def _allowed_file(filename, allowed_set):
    if not filename or "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in allowed_set


def _exceeds_max_file_size(file_storage, max_bytes=Config.MAX_SINGLE_FILE_BYTES):
    """Returns True when an uploaded FileStorage stream exceeds max_bytes."""
    if not file_storage or not file_storage.stream:
        return False
    stream = file_storage.stream
    pos = stream.tell()
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(pos)
    return size > max_bytes


def _normalize_name(raw_name):
    cleaned = " ".join((raw_name or "").strip().split())
    return cleaned


def _validate_participant_name(name):
    if not name or len(name) < 2 or len(name) > 100:
        return False
    return bool(NAME_REGEX.match(name))


def _safe_admin_next_url(raw_next):
    val = (raw_next or "").strip()
    if val.startswith("/admin") and not val.startswith("//"):
        return val
    return ""


def _get_public_base_url():
    configured = (os.getenv("APP_BASE_URL") or "").strip().rstrip("/")
    if configured:
        return configured
    proto = (request.headers.get("X-Forwarded-Proto") or request.scheme or "http").split(",")[0].strip()
    host = (request.headers.get("X-Forwarded-Host") or request.host or "").split(",")[0].strip()
    if host:
        return f"{proto}://{host}"
    return request.url_root.rstrip("/")


def _parse_valid_email_list(raw_value, field_label="Email"):
    """Parses comma/semicolon-separated emails, validates each with EMAIL_REGEX, and returns (normalized_str, emails_list, err_msg)."""
    raw = str(raw_value or "").strip()
    if not raw:
        return "", [], None
    emails = []
    seen = set()
    for part in raw.replace(";", ",").split(","):
        addr = part.strip().lower()
        if not addr:
            continue
        if not EMAIL_REGEX.match(addr):
            return "", [], f"Invalid {field_label} address: '{part.strip()}'."
        if addr not in seen:
            seen.add(addr)
            emails.append(addr)
    return ", ".join(emails), emails, None


def _get_admin_notification_emails(settings):
    """Collects all valid configured admin verification alert recipient emails (primary + secondary)."""
    recipients = []
    seen = set()
    for key in ("admin_notification_email", "admin_notification_email_2"):
        _, parsed, err = _parse_valid_email_list(settings.get(key) or "")
        if err:
            continue
        for addr in parsed:
            if addr not in seen:
                seen.add(addr)
                recipients.append(addr)
    return recipients


def _send_admin_verification_email_async(
    settings_snapshot,
    college_name,
    department_name,
    participants,
    submitted_at_str,
    admin_verify_url,
    receipt_path=None,
    receipt_original_name=None,
):
    recipients = _get_admin_notification_emails(settings_snapshot)
    if not recipients:
        return

    def _worker():
        try:
            send_admin_verification_request_email(
                recipient_email=recipients,
                settings=settings_snapshot,
                college_name=college_name,
                department_name=department_name,
                participants=participants,
                submitted_at_str=submitted_at_str,
                admin_verify_url=admin_verify_url,
                receipt_path=receipt_path,
                receipt_original_name=receipt_original_name,
            )
        except Exception as exc:
            app.logger.warning("Failed to send admin verification notification email: %s", exc)

    t = threading.Thread(target=_worker, name="AdminVerifyAlertMailThread", daemon=True)
    t.start()


def _fetch_participants_by_team_ids(cur, team_ids):
    if not team_ids:
        return {}
    placeholders = ", ".join(["%s"] * len(team_ids))
    cur.execute(
        f"""
        SELECT er.team_id, er.participant_name, e.name AS event_name
        FROM event_registrations er
        JOIN events e ON e.id = er.event_id
        WHERE er.team_id IN ({placeholders})
        ORDER BY e.display_order ASC, er.slot_index ASC
        """,
        tuple(team_ids),
    )
    grouped = {}
    for row in cur.fetchall():
        grouped.setdefault(row["team_id"], []).append(
            {"participant_name": row["participant_name"], "event_name": row["event_name"]}
        )
    return grouped


def _send_admin_approval_email_async(
    settings_snapshot,
    approved_teams_data,
    approved_at_str,
    admin_panel_url,
    approved_by="Admin",
):
    recipients = _get_admin_notification_emails(settings_snapshot)
    if not recipients or not approved_teams_data:
        return

    def _worker():
        try:
            send_admin_approval_notification_email(
                recipient_email=recipients,
                settings=settings_snapshot,
                approved_teams=approved_teams_data,
                approved_at_str=approved_at_str,
                admin_panel_url=admin_panel_url,
                approved_by=approved_by,
            )
        except Exception as exc:
            app.logger.warning("Failed to send admin approval notification email: %s", exc)

    t = threading.Thread(target=_worker, name="AdminApprovalMailThread", daemon=True)
    t.start()


def _send_admin_team_action_email_async(
    settings_snapshot,
    subject_title,
    header_title,
    header_color,
    action_by,
    action_at_str,
    detail_rows,
    participants=None,
    teams_summary=None,
    admin_panel_url="",
    button_label="Open Admin Panel",
):
    recipients = _get_admin_notification_emails(settings_snapshot)
    if not recipients:
        return

    def _worker():
        try:
            send_admin_team_action_email(
                recipient_email=recipients,
                settings=settings_snapshot,
                subject_title=subject_title,
                header_title=header_title,
                header_color=header_color,
                action_by=action_by,
                action_at_str=action_at_str,
                detail_rows=detail_rows,
                participants=participants,
                teams_summary=teams_summary,
                admin_panel_url=admin_panel_url,
                button_label=button_label,
            )
        except Exception as exc:
            app.logger.warning("Failed to send admin team action notification email: %s", exc)

    t = threading.Thread(target=_worker, name="AdminTeamActionMailThread", daemon=True)
    t.start()


IST_TZ = timezone(timedelta(hours=5, minutes=30))


def _format_ist_now():
    return datetime.now(IST_TZ).strftime("%d %b %Y, %I:%M %p IST")


def _get_owner_device_token():
    configured = (getattr(Config, "OWNER_DEVICE_TOKEN", "") or "").strip()
    if configured:
        return configured
    raw = f"{Config.SECRET_KEY}:{Config.ADMIN_SECRET_CODE}:owner-device".encode("utf-8")
    return hmac.new(Config.SECRET_KEY.encode("utf-8"), raw, "sha256").hexdigest()[:24]


def _expected_owner_device_cookie_value():
    msg = f"owner-device:{Config.OWNER_ADMIN_NAME}".encode("utf-8")
    return hmac.new(Config.SECRET_KEY.encode("utf-8"), msg, "sha256").hexdigest()


def _is_owner_device_request():
    cookie_val = (request.cookies.get("eyis_owner_device") or "").strip()
    if not cookie_val:
        return False
    return hmac.compare_digest(cookie_val, _expected_owner_device_cookie_value())


def _get_admin_actor():
    admin_session_id = (session.get("admin_session_id") or "").strip()
    admin_id = (session.get("admin_id") or "").strip()
    if _is_admin_authenticated():
        if not admin_session_id:
            admin_session_id = uuid.uuid4().hex
            session["admin_session_id"] = admin_session_id
        if _is_owner_device_request():
            if admin_id != Config.OWNER_ADMIN_NAME:
                admin_id = Config.OWNER_ADMIN_NAME
                session["admin_id"] = admin_id
        elif not admin_id:
            admin_id = f"ADM-{admin_session_id[:6].upper()}"
            session["admin_id"] = admin_id
    return admin_id or "Admin", admin_session_id


def _log_admin_audit_tx(
    cur,
    category,
    action,
    title,
    details="",
    target_label="",
    admin_name=None,
    admin_session_id=None,
):
    actor_name, actor_sid = _get_admin_actor()
    final_name = (admin_name or actor_name or "Admin").strip()[:100]
    final_sid = (admin_session_id if admin_session_id is not None else actor_sid)[:64]
    cat = (category or "general").strip().lower()[:32]
    act = (action or "UPDATED").strip().upper()[:64]
    ttl = (title or "Admin Update").strip()[:200]
    det = (details or "").strip() or None
    tgt = (target_label or "").strip()[:255] or None
    utc_now = datetime.now(timezone.utc).replace(tzinfo=None)
    cur.execute(
        """
        INSERT INTO admin_audit_logs (
          admin_name, admin_session_id, category, action, title, details, target_label, created_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (final_name, final_sid, cat, act, ttl, det, tgt, utc_now),
    )


def _record_admin_audit(category, action, title, details="", target_label=""):
    conn = None
    try:
        conn = get_connection(autocommit=True)
        with conn.cursor() as cur:
            _log_admin_audit_tx(
                cur,
                category=category,
                action=action,
                title=title,
                details=details,
                target_label=target_label,
            )
    except Exception as exc:
        app.logger.warning("Failed to record admin audit log (%s): %s", action, exc)
    finally:
        if conn is not None:
            conn.close()


def _normalize_admin_actor_id(admin_name, admin_session_id=""):
    raw_name = (admin_name or "").strip()
    raw_sid = (admin_session_id or "").strip()
    if raw_name.lower() == Config.OWNER_ADMIN_NAME.lower():
        return Config.OWNER_ADMIN_NAME
    if raw_name.upper().startswith("ADM-"):
        return raw_name.upper()
    if raw_name and raw_name.lower() not in ("vishnu", "admin"):
        return raw_name
    if raw_sid:
        return f"ADM-{raw_sid[:6].upper()}"
    return "Admin"


def _format_audit_log_row(row):
    raw_dt = row.get("created_at")
    if isinstance(raw_dt, datetime):
        utc_dt = raw_dt.replace(tzinfo=timezone.utc) if raw_dt.tzinfo is None else raw_dt.astimezone(timezone.utc)
        ist_dt = utc_dt.astimezone(IST_TZ)
        created_at_ist = ist_dt.strftime("%d %b %Y, %I:%M:%S %p IST")
        created_at_iso = utc_dt.isoformat()
    else:
        created_at_ist = str(raw_dt or "")
        created_at_iso = ""
    display_id = _normalize_admin_actor_id(row.get("admin_name"), row.get("admin_session_id"))
    return {
        "id": int(row["id"]),
        "admin_id": display_id,
        "admin_name": display_id,
        "category": row.get("category") or "general",
        "action": row.get("action") or "",
        "title": row.get("title") or "",
        "details": row.get("details") or "",
        "target_label": row.get("target_label") or "",
        "created_at_ist": created_at_ist,
        "created_at_iso": created_at_iso,
    }


def _is_admin_authenticated():
    return bool(
        session.get("is_admin")
        and session.get("admin_secret_ok")
        and session.get("admin_id")
        and session.get("admin_session_id")
    )


def _is_owner_admin():
    if not _is_admin_authenticated():
        return False
    actor_name, _ = _get_admin_actor()
    return _is_owner_device_request() or (actor_name or "").strip().lower() == Config.OWNER_ADMIN_NAME.lower()


def _is_other_admin_logins_restricted(settings=None):
    return str((settings or {}).get("restrict_other_admin_logins", "false")).strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _clear_admin_session_cookies():
    session.pop("is_admin", None)
    session.pop("admin_secret_ok", None)
    session.pop("admin_pending_secret", None)
    session.pop("admin_name", None)
    session.pop("admin_id", None)
    session.pop("admin_session_id", None)


def _get_admin_client_metadata():
    ua_raw = (request.headers.get("User-Agent") or "")[:500]
    device_type, browser_os = _parse_user_agent(ua_raw)
    return {
        "ip_address": _extract_client_ip(),
        "device_type": (device_type or "Desktop")[:32],
        "browser_os": (browser_os or "Browser")[:120],
        "user_agent": ua_raw,
    }


def _register_admin_session(session_id, admin_id, is_owner):
    sid = (session_id or "").strip()[:64]
    if not sid:
        return
    meta = _get_admin_client_metadata()
    utc_now = datetime.now(timezone.utc).replace(tzinfo=None)
    conn = None
    try:
        conn = get_connection(autocommit=True)
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO admin_sessions (
                  session_id, admin_id, is_owner, status, is_restricted,
                  ip_address, device_type, browser_os, user_agent,
                  logged_in_at, last_seen_at
                ) VALUES (%s, %s, %s, 'ACTIVE', 0, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                  admin_id = VALUES(admin_id),
                  is_owner = VALUES(is_owner),
                  ip_address = VALUES(ip_address),
                  device_type = VALUES(device_type),
                  browser_os = VALUES(browser_os),
                  user_agent = VALUES(user_agent),
                  last_seen_at = VALUES(last_seen_at)
                """,
                (
                    sid,
                    (admin_id or "Admin").strip()[:100],
                    1 if is_owner else 0,
                    meta["ip_address"],
                    meta["device_type"],
                    meta["browser_os"],
                    meta["user_agent"],
                    utc_now,
                    utc_now,
                ),
            )
    except Exception as exc:
        app.logger.warning("Could not register admin session: %s", exc)
    finally:
        if conn is not None:
            conn.close()


def _sync_and_verify_admin_session():
    """Verifies current admin session is not restricted/logged out and refreshes last_seen_at."""
    sid = (session.get("admin_session_id") or "").strip()[:64]
    actor_name, _ = _get_admin_actor()
    is_owner = _is_owner_device_request() or (actor_name or "").strip().lower() == Config.OWNER_ADMIN_NAME.lower()
    if not sid:
        return False, "Admin session expired. Please sign in again."

    utc_now = datetime.now(timezone.utc).replace(tzinfo=None)
    conn = None
    try:
        conn = get_connection(autocommit=True)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT setting_value FROM settings WHERE setting_key = 'restrict_other_admin_logins' LIMIT 1"
            )
            lock_row = cur.fetchone()
            lock_enabled = (
                str(lock_row.get("setting_value") if lock_row else "false").strip().lower()
                in ("1", "true", "yes", "on")
            )

            cur.execute(
                """
                SELECT id, admin_id, is_owner, status, is_restricted, restricted_reason, last_seen_at
                FROM admin_sessions
                WHERE session_id = %s
                LIMIT 1
                """,
                (sid,),
            )
            row = cur.fetchone()

            if not row:
                if not is_owner and lock_enabled:
                    return False, f"Admin access is currently restricted by Admin: {Config.OWNER_ADMIN_NAME}."
                meta = _get_admin_client_metadata()
                cur.execute(
                    """
                    INSERT INTO admin_sessions (
                      session_id, admin_id, is_owner, status, is_restricted,
                      ip_address, device_type, browser_os, user_agent,
                      logged_in_at, last_seen_at
                    ) VALUES (%s, %s, %s, 'ACTIVE', 0, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        sid,
                        (actor_name or "Admin").strip()[:100],
                        1 if is_owner else 0,
                        meta["ip_address"],
                        meta["device_type"],
                        meta["browser_os"],
                        meta["user_agent"],
                        utc_now,
                        utc_now,
                    ),
                )
                return True, None

            raw_status = (row.get("status") or "ACTIVE").strip().upper()
            if int(row.get("is_restricted") or 0) == 1 or raw_status == "RESTRICTED":
                reason = (row.get("restricted_reason") or "").strip() or (
                    f"Your admin session has been restricted by Admin: {Config.OWNER_ADMIN_NAME}."
                )
                return False, reason

            if raw_status == "LOGGED_OUT":
                return False, "Your admin session has ended. Please sign in again."

            if not is_owner and lock_enabled:
                return False, f"Other admin access is currently restricted by Admin: {Config.OWNER_ADMIN_NAME}."

            if not is_owner:
                db_admin_id = (row.get("admin_id") or "").strip()
                if db_admin_id and db_admin_id != actor_name:
                    actor_name = db_admin_id
                    session["admin_id"] = db_admin_id

            last_seen = row.get("last_seen_at")
            needs_heartbeat = True
            if isinstance(last_seen, datetime):
                last_utc = (
                    last_seen.replace(tzinfo=timezone.utc)
                    if last_seen.tzinfo is None
                    else last_seen.astimezone(timezone.utc)
                )
                now_aware = utc_now.replace(tzinfo=timezone.utc)
                if (now_aware - last_utc).total_seconds() < 8 and row.get("admin_id") == actor_name and bool(row.get("is_owner")) == bool(is_owner):
                    needs_heartbeat = False

            if needs_heartbeat:
                meta = _get_admin_client_metadata()
                cur.execute(
                    """
                    UPDATE admin_sessions
                    SET last_seen_at = %s,
                        admin_id = %s,
                        is_owner = %s,
                        ip_address = %s,
                        device_type = %s,
                        browser_os = %s
                    WHERE id = %s
                    """,
                    (
                        utc_now,
                        (actor_name or "Admin").strip()[:100],
                        1 if is_owner else 0,
                        meta["ip_address"],
                        meta["device_type"],
                        meta["browser_os"],
                        row["id"],
                    ),
                )
        return True, None
    except Exception as exc:
        app.logger.warning("Admin session verification skipped: %s", exc)
        return True, None
    finally:
        if conn is not None:
            conn.close()


def _can_view_visitors():
    """Only the owner admin (Sundar) is permitted to view and manage site visitor logs."""
    return _is_owner_admin()


def _is_admin_json_request():
    return (
        request.path.startswith("/admin/api")
        or request.path.startswith("/admin/certificates/prepare-zip")
        or request.path.startswith("/admin/certificates/zip-status/")
    )


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not _is_admin_authenticated():
            if _is_admin_json_request():
                return jsonify({"success": False, "error": "Admin authentication required."}), 401
            next_target = _safe_admin_next_url(request.full_path.rstrip("?"))
            if next_target and next_target != "/admin":
                return redirect(url_for("admin_login", next=next_target))
            return redirect(url_for("admin_login"))

        allowed, deny_reason = _sync_and_verify_admin_session()
        if not allowed:
            _clear_admin_session_cookies()
            if _is_admin_json_request():
                return jsonify({"success": False, "restricted": True, "error": deny_reason}), 403
            flash(deny_reason or "Your admin session has been restricted.", "error")
            return redirect(url_for("admin_login", restricted=1))
        return fn(*args, **kwargs)

    return wrapper


def team_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("team_id"):
            return redirect(url_for("team_login"))
        return fn(*args, **kwargs)

    return wrapper


def _department_sort_key(dept_name):
    """Prioritize B.Sc. Information Technology, BCA, then B.Sc. Computer Science."""
    s = re.sub(r"[^a-z0-9]+", " ", (dept_name or "").lower()).strip()
    if "information technology" in s or "bsc it" in s or "b sc it" in s:
        return (0, s)
    if "bca" in s or "computer applications" in s:
        return (1, s)
    if "computer science" in s or "bsc cs" in s or "b sc cs" in s:
        return (2, s)
    return (3, s)


def _fetch_all_events(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM events ORDER BY display_order ASC, id ASC")
        return cur.fetchall()


def _fetch_team_full(conn, team_id):
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM teams WHERE id = %s", (team_id,))
        team = cur.fetchone()
        if not team:
            return None, []
        cur.execute(
            """
            SELECT er.*, e.name AS event_name, e.slug AS event_slug, e.display_order, e.requires_ppt
            FROM event_registrations er
            JOIN events e ON e.id = er.event_id
            WHERE er.team_id = %s
            ORDER BY e.display_order ASC, er.slot_index ASC
            """,
            (team_id,),
        )
        regs = cur.fetchall()
        return team, regs


def _group_registrations_by_event(regs):
    grouped = {}
    ordered = []
    for r in regs:
        eid = r["event_id"]
        if eid not in grouped:
            entry = {
                "event_id": eid,
                "event_name": r["event_name"],
                "participants": [],
            }
            grouped[eid] = entry
            ordered.append(entry)
        grouped[eid]["participants"].append(r["participant_name"])
    return ordered


def _build_ppt_disk_filename(lot_number, college_name, orig_filename, team_id=None):
    orig = secure_filename(orig_filename or "") or "presentation.pptx"
    ext = orig.rsplit(".", 1)[1].lower() if "." in orig else "pptx"
    if ext not in Config.ALLOWED_PPT_EXTENSIONS:
        ext = "pptx"
    college_part = _safe_zip_part(college_name)
    if lot_number is not None:
        return f"Lot_{lot_number}_{college_part}.{ext}"
    prefix = f"Pending_Team_{team_id}" if team_id is not None else f"Pending_{uuid.uuid4().hex[:10]}"
    return f"{prefix}_{college_part}.{ext}"


def _save_team_ppt_file(file_storage, lot_number, college_name, team_id=None, old_path=None):
    orig_name = secure_filename(file_storage.filename) or "presentation.pptx"
    target_name = _build_ppt_disk_filename(lot_number, college_name, orig_name, team_id=team_id)
    target_path = os.path.join(Config.PPT_UPLOAD_FOLDER, target_name)
    if old_path and os.path.exists(old_path) and os.path.abspath(old_path) != os.path.abspath(target_path):
        try:
            os.remove(old_path)
        except OSError:
            pass
    file_storage.save(target_path)
    return target_path, orig_name


def _rename_team_ppt_by_lot(cur, team_id, lot_number, college_name, current_ppt_path, current_orig_name):
    if lot_number is None or not current_ppt_path or not os.path.exists(current_ppt_path):
        return current_ppt_path
    orig_ref = current_orig_name or os.path.basename(current_ppt_path)
    target_name = _build_ppt_disk_filename(lot_number, college_name, orig_ref, team_id=team_id)
    target_path = os.path.join(Config.PPT_UPLOAD_FOLDER, target_name)
    if os.path.abspath(current_ppt_path) != os.path.abspath(target_path):
        os.replace(current_ppt_path, target_path)
        cur.execute("UPDATE teams SET ppt_path = %s WHERE id = %s", (target_path, team_id))
        return target_path
    return current_ppt_path


def _parse_lot_filter_params(from_lot_raw, lots_raw):
    from_lot = None
    if from_lot_raw and from_lot_raw.strip().isdigit():
        val = int(from_lot_raw.strip())
        if val >= 1:
            from_lot = val

    lot_list = []
    if lots_raw and lots_raw.strip():
        seen = set()
        for part in lots_raw.split(","):
            token = part.strip()
            if not token:
                continue
            if "-" in token:
                pieces = token.split("-", 1)
                if pieces[0].strip().isdigit() and pieces[1].strip().isdigit():
                    a, b = int(pieces[0].strip()), int(pieces[1].strip())
                    lo, hi = min(a, b), max(a, b)
                    if (hi - lo) <= 500:
                        for n in range(lo, hi + 1):
                            if n >= 1 and n not in seen:
                                seen.add(n)
                                lot_list.append(n)
            elif token.isdigit():
                n = int(token)
                if n >= 1 and n not in seen:
                    seen.add(n)
                    lot_list.append(n)
    return from_lot, lot_list


def _get_event_title(settings=None):
    val = ((settings or {}).get("event_title") or "").strip()
    return val or "EYIS-2k'27"


def _is_event_started(settings=None):
    return str((settings or {}).get("event_started", "false")).strip().lower() == "true"


def _is_eyis_ended(settings=None):
    return str((settings or {}).get("eyis_ended", "false")).strip().lower() == "true"


def _is_show_results_enabled(settings=None):
    return str((settings or {}).get("show_results", "false")).strip().lower() == "true"


def _is_team_login_disabled(settings=None):
    return str((settings or {}).get("team_login_disabled", "false")).strip().lower() == "true"


def _is_coordinator_hidden_in_reports(settings=None):
    return str((settings or {}).get("hide_coordinator_in_reports", "false")).strip().lower() == "true"


def _is_coordinator_hidden_in_team_login(settings=None):
    return str((settings or {}).get("hide_coordinator_in_team_login", "false")).strip().lower() == "true"


def _is_winners_music_enabled(settings=None):
    val = str((settings or {}).get("winners_music_enabled", "true")).strip().lower()
    return val != "false"


def _get_winners_music_volume(settings=None):
    raw = str((settings or {}).get("winners_music_volume", "50")).strip()
    try:
        vol = int(float(raw))
    except ValueError:
        vol = 50
    return max(0, min(100, vol))


def _winners_music_info(settings=None):
    fname = os.path.basename(((settings or {}).get("winners_music_filename") or "").strip())
    if not fname:
        return False, None, 0
    full_path = os.path.join(Config.MUSIC_UPLOAD_FOLDER, fname)
    if os.path.isfile(full_path):
        return True, full_path, int(os.path.getmtime(full_path))
    return False, None, 0


def _get_request_settings():
    if hasattr(g, "_cached_settings"):
        return g._cached_settings
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
    finally:
        conn.close()
    g._cached_settings = settings
    return settings


@app.context_processor
def _inject_global_site_state():
    if request.endpoint == "static":
        return {}
    try:
        settings = _get_request_settings()
    except Exception:
        settings = {}
    return {
        "event_title": _get_event_title(settings),
        "event_started": _is_event_started(settings),
        "eyis_ended": _is_eyis_ended(settings),
        "show_results_enabled": _is_show_results_enabled(settings),
        "team_login_disabled": _is_team_login_disabled(settings),
        "hide_coordinator_in_reports": _is_coordinator_hidden_in_reports(settings),
        "hide_coordinator_in_team_login": _is_coordinator_hidden_in_team_login(settings),
        "event_coordinator_name": (settings.get("event_coordinator_name") or "").strip(),
        "event_coordinator_phone": (settings.get("event_coordinator_phone") or "").strip(),
    }


def _fetch_events_with_winners(conn):
    events = _fetch_all_events(conn)
    events_with_winners = []
    with conn.cursor() as cur:
        for ev in events:
            cur.execute(
                """
                SELECT er.winner_rank, er.participant_name, er.team_id,
                       t.lot_number, t.college_name, t.department_name
                FROM event_registrations er
                JOIN teams t ON t.id = er.team_id
                WHERE er.event_id = %s
                  AND t.verification_status = 'APPROVED'
                  AND er.winner_rank IN (1, 2, 3)
                ORDER BY er.winner_rank ASC, t.lot_number ASC, er.slot_index ASC
                """,
                (ev["id"],),
            )
            rows = cur.fetchall()
            grouped = {}
            ordered = []
            for r in rows:
                key = (r["winner_rank"], r["team_id"])
                if key not in grouped:
                    entry = {
                        "winner_rank": r["winner_rank"],
                        "team_id": r["team_id"],
                        "lot_number": r["lot_number"],
                        "college_name": r["college_name"],
                        "department_name": r["department_name"],
                        "participants": [],
                    }
                    grouped[key] = entry
                    ordered.append(entry)
                grouped[key]["participants"].append(r["participant_name"])
            events_with_winners.append({"event": ev, "winners": ordered})
    return events_with_winners


def _fetch_overall_winners(conn, settings):
    winner_id_raw = (settings.get("overall_winner_team_id") or "").strip()
    runner_id_raw = (settings.get("overall_runner_team_id") or "").strip()
    overall_winner = None
    overall_runner = None
    with conn.cursor() as cur:
        if winner_id_raw.isdigit():
            cur.execute(
                """
                SELECT id, lot_number, college_name, department_name
                FROM teams
                WHERE id = %s AND verification_status = 'APPROVED'
                LIMIT 1
                """,
                (int(winner_id_raw),),
            )
            overall_winner = cur.fetchone()
        if runner_id_raw.isdigit() and runner_id_raw != winner_id_raw:
            cur.execute(
                """
                SELECT id, lot_number, college_name, department_name
                FROM teams
                WHERE id = %s AND verification_status = 'APPROVED'
                LIMIT 1
                """,
                (int(runner_id_raw),),
            )
            overall_runner = cur.fetchone()
    return overall_winner, overall_runner


# ---------------- Public & Team Routes ---------------- #


@app.route("/")
def index():
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        g._cached_settings = settings
        events = _fetch_all_events(conn)
        if _is_eyis_ended(settings):
            show_results = _is_show_results_enabled(settings)
            if show_results:
                events_with_winners = _fetch_events_with_winners(conn)
                overall_winner, overall_runner = _fetch_overall_winners(conn, settings)
                has_music, _, music_ver = _winners_music_info(settings)
                music_active = bool(has_music and _is_winners_music_enabled(settings))
            else:
                events_with_winners = []
                overall_winner = None
                overall_runner = None
                music_ver = 0
                music_active = False
            return render_template(
                "index_ended.html",
                events=events,
                show_results=show_results,
                events_with_winners=events_with_winners,
                overall_winner=overall_winner,
                overall_runner=overall_runner,
                eyis_ended_at=(settings.get("eyis_ended_at") or "").strip(),
                event_date=(settings.get("event_date") or "").strip(),
                feedback_enabled=_is_feedback_enabled(settings),
                logged_in_team=bool(session.get("team_id")),
                winners_music_active=music_active,
                winners_music_version=music_ver,
                winners_music_volume=_get_winners_music_volume(settings),
            )
    finally:
        conn.close()
    return render_template(
        "index.html",
        home_greeting_title=(
            settings.get("home_greeting_title")
            or "We cordially invite you to"
        ),
        home_venue=(settings.get("home_venue") or "Idhayam Rajendran Computer Block"),
        home_display_date=(settings.get("home_display_date") or "07.01.2027"),
        home_display_time=(settings.get("home_display_time") or "9:15 AM"),
        home_invitation_message=(
            settings.get("home_invitation_message")
            or (
                "On this notable occasion we have planned to conduct many technical events, to which, we invite the spirited participation of your students.\n\n"
                "Looking forward to the pleasure of meeting your wards at VHNSNC"
            )
        ),
        events=events,
        logged_in_team=bool(session.get("team_id")),
    )


@app.route("/rules")
def rules_page():
    pending_rules_only = False
    requested_from_pending = request.args.get("from") == "pending"
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        g._cached_settings = settings
        if requested_from_pending and session.get("team_id"):
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT verification_status FROM teams WHERE id = %s",
                    (session["team_id"],),
                )
                team_row = cur.fetchone()
            if team_row and team_row.get("verification_status") == "PENDING":
                pending_rules_only = True
        if _is_eyis_ended(settings) or _is_event_started(settings):
            return render_template(
                "rules.html",
                registration_closed=True,
                closed_due_to_started=bool(_is_event_started(settings) and not _is_eyis_ended(settings)),
                overall_rules="",
                events=[],
                pending_rules_only=pending_rules_only,
            )
        events = _fetch_all_events(conn)
    finally:
        conn.close()
    return render_template(
        "rules.html",
        registration_closed=False,
        overall_rules=settings.get("overall_rules", ""),
        events=events,
        pending_rules_only=pending_rules_only,
    )


def _payment_qr_info():
    if os.path.exists(Config.PAYMENT_QR_PATH):
        return True, int(os.path.getmtime(Config.PAYMENT_QR_PATH))
    return False, 0


def _signature_paths_and_info():
    has_hod = os.path.exists(Config.HOD_SIGNATURE_PATH)
    has_principal = os.path.exists(Config.PRINCIPAL_SIGNATURE_PATH)
    return {
        "has_hod_sig": has_hod,
        "hod_sig_version": int(os.path.getmtime(Config.HOD_SIGNATURE_PATH)) if has_hod else 0,
        "has_principal_sig": has_principal,
        "principal_sig_version": int(os.path.getmtime(Config.PRINCIPAL_SIGNATURE_PATH)) if has_principal else 0,
        "hod_sig_path": Config.HOD_SIGNATURE_PATH if has_hod else None,
        "principal_sig_path": Config.PRINCIPAL_SIGNATURE_PATH if has_principal else None,
    }


@app.route("/payment-qr.png")
def serve_payment_qr():
    if not os.path.exists(Config.PAYMENT_QR_PATH):
        return "Payment QR code not configured.", 404
    try:
        mtime = int(os.path.getmtime(Config.PAYMENT_QR_PATH))
    except OSError:
        mtime = None
    data = _QR_BYTES_CACHE["data"] if (mtime is not None and _QR_BYTES_CACHE["mtime"] == mtime) else None
    if data is None:
        with open(Config.PAYMENT_QR_PATH, "rb") as qf:
            data = qf.read()
        _QR_BYTES_CACHE["mtime"] = mtime
        _QR_BYTES_CACHE["data"] = data
    resp = send_file(io.BytesIO(data), mimetype="image/png", as_attachment=False)
    if request.args.get("v"):
        resp.headers["Cache-Control"] = "public, max-age=86400"
    else:
        resp.headers["Cache-Control"] = "no-store, max-age=0"
    return resp


@app.route("/winners-music")
def serve_winners_music():
    """Serves uploaded background music strictly for the Winners Page (or Admin preview)."""
    settings = _get_request_settings()
    if not _is_admin_authenticated():
        if not _is_eyis_ended(settings) or not _is_show_results_enabled(settings) or not _is_winners_music_enabled(settings):
            return "Winners background music is unavailable.", 404
    has_music, music_path, _ = _winners_music_info(settings)
    if not has_music or not music_path:
        return "Winners background music not uploaded.", 404
    guessed_type, _ = mimetypes.guess_type(music_path)
    if not guessed_type:
        ext = music_path.rsplit(".", 1)[-1].lower() if "." in music_path else ""
        ext_map = {
            "mp3": "audio/mpeg",
            "wav": "audio/wav",
            "ogg": "audio/ogg",
            "m4a": "audio/mp4",
            "aac": "audio/aac",
            "webm": "audio/webm",
        }
        guessed_type = ext_map.get(ext, "application/octet-stream")
    resp = send_file(music_path, mimetype=guessed_type, as_attachment=False, conditional=True)
    resp.headers["Cache-Control"] = "no-store, max-age=0"
    return resp


def _resolve_payment_upi(settings):
    upi_id = (settings.get("payment_upi_id") or "").strip()
    if not upi_id:
        upi_id = extract_upi_id(settings.get("payment_instructions", ""), default="")
    payee_name = (settings.get("payment_payee_name") or "").strip() or "VHNSN College (IT Dept)"
    upi_mc = (settings.get("payment_upi_mc") or "").strip()
    return upi_id, payee_name, upi_mc


@app.route("/demo-payment-screenshot.png")
def serve_demo_payment_screenshot():
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
    finally:
        conn.close()
    upi_id, payee_name, _ = _resolve_payment_upi(settings)
    if not upi_id:
        upi_id = "vhnsnit.eyis27@okaxis"
    has_qr = os.path.exists(Config.PAYMENT_QR_PATH)
    qr_path = Config.PAYMENT_QR_PATH if has_qr else None
    qr_mtime = int(os.path.getmtime(qr_path)) if has_qr else 0
    cache_key = (upi_id, payee_name, Config.FEE_PER_PARTICIPANT, qr_mtime)

    data = _DEMO_SS_CACHE["data"] if _DEMO_SS_CACHE["key"] == cache_key else None
    if data is None:
        buf = generate_demo_payment_screenshot(
            upi_id=upi_id,
            amount=Config.FEE_PER_PARTICIPANT,
            qr_path=qr_path,
            payee_name=payee_name,
        )
        data = buf.getvalue()
        _DEMO_SS_CACHE["key"] = cache_key
        _DEMO_SS_CACHE["data"] = data

    resp = send_file(io.BytesIO(data), mimetype="image/png", as_attachment=False)
    if request.args.get("v") is not None:
        resp.headers["Cache-Control"] = "public, max-age=3600"
    else:
        resp.headers["Cache-Control"] = "no-store, max-age=0"
    return resp


@app.route("/register")
def register_page():
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        g._cached_settings = settings
        if _is_eyis_ended(settings) or _is_event_started(settings):
            return render_template(
                "register.html",
                registration_closed=True,
                closed_due_to_started=bool(_is_event_started(settings) and not _is_eyis_ended(settings)),
                colleges=[],
                events=[],
                fee_per_participant=Config.FEE_PER_PARTICIPANT,
                payment_instructions="",
                has_payment_qr=False,
                qr_version=0,
                payment_upi_id="",
                payment_payee_name="",
                payment_upi_mc="",
            )
        with conn.cursor() as cur:
            cur.execute("SELECT c.id, c.name FROM colleges c ORDER BY c.name ASC")
            colleges = cur.fetchall()
        events = _fetch_all_events(conn)
    finally:
        conn.close()
    has_qr, qr_ver = _payment_qr_info()
    payment_upi_id, payment_payee_name, payment_upi_mc = _resolve_payment_upi(settings)
    return render_template(
        "register.html",
        registration_closed=False,
        colleges=colleges,
        events=events,
        fee_per_participant=Config.FEE_PER_PARTICIPANT,
        payment_instructions=settings.get("payment_instructions", ""),
        has_payment_qr=has_qr,
        qr_version=qr_ver,
        payment_upi_id=payment_upi_id,
        payment_payee_name=payment_payee_name,
        payment_upi_mc=payment_upi_mc,
    )


@app.route("/api/departments/<int:college_id>")
def api_departments_by_college(college_id):
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT d.id, d.name
                FROM departments d
                JOIN colleges c ON c.id = d.college_id
                WHERE d.college_id = %s
                  AND NOT EXISTS (
                      SELECT 1
                      FROM teams t
                      WHERE t.verification_status = 'APPROVED'
                        AND (
                            (t.college_id = d.college_id AND t.department_id = d.id)
                            OR (
                                LOWER(TRIM(t.college_name)) = LOWER(TRIM(c.name))
                                AND LOWER(TRIM(t.department_name)) = LOWER(TRIM(d.name))
                            )
                        )
                  )
                ORDER BY d.name ASC
                """,
                (college_id,),
            )
            depts = cur.fetchall()
            depts.sort(key=lambda d: _department_sort_key(d["name"]))
        return jsonify({"success": True, "departments": depts})
    finally:
        conn.close()


@app.route("/api/check-team")
def api_check_team_availability():
    college_name = _normalize_name(request.args.get("college_name"))
    department_name = _normalize_name(request.args.get("department_name"))
    if not college_name or not department_name:
        return jsonify({"exists": False})
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id FROM teams
                WHERE verification_status = 'APPROVED'
                  AND LOWER(TRIM(college_name)) = %s
                  AND LOWER(TRIM(department_name)) = %s
                LIMIT 1
                """,
                (college_name.lower(), department_name.lower()),
            )
            exists = cur.fetchone() is not None
        return jsonify({"exists": exists})
    finally:
        conn.close()


@app.route("/api/check-email")
def api_check_email():
    email = (request.args.get("email") or "").strip().lower()
    if not email or not EMAIL_REGEX.match(email):
        return jsonify({"valid": False, "exists": False})
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM teams WHERE LOWER(leader_email) = %s", (email,))
            exists = cur.fetchone() is not None
        return jsonify({"valid": True, "exists": exists})
    finally:
        conn.close()


@app.route("/api/register", methods=["POST"])
def api_register_team():
    settings_check = _get_request_settings()
    if _is_eyis_ended(settings_check):
        return jsonify(
            {
                "success": False,
                "error": f"Registrations are closed because {_get_event_title(settings_check)} has ended.",
            }
        ), 403
    if _is_event_started(settings_check):
        return jsonify(
            {
                "success": False,
                "error": f"Registrations are closed because {_get_event_title(settings_check)} has started.",
            }
        ), 403

    college_id_raw = request.form.get("college_id", "").strip()
    department_id_raw = request.form.get("department_id", "").strip()
    other_college_name = _normalize_name(request.form.get("other_college_name"))
    other_department_name = _normalize_name(request.form.get("other_department_name"))
    leader_email = (request.form.get("leader_email") or "").strip().lower()
    events_raw = request.form.get("events_json", "{}")

    is_other_college = college_id_raw == "other"
    is_other_dept = (not is_other_college) and (department_id_raw == "other")
    if is_other_college:
        if not other_college_name or len(other_college_name) < 3 or len(other_college_name) > 255:
            return jsonify({"success": False, "error": "Please enter a valid College Name (3–255 characters)."}), 400
        if not other_department_name or len(other_department_name) < 2 or len(other_department_name) > 255:
            return jsonify({"success": False, "error": "Please enter a valid Department Name (2–255 characters)."}), 400
    elif is_other_dept:
        if not college_id_raw.isdigit():
            return jsonify({"success": False, "error": "Please select a valid College."}), 400
        if not other_department_name or len(other_department_name) < 2 or len(other_department_name) > 255:
            return jsonify({"success": False, "error": "Please enter a valid Department Name (2–255 characters)."}), 400
        college_id = int(college_id_raw)
    else:
        if not college_id_raw.isdigit() or not department_id_raw.isdigit():
            return jsonify({"success": False, "error": "Please select both College and Department."}), 400
        college_id = int(college_id_raw)
        department_id = int(department_id_raw)

    if not leader_email or not EMAIL_REGEX.match(leader_email):
        return jsonify({"success": False, "error": "Please enter a valid Coordinator / Team Leader email address."}), 400

    try:
        events_payload = json.loads(events_raw)
        if not isinstance(events_payload, dict):
            raise ValueError()
    except ValueError:
        return jsonify({"success": False, "error": "Invalid event selection data."}), 400

    receipt_file = request.files.get("payment_receipt")
    if not receipt_file or not receipt_file.filename:
        return jsonify({"success": False, "error": "Payment receipt upload is required."}), 400
    if not _allowed_file(receipt_file.filename, Config.ALLOWED_RECEIPT_EXTENSIONS):
        return jsonify(
            {"success": False, "error": "Payment receipt must be a PNG, JPG, JPEG, or PDF file."}
        ), 400
    if _exceeds_max_file_size(receipt_file):
        return jsonify(
            {"success": False, "error": "Payment receipt file must be 15 MB or less."}
        ), 400

    ppt_file = request.files.get("paper_ppt")

    conn = get_connection(autocommit=False)
    saved_paths = []
    try:
        with conn.cursor() as cur:
            if is_other_college:
                college = {"id": None, "name": other_college_name}
                department = {"id": None, "name": other_department_name}
            elif is_other_dept:
                cur.execute("SELECT id, name FROM colleges WHERE id = %s", (college_id,))
                college = cur.fetchone()
                if not college:
                    conn.rollback()
                    return jsonify({"success": False, "error": "Selected college does not exist."}), 400
                department = {"id": None, "name": other_department_name}
            else:
                # Verify college & department belong together
                cur.execute("SELECT id, name FROM colleges WHERE id = %s", (college_id,))
                college = cur.fetchone()
                if not college:
                    conn.rollback()
                    return jsonify({"success": False, "error": "Selected college does not exist."}), 400

                cur.execute(
                    "SELECT id, name FROM departments WHERE id = %s AND college_id = %s",
                    (department_id, college_id),
                )
                department = cur.fetchone()
                if not department:
                    conn.rollback()
                    return jsonify(
                        {"success": False, "error": "Selected department does not belong to this college."}
                    ), 400

            # Prevent duplicate registration for an already approved (College, Department) team
            if not is_other_college and not is_other_dept:
                cur.execute(
                    """
                    SELECT id FROM teams
                    WHERE verification_status = 'APPROVED'
                      AND (
                          (college_id = %s AND department_id = %s)
                          OR (LOWER(TRIM(college_name)) = %s AND LOWER(TRIM(department_name)) = %s)
                      )
                    LIMIT 1
                    """,
                    (
                        college["id"],
                        department["id"],
                        college["name"].strip().lower(),
                        department["name"].strip().lower(),
                    ),
                )
            else:
                cur.execute(
                    """
                    SELECT id FROM teams
                    WHERE verification_status = 'APPROVED'
                      AND LOWER(TRIM(college_name)) = %s
                      AND LOWER(TRIM(department_name)) = %s
                    LIMIT 1
                    """,
                    (college["name"].strip().lower(), department["name"].strip().lower()),
                )
            if cur.fetchone():
                conn.rollback()
                return jsonify(
                    {
                        "success": False,
                        "error": f"{college['name']} ({department['name']}) is already registered and approved.",
                    }
                ), 409

            # Enforce one registration per email
            cur.execute("SELECT id FROM teams WHERE LOWER(leader_email) = %s", (leader_email,))
            if cur.fetchone():
                conn.rollback()
                return jsonify(
                    {
                        "success": False,
                        "error": "This Coordinator / Team Leader email has already been registered. Only one registration per email is permitted.",
                    }
                ), 409

            cur.execute("SELECT * FROM events ORDER BY display_order ASC, id ASC")
            all_events = cur.fetchall()
            event_map = {str(ev["id"]): ev for ev in all_events}

            selected_entries = []
            total_participants = 0
            ppt_required = False

            for ev_id_str, names_list in events_payload.items():
                if ev_id_str not in event_map:
                    continue
                ev = event_map[ev_id_str]
                if not isinstance(names_list, list):
                    conn.rollback()
                    return jsonify({"success": False, "error": f"Invalid participants for {ev['name']}."}), 400

                cleaned_names = [_normalize_name(n) for n in names_list if _normalize_name(n)]
                if not cleaned_names:
                    continue

                if len(cleaned_names) != ev["max_participants"]:
                    conn.rollback()
                    return jsonify(
                        {
                            "success": False,
                            "error": f"{ev['name']} requires all {ev['max_participants']} participant name(s).",
                        }
                    ), 400

                for pname in cleaned_names:
                    if not _validate_participant_name(pname):
                        conn.rollback()
                        return jsonify(
                            {
                                "success": False,
                                "error": f"Invalid participant name '{pname}' in {ev['name']}. Only letters and spaces are allowed.",
                            }
                        ), 400

                total_participants += len(cleaned_names)
                if ev["requires_ppt"]:
                    ppt_required = True

                selected_entries.append((ev, cleaned_names))

            if not selected_entries:
                conn.rollback()
                return jsonify(
                    {"success": False, "error": "Please select at least one event and enter participant name(s)."}
                ), 400

            if ppt_file and ppt_file.filename:
                if not _allowed_file(ppt_file.filename, Config.ALLOWED_PPT_EXTENSIONS):
                    conn.rollback()
                    return jsonify(
                        {
                            "success": False,
                            "error": "Paper Presentation file must be in .ppt or .pptx format.",
                        }
                    ), 400
                if _exceeds_max_file_size(ppt_file):
                    conn.rollback()
                    return jsonify(
                        {
                            "success": False,
                            "error": "Paper Presentation file must be 15 MB or less.",
                        }
                    ), 400

            # Save uploaded files
            receipt_orig = secure_filename(receipt_file.filename)
            receipt_disk_name = f"{uuid.uuid4().hex}_{receipt_orig}"
            receipt_disk_path = os.path.join(Config.RECEIPT_UPLOAD_FOLDER, receipt_disk_name)
            receipt_file.save(receipt_disk_path)
            saved_paths.append(receipt_disk_path)

            ppt_disk_path = None
            ppt_orig = None
            if ppt_required and ppt_file and ppt_file.filename:
                ppt_disk_path, ppt_orig = _save_team_ppt_file(
                    ppt_file,
                    lot_number=None,
                    college_name=college["name"],
                    team_id=None,
                )
                saved_paths.append(ppt_disk_path)

            # Do NOT assign lot_number yet; team enters PENDING until Verification Desk approves
            unique_count = total_participants
            total_amount = unique_count * Config.FEE_PER_PARTICIPANT

            cur.execute(
                """
                INSERT INTO teams (
                  lot_number, verification_status, college_id, college_name, department_id, department_name,
                  leader_email, unique_participant_count, total_amount,
                  payment_receipt_path, payment_receipt_original_name,
                  ppt_path, ppt_original_name
                ) VALUES (NULL, 'PENDING', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    college["id"],
                    college["name"],
                    department["id"],
                    department["name"],
                    leader_email,
                    unique_count,
                    total_amount,
                    receipt_disk_path,
                    receipt_orig,
                    ppt_disk_path,
                    ppt_orig,
                ),
            )
            team_id = cur.lastrowid

            for ev, names in selected_entries:
                for idx, pname in enumerate(names, start=1):
                    cur.execute(
                        """
                        INSERT INTO event_registrations (team_id, event_id, participant_name, slot_index)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (team_id, ev["id"], pname, idx),
                    )

            cur.execute("SELECT setting_key, setting_value FROM settings")
            settings_snapshot = {row["setting_key"]: row["setting_value"] for row in cur.fetchall()}

            event_names_summary = ", ".join(ev["name"] for ev, _ in selected_entries)
            _log_admin_audit_tx(
                cur,
                category="team",
                action="TEAM_REQUEST_SUBMITTED",
                title=f"New Team Request: {college['name']}",
                details=(
                    f"{department['name']} • {unique_count} participant(s) • ₹{total_amount}"
                    + (f" • {event_names_summary}" if event_names_summary else "")
                ),
                target_label="Pending Verification",
                admin_name="Team Request",
                admin_session_id=f"team-req-{team_id}",
            )

        conn.commit()

        session["team_id"] = team_id
        session["team_email"] = leader_email

        ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
        submitted_at_str = ist_now.strftime("%d %b %Y, %I:%M %p IST")
        participants_for_mail = [
            {"participant_name": pname, "event_name": ev["name"]}
            for ev, names in selected_entries
            for pname in names
        ]
        admin_verify_url = f"{_get_public_base_url()}/admin?tab=verification&verify_team={team_id}"
        _send_admin_verification_email_async(
            settings_snapshot=settings_snapshot,
            college_name=college["name"],
            department_name=department["name"],
            participants=participants_for_mail,
            submitted_at_str=submitted_at_str,
            admin_verify_url=admin_verify_url,
            receipt_path=receipt_disk_path,
            receipt_original_name=receipt_orig,
        )

        return jsonify(
            {
                "success": True,
                "verification_status": "PENDING",
                "lot_number": None,
                "college_name": college["name"],
                "department_name": department["name"],
                "leader_email": leader_email,
                "unique_participant_count": unique_count,
                "total_amount": total_amount,
                "redirect_url": url_for("team_dashboard", registered="1"),
            }
        )
    except pymysql.err.IntegrityError as exc:
        conn.rollback()
        for p in saved_paths:
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        if "leader_email" in str(exc).lower() or "duplicate" in str(exc).lower():
            return jsonify(
                {
                    "success": False,
                    "error": "This Coordinator / Team Leader email has already been registered. Only one registration per email is permitted.",
                }
            ), 409
        return jsonify({"success": False, "error": f"Registration conflict: {exc}"}), 409
    except Exception as exc:
        conn.rollback()
        for p in saved_paths:
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        return jsonify({"success": False, "error": f"Registration failed: {exc}"}), 500
    finally:
        conn.close()


@app.route("/login", methods=["GET", "POST"])
def team_login():
    settings = _get_request_settings()
    if _is_team_login_disabled(settings):
        if request.method == "POST":
            flash("Team Login is currently disabled by the Admin.", "error")
        return render_template("login.html", login_disabled=True)

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        if not email or not EMAIL_REGEX.match(email):
            flash("Please enter a valid Coordinator / Team Leader email address.", "error")
            return render_template("login.html", login_disabled=False)

        conn = get_connection(autocommit=True)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, leader_email FROM teams WHERE LOWER(leader_email) = %s",
                    (email,),
                )
                team = cur.fetchone()
        finally:
            conn.close()

        if not team:
            flash("No registration found for that email address. Please verify and try again.", "error")
            return render_template("login.html", login_disabled=False)

        session["team_id"] = team["id"]
        session["team_email"] = team["leader_email"]
        return redirect(url_for("team_dashboard"))

    if session.get("team_id"):
        return redirect(url_for("team_dashboard"))
    return render_template("login.html", login_disabled=False)


@app.route("/logout")
def team_logout():
    session.pop("team_id", None)
    session.pop("team_email", None)
    return redirect(url_for("index"))


@app.route("/api/team/status")
def api_team_status():
    settings = _get_request_settings()
    if _is_team_login_disabled(settings):
        return jsonify({"success": False, "authenticated": False, "login_disabled": True}), 403
    team_id = session.get("team_id")
    if not team_id:
        return jsonify({"success": False, "authenticated": False}), 401
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, verification_status, lot_number, rejection_reason FROM teams WHERE id = %s",
                (team_id,),
            )
            row = cur.fetchone()
        if not row:
            return jsonify({"success": False, "authenticated": False}), 404
        return jsonify(
            {
                "success": True,
                "authenticated": True,
                "verification_status": row["verification_status"],
                "lot_number": row["lot_number"],
                "rejection_reason": row["rejection_reason"] or "",
            }
        )
    finally:
        conn.close()


def _is_feedback_enabled(settings):
    return str((settings or {}).get("feedback_enabled", "false")).strip().lower() == "true"


def _team_has_any_feedback(cur, team_id):
    cur.execute(
        "SELECT 1 AS found FROM general_feedback WHERE team_id = %s LIMIT 1",
        (team_id,),
    )
    if cur.fetchone():
        return True
    cur.execute(
        "SELECT 1 AS found FROM event_feedback WHERE team_id = %s LIMIT 1",
        (team_id,),
    )
    return bool(cur.fetchone())


@app.route("/team")
@team_required
def team_dashboard():
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        g._cached_settings = settings
        if _is_team_login_disabled(settings):
            return render_template("login.html", login_disabled=True)
        team, regs = _fetch_team_full(conn, session["team_id"])
        if not team:
            session.pop("team_id", None)
            session.pop("team_email", None)
            flash("Team record not found.", "error")
            return redirect(url_for("team_login"))
        all_events = _fetch_all_events(conn)
        feedback_enabled = _is_feedback_enabled(settings)
        feedback_by_event = {}
        general_feedback = None
        if team["verification_status"] == "APPROVED" and feedback_enabled:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT event_id, rating, feedback_text, updated_at
                    FROM event_feedback
                    WHERE team_id = %s
                    """,
                    (team["id"],),
                )
                for row in cur.fetchall():
                    feedback_by_event[row["event_id"]] = row
                cur.execute(
                    """
                    SELECT rating, feedback_text, updated_at
                    FROM general_feedback
                    WHERE team_id = %s
                    LIMIT 1
                    """,
                    (team["id"],),
                )
                general_feedback = cur.fetchone()
    finally:
        conn.close()

    g._visitor_team = team
    registered_events = _group_registrations_by_event(regs)
    registered_event_ids = {ev["event_id"] for ev in registered_events}
    requires_ppt_team = any(bool(r.get("requires_ppt")) for r in regs)
    ppt_event_names = []
    _seen_ppt_ev = set()
    for r in regs:
        if r.get("requires_ppt") and r["event_name"] not in _seen_ppt_ev:
            _seen_ppt_ev.add(r["event_name"])
            ppt_event_names.append(r["event_name"])
    ppt_display_name = (
        os.path.basename(team["ppt_path"])
        if team.get("ppt_path")
        else (team.get("ppt_original_name") or "")
    )
    just_registered = request.args.get("registered") == "1"
    feedback_locked = bool(feedback_by_event or general_feedback)
    whatsapp_group_link = (settings.get("whatsapp_group_link") or "").strip()
    if whatsapp_group_link and not re.match(r"^https?://", whatsapp_group_link, re.IGNORECASE):
        whatsapp_group_link = "https://" + whatsapp_group_link
    valedictory_timing = (settings.get("valedictory_timing") or "").strip()
    valedictory_venue = (settings.get("valedictory_venue") or "").strip()
    return render_template(
        "team_dashboard.html",
        team=team,
        registered_events=registered_events,
        registered_event_ids=registered_event_ids,
        all_events=all_events,
        requires_ppt_team=requires_ppt_team,
        ppt_event_names=ppt_event_names,
        ppt_display_name=ppt_display_name,
        feedback_enabled=feedback_enabled,
        feedback_by_event=feedback_by_event,
        general_feedback=general_feedback,
        feedback_locked=feedback_locked,
        just_registered=just_registered,
        whatsapp_group_link=whatsapp_group_link,
        valedictory_timing=valedictory_timing,
        valedictory_venue=valedictory_venue,
    )


@app.route("/api/team/upload-ppt", methods=["POST"])
@team_required
def api_team_upload_ppt():
    settings = _get_request_settings()
    if _is_team_login_disabled(settings):
        return jsonify({"success": False, "error": "Team Login is currently disabled by the Admin."}), 403

    team_id = session["team_id"]
    ppt_file = request.files.get("paper_ppt")
    if not ppt_file or not ppt_file.filename:
        return jsonify({"success": False, "error": "Please select a .ppt or .pptx file to upload."}), 400
    if not _allowed_file(ppt_file.filename, Config.ALLOWED_PPT_EXTENSIONS):
        return jsonify({"success": False, "error": "Presentation file must be in .ppt or .pptx format."}), 400
    if _exceeds_max_file_size(ppt_file):
        return jsonify({"success": False, "error": "Presentation file must be 15 MB or less."}), 400

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM teams WHERE id = %s FOR UPDATE", (team_id,))
            team = cur.fetchone()
            if not team:
                conn.rollback()
                return jsonify({"success": False, "error": "Team record not found."}), 404
            if team["verification_status"] != "APPROVED" or team["lot_number"] is None:
                conn.rollback()
                return jsonify(
                    {
                        "success": False,
                        "error": "Presentation upload is available only after Verification Desk approval and Lot Number allotment.",
                    }
                ), 403
            if team.get("ppt_path"):
                conn.rollback()
                return jsonify(
                    {
                        "success": False,
                        "error": "Your presentation file has already been uploaded. Resubmission is not allowed.",
                    }
                ), 409

            cur.execute(
                """
                SELECT 1 AS found
                FROM event_registrations er
                JOIN events e ON e.id = er.event_id
                WHERE er.team_id = %s AND e.requires_ppt = 1
                LIMIT 1
                """,
                (team_id,),
            )
            if not cur.fetchone():
                conn.rollback()
                return jsonify(
                    {
                        "success": False,
                        "error": "Your team is not registered for an event requiring a presentation file.",
                    }
                ), 400

            ppt_disk_path, ppt_orig = _save_team_ppt_file(
                ppt_file,
                lot_number=team["lot_number"],
                college_name=team["college_name"],
                team_id=team_id,
            )
            cur.execute(
                "UPDATE teams SET ppt_path = %s, ppt_original_name = %s WHERE id = %s",
                (ppt_disk_path, ppt_orig, team_id),
            )
            cur.execute("SELECT setting_key, setting_value FROM settings")
            settings_snapshot = {r["setting_key"]: r["setting_value"] for r in cur.fetchall()}
            participants_map = _fetch_participants_by_team_ids(cur, [team_id])
            lot_lbl = f"Lot #{team['lot_number']}" if team.get("lot_number") is not None else f"Team #{team_id}"
            _log_admin_audit_tx(
                cur,
                category="team",
                action="TEAM_PPT_UPLOADED",
                title=f"Uploaded / Replaced PPT ({lot_lbl})",
                details=f"{team['college_name']} • File: {ppt_orig}",
                target_label=lot_lbl,
                admin_name="Team Request",
                admin_session_id=f"team-ppt-{team_id}",
            )
        conn.commit()

        action_by = (
            f"Team Leader ({team['leader_email']})"
            if team.get("leader_email")
            else "Team Leader"
        )
        _send_admin_team_action_email_async(
            settings_snapshot=settings_snapshot,
            subject_title=f"Team PPT Uploaded ({lot_lbl}): {team['college_name']}",
            header_title=f"Team Modified — PPT Uploaded ({lot_lbl})",
            header_color="#1d4ed8",
            action_by=action_by,
            action_at_str=_format_ist_now(),
            detail_rows=[
                ("Lot / Status", lot_lbl),
                ("College", team["college_name"]),
                ("Department", team["department_name"]),
                ("Uploaded File", ppt_orig),
            ],
            participants=participants_map.get(team_id, []),
            admin_panel_url=f"{_get_public_base_url()}/admin?tab=teams",
            button_label="Open Admin Panel",
        )
        return jsonify(
            {
                "success": True,
                "stored_filename": os.path.basename(ppt_disk_path),
                "original_name": ppt_orig,
            }
        )
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": f"Could not upload presentation file: {exc}"}), 500
    finally:
        conn.close()


@app.route("/feedback/reset")
def feedback_reset_lot():
    session.pop("feedback_team_id", None)
    return redirect(url_for("public_feedback_page"))


@app.route("/feedback", methods=["GET", "POST"])
def public_feedback_page():
    """
    Standalone shareable feedback endpoint:
    - If already logged in as an approved team, goes directly to the feedback form.
    - If not logged in, asks for the team's Lot Number first, then opens the feedback form.
    """
    conn = get_connection(autocommit=True)
    lot_error = ""
    lot_input = ""
    lot_locked = False
    try:
        settings = get_settings_dict(conn)
        feedback_enabled = _is_feedback_enabled(settings)

        logged_team_id = session.get("team_id")
        is_logged_in_team = False
        team = None
        regs = []

        if logged_team_id:
            t, r = _fetch_team_full(conn, logged_team_id)
            if t and t["verification_status"] == "APPROVED":
                team = t
                regs = r
                is_logged_in_team = True

        if feedback_enabled and not team:
            if request.method == "POST":
                lot_input = (request.form.get("lot_number") or "").strip()
                if not lot_input.isdigit():
                    lot_error = "Please enter a valid numeric Lot Number."
                else:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT id, lot_number FROM teams WHERE lot_number = %s AND verification_status = 'APPROVED' LIMIT 1",
                            (int(lot_input),),
                        )
                        found = cur.fetchone()
                        has_existing_fb = bool(found and _team_has_any_feedback(cur, found["id"]))
                    if not found:
                        lot_error = f"No approved team found with Lot Number {lot_input}. Please check and try again."
                    elif has_existing_fb:
                        session.pop("feedback_team_id", None)
                        lot_locked = True
                        lot_error = (
                            f"Feedback for Lot Number {lot_input} has already been submitted. "
                            "Only one-time submission is allowed and editing is not permitted — "
                            "the Team Leader / Coordinator can log in with their registered email to view the submitted feedback."
                        )
                    else:
                        session["feedback_team_id"] = found["id"]
                        return redirect(url_for("public_feedback_page"))
            elif session.get("feedback_team_id"):
                t, r = _fetch_team_full(conn, session["feedback_team_id"])
                if t and t["verification_status"] == "APPROVED":
                    with conn.cursor() as cur:
                        has_existing_fb = _team_has_any_feedback(cur, t["id"])
                    if has_existing_fb:
                        session.pop("feedback_team_id", None)
                        lot_locked = True
                        lot_input = str(t["lot_number"] or "")
                        lot_error = (
                            f"Feedback for Lot Number {t['lot_number']} has already been submitted. "
                            "Only one-time submission is allowed and editing is not permitted — "
                            "please log in with the Team Leader / Coordinator Email to view the submitted feedback."
                        )
                    else:
                        team = t
                        regs = r
                else:
                    session.pop("feedback_team_id", None)

        all_events = _fetch_all_events(conn)
        feedback_by_event = {}
        general_feedback = None
        if team and feedback_enabled:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT event_id, rating, feedback_text, updated_at
                    FROM event_feedback
                    WHERE team_id = %s
                    """,
                    (team["id"],),
                )
                for row in cur.fetchall():
                    feedback_by_event[row["event_id"]] = row
                cur.execute(
                    """
                    SELECT rating, feedback_text, updated_at
                    FROM general_feedback
                    WHERE team_id = %s
                    LIMIT 1
                    """,
                    (team["id"],),
                )
                general_feedback = cur.fetchone()
    finally:
        conn.close()

    g._visitor_team = team
    registered_events = _group_registrations_by_event(regs) if team else []
    registered_event_ids = {ev["event_id"] for ev in registered_events}

    feedback_locked = bool(team and (feedback_by_event or general_feedback))

    return render_template(
        "feedback.html",
        feedback_enabled=feedback_enabled,
        team=team,
        is_logged_in_team=is_logged_in_team,
        lot_error=lot_error,
        lot_input=lot_input,
        lot_locked=lot_locked,
        registered_event_ids=registered_event_ids,
        all_events=all_events,
        feedback_by_event=feedback_by_event,
        general_feedback=general_feedback,
        feedback_locked=feedback_locked,
    )


@app.route("/api/team/feedback", methods=["POST"])
def api_team_submit_feedback():
    team_id = None
    logged_team_id = session.get("team_id")
    fb_team_id = session.get("feedback_team_id")
    is_email_authenticated = bool(logged_team_id)
    if logged_team_id:
        team_id = logged_team_id
    elif fb_team_id:
        team_id = fb_team_id

    if not team_id:
        return jsonify({"success": False, "error": "Please log in or verify your Lot Number first."}), 401

    data = request.get_json(silent=True) or {}
    items = data.get("feedbacks")
    if items is None:
        items = []
    if not isinstance(items, list):
        return jsonify({"success": False, "error": "Invalid feedback payload."}), 400
    general_raw = data.get("general_feedback")
    if general_raw is not None and not isinstance(general_raw, dict):
        return jsonify({"success": False, "error": "Invalid general feedback payload."}), 400

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, verification_status, lot_number FROM teams WHERE id = %s FOR UPDATE",
                (team_id,),
            )
            team = cur.fetchone()
            if not team:
                conn.rollback()
                return jsonify({"success": False, "error": "Team record not found."}), 404
            if team["verification_status"] != "APPROVED":
                conn.rollback()
                return jsonify(
                    {"success": False, "error": "Feedback is available only after admin approval."}
                ), 403

            settings = get_settings_dict(conn)
            if not _is_feedback_enabled(settings):
                conn.rollback()
                return jsonify(
                    {"success": False, "error": "Feedback option is currently disabled by the admin."}
                ), 403

            if _team_has_any_feedback(cur, team_id):
                conn.rollback()
                if not is_email_authenticated:
                    session.pop("feedback_team_id", None)
                return jsonify(
                    {
                        "success": False,
                        "locked": True,
                        "error": (
                            f"Feedback for Lot Number {team['lot_number']} has already been submitted. "
                            "Only one-time feedback submission is allowed and editing is not permitted."
                        ),
                    }
                ), 403

            general_entry = None
            if general_raw:
                g_rating_raw = general_raw.get("rating")
                g_text = (general_raw.get("feedback_text") or "").strip()
                g_has_rating = g_rating_raw is not None and str(g_rating_raw).strip() not in ("", "0")
                if g_has_rating or g_text:
                    if not g_has_rating:
                        conn.rollback()
                        return jsonify(
                            {
                                "success": False,
                                "error": "Please select a star rating (1–5) for General Symposium Feedback.",
                            }
                        ), 400
                    try:
                        g_rating = int(g_rating_raw)
                    except (TypeError, ValueError):
                        g_rating = 0
                    if g_rating < 1 or g_rating > 5:
                        conn.rollback()
                        return jsonify(
                            {
                                "success": False,
                                "error": "General Symposium Feedback star rating must be between 1 and 5.",
                            }
                        ), 400
                    if len(g_text) > 2000:
                        conn.rollback()
                        return jsonify(
                            {
                                "success": False,
                                "error": "General Symposium Feedback must be 2000 characters or fewer.",
                            }
                        ), 400
                    general_entry = (team_id, g_rating, g_text)

            all_events = _fetch_all_events(conn)
            event_map = {str(ev["id"]): ev for ev in all_events}

            entries_to_save = []
            seen_events = set()
            for item in items:
                if not isinstance(item, dict):
                    continue
                ev_id_str = str(item.get("event_id", "")).strip()
                if ev_id_str not in event_map or ev_id_str in seen_events:
                    continue
                seen_events.add(ev_id_str)
                ev = event_map[ev_id_str]

                rating_raw = item.get("rating")
                fb_text = (item.get("feedback_text") or "").strip()

                has_rating = rating_raw is not None and str(rating_raw).strip() not in ("", "0")
                if not has_rating and not fb_text:
                    continue

                if not has_rating:
                    conn.rollback()
                    return jsonify(
                        {
                            "success": False,
                            "error": f"Please select a star rating (1–5) for '{ev['name']}'.",
                        }
                    ), 400

                try:
                    rating = int(rating_raw)
                except (TypeError, ValueError):
                    rating = 0
                if rating < 1 or rating > 5:
                    conn.rollback()
                    return jsonify(
                        {
                            "success": False,
                            "error": f"Star rating for '{ev['name']}' must be between 1 and 5.",
                        }
                    ), 400

                if len(fb_text) > 2000:
                    conn.rollback()
                    return jsonify(
                        {
                            "success": False,
                            "error": f"Feedback for '{ev['name']}' must be 2000 characters or fewer.",
                        }
                    ), 400

                entries_to_save.append((team_id, ev["id"], rating, fb_text))

            if not entries_to_save and not general_entry:
                conn.rollback()
                return jsonify(
                    {
                        "success": False,
                        "error": "Please select a star rating for General Feedback or at least one event before submitting.",
                    }
                ), 400

            if general_entry:
                cur.execute(
                    """
                    INSERT INTO general_feedback (team_id, rating, feedback_text)
                    VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                      rating = VALUES(rating),
                      feedback_text = VALUES(feedback_text)
                    """,
                    general_entry,
                )

            for tid, eid, rating, fb_text in entries_to_save:
                cur.execute(
                    """
                    INSERT INTO event_feedback (team_id, event_id, rating, feedback_text)
                    VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                      rating = VALUES(rating),
                      feedback_text = VALUES(feedback_text)
                    """,
                    (tid, eid, rating, fb_text),
                )
        conn.commit()
        if not is_email_authenticated:
            session.pop("feedback_team_id", None)
        return jsonify(
            {
                "success": True,
                "saved_count": len(entries_to_save),
                "saved_general": bool(general_entry),
                "locked_after_submit": True,
            }
        )
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": f"Could not save feedback: {exc}"}), 500
    finally:
        conn.close()


# ---------------- Admin Authentication & Panel ---------------- #


@app.route("/admin/setup-sundar-device", methods=["GET", "POST"])
def admin_setup_owner_device():
    """Authorizes (or clears) the current browser/device with a persistent signed cookie as the owner admin."""
    provided_token = (
        request.values.get("token") or request.values.get("key") or ""
    ).strip().strip("\"'")
    action = (request.values.get("action") or "set").strip().lower()
    expected_token = _get_owner_device_token()

    if request.method == "GET" and not provided_token:
        return (
            """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Admin Device Setup — Admin: """
            + str(html_escape(Config.OWNER_ADMIN_NAME))
            + """</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; background: #070b14; color: #f4f7ff; margin: 0; padding: 32px 16px; }
    .box { max-width: 440px; margin: 40px auto; background: #0f172a; border: 1px solid rgba(59,130,246,0.35); border-radius: 14px; padding: 24px; }
    h2 { margin: 0 0 8px; font-size: 1.25rem; }
    p { margin: 0 0 16px; color: #a8b7d4; font-size: 0.9rem; line-height: 1.5; }
    label { display: block; font-size: 0.85rem; font-weight: 600; margin-bottom: 6px; }
    input[type=password], input[type=text] { width: 100%; box-sizing: border-box; padding: 10px 12px; border-radius: 8px; border: 1px solid rgba(59,130,246,0.4); background: #060912; color: #fff; font-size: 0.95rem; }
    .row { display: flex; gap: 10px; margin-top: 16px; flex-wrap: wrap; }
    button { padding: 10px 16px; border-radius: 8px; border: none; font-weight: 700; cursor: pointer; font-size: 0.9rem; }
    .primary { background: #2563eb; color: #fff; flex: 1; }
    .secondary { background: #1e293b; color: #e2e8f0; }
  </style>
</head>
<body>
  <div class="box">
    <h2>Authorize Admin Device (Admin: """
            + str(html_escape(Config.OWNER_ADMIN_NAME))
            + """)</h2>
    <p>Enter your <code>OWNER_DEVICE_TOKEN</code> to mark this browser as <strong>Admin: """
            + str(html_escape(Config.OWNER_ADMIN_NAME))
            + """</strong>.</p>
    <form method="POST">
      <label for="token">Device Authorization Token</label>
      <input type="password" id="token" name="token" placeholder="Paste OWNER_DEVICE_TOKEN" required autofocus />
      <div class="row">
        <button type="submit" name="action" value="set" class="primary">Set This Device</button>
        <button type="submit" name="action" value="clear" class="secondary">Clear Device</button>
      </div>
    </form>
  </div>
</body>
</html>"""
        )

    if not provided_token or not hmac.compare_digest(provided_token, expected_token):
        return (
            "Invalid or missing device authorization token. "
            "If you just added OWNER_DEVICE_TOKEN on Railway, make sure the service finished redeploying and the token matches without extra spaces.",
            403,
        )

    if action == "clear":
        if _is_admin_authenticated():
            sid = (session.get("admin_session_id") or "").strip() or uuid.uuid4().hex
            new_admin_id = f"ADM-{sid[:6].upper()}"
            session["admin_session_id"] = sid
            session["admin_id"] = new_admin_id
            _register_admin_session(sid, new_admin_id, False)
            target_resp = redirect(url_for("admin_dashboard"))
            flash(f"Admin: {Config.OWNER_ADMIN_NAME} device authorization cleared for this browser. Switched to Admin ID.", "info")
        else:
            target_resp = redirect(url_for("admin_login"))
            flash(f"Admin: {Config.OWNER_ADMIN_NAME} device authorization cleared for this browser.", "info")
        target_resp.delete_cookie("eyis_owner_device", path="/")
        return target_resp

    if _is_admin_authenticated():
        sid = (session.get("admin_session_id") or "").strip() or uuid.uuid4().hex
        session["admin_session_id"] = sid
        session["admin_id"] = Config.OWNER_ADMIN_NAME
        _register_admin_session(sid, Config.OWNER_ADMIN_NAME, True)
        target_resp = redirect(url_for("admin_dashboard"))
        flash(f"This device is now set as {Config.OWNER_ADMIN_NAME} admin.", "success")
    else:
        target_resp = redirect(url_for("admin_login"))
        flash(f"This device is now set as {Config.OWNER_ADMIN_NAME} admin. Please sign in to continue.", "success")

    target_resp.set_cookie(
        "eyis_owner_device",
        _expected_owner_device_cookie_value(),
        max_age=60 * 60 * 24 * 365,
        httponly=True,
        samesite="Lax",
        secure=request.is_secure,
        path="/",
    )
    return target_resp


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    next_url = _safe_admin_next_url(request.values.get("next"))
    if _is_admin_authenticated():
        allowed, _ = _sync_and_verify_admin_session()
        if allowed:
            return redirect(next_url or url_for("admin_dashboard"))
        _clear_admin_session_cookies()

    if request.args.get("reset") == "1":
        session.pop("admin_pending_secret", None)
        if next_url:
            return redirect(url_for("admin_login", next=next_url))
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        is_owner_dev = _is_owner_device_request()
        if not is_owner_dev:
            conn_chk = None
            try:
                conn_chk = get_connection(autocommit=True)
                settings_chk = get_settings_dict(conn_chk)
                if _is_other_admin_logins_restricted(settings_chk):
                    session.pop("admin_pending_secret", None)
                    flash(
                        f"Other admin logins are currently restricted by {Config.OWNER_ADMIN_NAME} admin.",
                        "error",
                    )
                    return render_template(
                        "admin_login.html",
                        verify_secret=False,
                        next_url=next_url,
                    )
            finally:
                if conn_chk is not None:
                    conn_chk.close()

        step = (request.form.get("step") or "credentials").strip()
        if step == "secret":
            if not session.get("admin_pending_secret"):
                flash("Please sign in with username and password first.", "error")
                return redirect(url_for("admin_login", next=next_url) if next_url else url_for("admin_login"))
            secret_code = (request.form.get("secret_code") or "").strip()
            if hmac.compare_digest(secret_code, Config.ADMIN_SECRET_CODE):
                session.pop("admin_pending_secret", None)
                session.pop("admin_name", None)
                sid = uuid.uuid4().hex
                admin_id = (
                    Config.OWNER_ADMIN_NAME if is_owner_dev else f"ADM-{sid[:6].upper()}"
                )
                session["is_admin"] = True
                session["admin_secret_ok"] = True
                session["admin_session_id"] = sid
                session["admin_id"] = admin_id
                _register_admin_session(sid, admin_id, is_owner_dev)
                return redirect(next_url or url_for("admin_dashboard"))
            flash("Invalid admin secret code.", "error")
            return render_template(
                "admin_login.html",
                verify_secret=True,
                next_url=next_url,
            )

        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        valid_user = hmac.compare_digest(username, Config.ADMIN_USERNAME)
        valid_pass = hmac.compare_digest(password, Config.ADMIN_PASSWORD)
        if valid_user and valid_pass:
            session["admin_pending_secret"] = True
            return render_template(
                "admin_login.html",
                verify_secret=True,
                next_url=next_url,
            )
        flash("Invalid admin username or password.", "error")

    if request.method == "GET" and request.args.get("restricted") == "1":
        if not session.get("_flashes"):
            flash(
                f"Your admin session was restricted by {Config.OWNER_ADMIN_NAME} admin.",
                "error",
            )

    return render_template(
        "admin_login.html",
        verify_secret=bool(session.get("admin_pending_secret")),
        next_url=next_url,
    )


@app.route("/admin/logout")
def admin_logout():
    sid = (session.get("admin_session_id") or "").strip()
    if sid:
        utc_now = datetime.now(timezone.utc).replace(tzinfo=None)
        conn = None
        try:
            conn = get_connection(autocommit=True)
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE admin_sessions
                    SET status = CASE WHEN is_restricted = 1 THEN 'RESTRICTED' ELSE 'LOGGED_OUT' END,
                        logged_out_at = COALESCE(logged_out_at, %s),
                        last_seen_at = %s
                    WHERE session_id = %s
                    """,
                    (utc_now, utc_now, sid),
                )
        except Exception as exc:
            app.logger.warning("Could not update admin logout session: %s", exc)
        finally:
            if conn is not None:
                conn.close()
    _clear_admin_session_cookies()
    return redirect(url_for("admin_login"))


@app.route("/admin")
@admin_required
def admin_dashboard():
    _get_admin_actor()
    can_view_visitors = _can_view_visitors()
    latest_audit_log_id = 0
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM colleges ORDER BY name ASC")
            colleges = cur.fetchall()
            cur.execute(
                """
                SELECT d.*, c.name AS college_name
                FROM departments d
                JOIN colleges c ON c.id = d.college_id
                ORDER BY c.name ASC, d.name ASC
                """
            )
            departments = cur.fetchall()
            departments.sort(key=lambda d: (d["college_name"].lower(), _department_sort_key(d["name"])))

            events = _fetch_all_events(conn)

            cur.execute("SELECT * FROM teams WHERE verification_status = 'PENDING' ORDER BY created_at ASC, id ASC")
            pending_teams = cur.fetchall()

            cur.execute("SELECT * FROM teams WHERE verification_status = 'REJECTED' ORDER BY id DESC")
            rejected_teams = cur.fetchall()

            cur.execute("SELECT * FROM teams WHERE verification_status = 'APPROVED' ORDER BY lot_number ASC")
            teams = cur.fetchall()

            cur.execute(
                """
                SELECT er.*, e.name AS event_name, e.display_order, e.requires_ppt,
                       t.lot_number, t.college_name, t.department_name, t.leader_email,
                       t.verification_status, t.total_amount, t.receipt_verified
                FROM event_registrations er
                JOIN events e ON e.id = er.event_id
                JOIN teams t ON t.id = er.team_id
                ORDER BY e.display_order ASC, t.lot_number ASC, er.slot_index ASC
                """
            )
            all_regs = cur.fetchall()

            cur.execute(
                """
                SELECT el.*, t.lot_number, t.college_name
                FROM email_logs el
                JOIN teams t ON t.id = el.team_id
                ORDER BY el.sent_at DESC
                LIMIT 100
                """
            )
            email_logs = cur.fetchall()

            cur.execute(
                """
                SELECT ef.id, ef.team_id, ef.event_id, ef.rating, ef.feedback_text,
                       ef.created_at, ef.updated_at,
                       e.name AS event_name, e.display_order,
                       t.lot_number, t.college_name, t.department_name, t.leader_email
                FROM event_feedback ef
                JOIN events e ON e.id = ef.event_id
                JOIN teams t ON t.id = ef.team_id
                ORDER BY ef.updated_at DESC, e.display_order ASC, t.lot_number ASC
                """
            )
            feedback_list = cur.fetchall()

            cur.execute(
                """
                SELECT gf.id, gf.team_id, gf.rating, gf.feedback_text,
                       gf.created_at, gf.updated_at,
                       t.lot_number, t.college_name, t.department_name, t.leader_email
                FROM general_feedback gf
                JOIN teams t ON t.id = gf.team_id
                ORDER BY gf.updated_at DESC, t.lot_number ASC
                """
            )
            general_feedback_list = cur.fetchall()

            settings = get_settings_dict(conn)
            cur.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM admin_audit_logs")
            max_audit_row = cur.fetchone()
            latest_audit_log_id = int(max_audit_row["max_id"]) if max_audit_row else 0
            cur.execute("SELECT DISTINCT admin_name, admin_session_id FROM admin_audit_logs")
            seen_ids_set = {
                _normalize_admin_actor_id(r.get("admin_name"), r.get("admin_session_id"))
                for r in cur.fetchall()
            }
            current_admin_id = _get_admin_actor()[0]
            if current_admin_id:
                seen_ids_set.add(current_admin_id)
            seen_admin_ids = sorted(x for x in seen_ids_set if x)
            visitor_total_count = 0
            visitor_unique_count = 0
            if can_view_visitors:
                cur.execute("SELECT COUNT(*) AS total_cnt, COUNT(DISTINCT visitor_token) AS uniq_cnt FROM page_visits")
                visit_stat_row = cur.fetchone() or {}
                visitor_total_count = int(visit_stat_row.get("total_cnt") or 0)
                visitor_unique_count = int(visit_stat_row.get("uniq_cnt") or 0)

            admin_sessions_online_count = 0
            if _is_owner_admin():
                online_cutoff_utc = (datetime.now(timezone.utc) - timedelta(seconds=60)).replace(tzinfo=None)
                cur.execute(
                    """
                    SELECT COUNT(*) AS online_cnt
                    FROM admin_sessions
                    WHERE status = 'ACTIVE'
                      AND is_restricted = 0
                      AND last_seen_at >= %s
                    """,
                    (online_cutoff_utc,),
                )
                online_row = cur.fetchone() or {}
                admin_sessions_online_count = int(online_row.get("online_cnt") or 0)
    finally:
        conn.close()

    # Build per-event feedback summary
    fb_by_ev_tmp = {}
    for fb in feedback_list:
        fb_by_ev_tmp.setdefault(fb["event_id"], []).append(fb["rating"])
    feedback_summary = []
    for ev in events:
        ratings = fb_by_ev_tmp.get(ev["id"], [])
        feedback_summary.append(
            {
                "event_id": ev["id"],
                "event_name": ev["name"],
                "count": len(ratings),
                "avg_rating": round(sum(ratings) / len(ratings), 1) if ratings else None,
            }
        )
    feedback_enabled = _is_feedback_enabled(settings)
    general_feedback_count = len(general_feedback_list)
    general_feedback_avg = (
        round(sum(g["rating"] for g in general_feedback_list) / general_feedback_count, 1)
        if general_feedback_count
        else None
    )
    all_fb_ratings = [fb["rating"] for fb in feedback_list] + [g["rating"] for g in general_feedback_list]
    feedback_count = len(all_fb_ratings)
    feedback_avg = (
        round(sum(all_fb_ratings) / feedback_count, 1)
        if feedback_count
        else None
    )
    submitted_fb_team_ids = {fb["team_id"] for fb in feedback_list} | {g["team_id"] for g in general_feedback_list}
    missing_feedback_teams = [t for t in teams if t["id"] not in submitted_fb_team_ids]

    # Group registrations by team (all teams & event-grouped) & by event (APPROVED teams only)
    regs_by_team = {}
    regs_grouped_by_team = {}
    _team_ev_lookup = {}
    regs_by_event = {}
    team_entries_by_event = {}
    _ev_team_lookup = {}
    for r in all_regs:
        regs_by_team.setdefault(r["team_id"], []).append(r)
        tkey = (r["team_id"], r["event_id"])
        if tkey not in _team_ev_lookup:
            tg = {"event_id": r["event_id"], "event_name": r["event_name"], "regs": []}
            _team_ev_lookup[tkey] = tg
            regs_grouped_by_team.setdefault(r["team_id"], []).append(tg)
        _team_ev_lookup[tkey]["regs"].append(r)

        if r["verification_status"] == "APPROVED":
            regs_by_event.setdefault(r["event_id"], []).append(r)
            key = (r["event_id"], r["team_id"])
            if key not in _ev_team_lookup:
                entry = {
                    "team_id": r["team_id"],
                    "lot_number": r["lot_number"],
                    "college_name": r["college_name"],
                    "department_name": r["department_name"],
                    "leader_email": r["leader_email"],
                    "total_amount": r["total_amount"],
                    "participants": [],
                    "regs": [],
                    "winner_rank": r["winner_rank"],
                }
                _ev_team_lookup[key] = entry
                team_entries_by_event.setdefault(r["event_id"], []).append(entry)
            _ev_team_lookup[key]["participants"].append(r["participant_name"])
            _ev_team_lookup[key]["regs"].append(
                {
                    "id": r["id"],
                    "participant_name": r["participant_name"],
                    "winner_rank": r["winner_rank"],
                }
            )
            if r["winner_rank"] and not _ev_team_lookup[key]["winner_rank"]:
                _ev_team_lookup[key]["winner_rank"] = r["winner_rank"]

    total_teams = len(teams)
    total_unique_participants = sum(t["unique_participant_count"] for t in teams)
    total_revenue = sum(t["total_amount"] for t in teams)
    latest_lot = teams[-1]["lot_number"] if teams else "—"

    # Build PPT Management summaries (teams requiring PPT or having uploaded PPT)
    ppt_regs_by_team = {}
    for r in all_regs:
        if r.get("requires_ppt"):
            bucket = ppt_regs_by_team.setdefault(r["team_id"], {"events": [], "participants": []})
            if r["event_name"] not in bucket["events"]:
                bucket["events"].append(r["event_name"])
            bucket["participants"].append(r["participant_name"])

    ppt_missing_teams = []
    ppt_uploaded_teams = []
    for t in teams:
        t_ppt_info = ppt_regs_by_team.get(t["id"])
        has_ppt = bool(t.get("ppt_path"))
        if not t_ppt_info and not has_ppt:
            continue
        item = {
            "team": t,
            "events": t_ppt_info["events"] if t_ppt_info else ["Paper Presentation"],
            "participants": t_ppt_info["participants"] if t_ppt_info else [],
            "has_ppt": has_ppt,
            "stored_filename": os.path.basename(t["ppt_path"]) if has_ppt else "",
            "file_exists": bool(has_ppt and os.path.exists(t["ppt_path"])),
        }
        if has_ppt:
            ppt_uploaded_teams.append(item)
        else:
            ppt_missing_teams.append(item)

    ppt_pending_missing_teams = []
    for t in pending_teams:
        t_ppt_info = ppt_regs_by_team.get(t["id"])
        if t_ppt_info and not t.get("ppt_path"):
            ppt_pending_missing_teams.append(
                {
                    "team": t,
                    "events": t_ppt_info["events"],
                    "participants": t_ppt_info["participants"],
                }
            )

    has_qr, qr_ver = _payment_qr_info()
    has_music, _, music_ver = _winners_music_info(settings)
    sig_info = _signature_paths_and_info()
    events_with_winners_count = sum(
        1 for ev in events if any(e.get("winner_rank") for e in team_entries_by_event.get(ev["id"], []))
    )
    current_admin_id = _get_admin_actor()[0]
    is_owner_admin = _is_owner_admin()
    return render_template(
        "admin_dashboard.html",
        admin_id=current_admin_id,
        is_owner_admin=is_owner_admin,
        colleges=colleges,
        departments=departments,
        events=events,
        pending_teams=pending_teams,
        rejected_teams=rejected_teams,
        teams=teams,
        regs_by_team=regs_by_team,
        regs_grouped_by_team=regs_grouped_by_team,
        regs_by_event=regs_by_event,
        team_entries_by_event=team_entries_by_event,
        ppt_missing_teams=ppt_missing_teams,
        ppt_uploaded_teams=ppt_uploaded_teams,
        ppt_pending_missing_teams=ppt_pending_missing_teams,
        email_logs=email_logs,
        feedback_list=feedback_list,
        general_feedback_list=general_feedback_list,
        general_feedback_count=general_feedback_count,
        general_feedback_avg=general_feedback_avg,
        missing_feedback_teams=missing_feedback_teams,
        feedback_summary=feedback_summary,
        feedback_enabled=feedback_enabled,
        feedback_count=feedback_count,
        feedback_avg=feedback_avg,
        settings=settings,
        stats={
            "pending_count": len(pending_teams),
            "total_teams": total_teams,
            "total_unique_participants": total_unique_participants,
            "total_revenue": total_revenue,
            "latest_lot": latest_lot,
            "ppt_missing_count": len(ppt_missing_teams),
            "ppt_uploaded_count": len(ppt_uploaded_teams),
            "feedback_count": feedback_count,
            "events_with_winners_count": events_with_winners_count,
        },
        env_smtp_configured=bool(Config.SMTP_USERNAME and Config.SMTP_PASSWORD),
        has_payment_qr=has_qr,
        qr_version=qr_ver,
        has_hod_sig=sig_info["has_hod_sig"],
        hod_sig_version=sig_info["hod_sig_version"],
        has_principal_sig=sig_info["has_principal_sig"],
        principal_sig_version=sig_info["principal_sig_version"],
        has_winners_music=has_music,
        winners_music_version=music_ver,
        winners_music_original_name=(settings.get("winners_music_original_name") or "").strip(),
        winners_music_enabled=_is_winners_music_enabled(settings),
        winners_music_volume=_get_winners_music_volume(settings),
        local_backups=list_local_backups(Config.BACKUP_FOLDER),
        backup_folder_path=os.path.abspath(Config.BACKUP_FOLDER),
        backup_state=load_backup_state(Config.BACKUP_FOLDER),
        auto_backup_enabled=_is_auto_backup_enabled(settings),
        latest_audit_log_id=latest_audit_log_id,
        can_view_visitors=can_view_visitors,
        visitor_total_count=visitor_total_count,
        visitor_unique_count=visitor_unique_count,
        admin_sessions_online_count=admin_sessions_online_count,
        restrict_other_admin_logins=_is_other_admin_logins_restricted(settings),
        owner_admin_name=Config.OWNER_ADMIN_NAME,
        admin_ids=seen_admin_ids,
    )


@app.route("/admin/api/notifications", methods=["GET"])
@admin_required
def admin_poll_notifications():
    """Returns new changes made by other admin login IDs since `since_id` without affecting the rest of the page."""
    current_admin_id, current_session_id = _get_admin_actor()
    is_owner = _is_owner_admin()
    raw_since = (request.args.get("since_id") or "").strip()
    since_id = None
    if raw_since.isdigit():
        since_id = int(raw_since)

    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM admin_audit_logs")
            max_row = cur.fetchone()
            latest_id = int(max_row["max_id"]) if max_row else 0

            cur.execute("SELECT COUNT(*) AS cnt FROM teams WHERE verification_status = 'PENDING'")
            pending_row = cur.fetchone() or {}
            pending_count = int(pending_row.get("cnt") or 0)

            online_admins_count = None
            if is_owner:
                online_cutoff_utc = (datetime.now(timezone.utc) - timedelta(seconds=60)).replace(tzinfo=None)
                cur.execute(
                    """
                    SELECT COUNT(*) AS online_cnt
                    FROM admin_sessions
                    WHERE status = 'ACTIVE'
                      AND is_restricted = 0
                      AND last_seen_at >= %s
                    """,
                    (online_cutoff_utc,),
                )
                online_row = cur.fetchone() or {}
                online_admins_count = int(online_row.get("online_cnt") or 0)

            if since_id is None:
                payload = {
                    "success": True,
                    "latest_id": latest_id,
                    "new_total_count": 0,
                    "notifications": [],
                    "current_admin_id": current_admin_id,
                    "pending_count": pending_count,
                }
                if online_admins_count is not None:
                    payload["online_admins_count"] = online_admins_count
                return jsonify(payload)

            if latest_id <= since_id:
                payload = {
                    "success": True,
                    "latest_id": latest_id,
                    "new_total_count": 0,
                    "notifications": [],
                    "current_admin_id": current_admin_id,
                    "pending_count": pending_count,
                }
                if online_admins_count is not None:
                    payload["online_admins_count"] = online_admins_count
                return jsonify(payload)

            cur.execute(
                """
                SELECT id, admin_name, admin_session_id, category, action, title, details, target_label, created_at
                FROM admin_audit_logs
                WHERE id > %s
                ORDER BY id ASC
                LIMIT 25
                """,
                (since_id,),
            )
            rows = cur.fetchall()

        notifications = []
        for row in rows:
            actor_sid = (row.get("admin_session_id") or "").strip()
            actor_id = _normalize_admin_actor_id(row.get("admin_name"), actor_sid)
            is_other_admin = (
                (bool(actor_sid) and bool(current_session_id) and actor_sid != current_session_id)
                or (actor_id != current_admin_id)
            )
            if is_other_admin:
                notifications.append(_format_audit_log_row(row))

        payload = {
            "success": True,
            "latest_id": int(rows[-1]["id"]) if rows else latest_id,
            "new_total_count": len(rows),
            "notifications": notifications,
            "current_admin_id": current_admin_id,
            "pending_count": pending_count,
        }
        if online_admins_count is not None:
            payload["online_admins_count"] = online_admins_count
        return jsonify(payload)
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()



@app.route("/admin/api/audit-logs", methods=["GET"])
@admin_required
def admin_get_audit_logs():
    """Returns team changes and important admin updates history logs."""
    category = (request.args.get("category") or "all").strip().lower()
    if category not in ("all", "team", "important"):
        category = "all"
    admin_filter = (request.args.get("admin_id") or request.args.get("admin_name") or "all").strip()
    raw_limit = (request.args.get("limit") or "120").strip()
    limit = min(200, max(10, int(raw_limit))) if raw_limit.isdigit() else 120

    clauses = []
    params = []
    if category != "all":
        clauses.append("category = %s")
        params.append(category)
    if admin_filter and admin_filter.lower() != "all":
        if admin_filter.upper().startswith("ADM-") and len(admin_filter) >= 10:
            sid_prefix = admin_filter[4:10].lower()
            clauses.append("(admin_name = %s OR LOWER(LEFT(admin_session_id, 6)) = %s)")
            params.extend([admin_filter, sid_prefix])
        else:
            clauses.append("LOWER(admin_name) = %s")
            params.append(admin_filter.lower())

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT id, admin_name, admin_session_id, category, action, title, details, target_label, created_at
                FROM admin_audit_logs
                {where_sql}
                ORDER BY id DESC
                LIMIT %s
                """,
                tuple(params + [limit]),
            )
            rows = cur.fetchall()
            cur.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM admin_audit_logs")
            max_row = cur.fetchone()
            latest_id = int(max_row["max_id"]) if max_row else 0
            cur.execute("SELECT DISTINCT admin_name, admin_session_id FROM admin_audit_logs")
            seen_ids_set = {
                _normalize_admin_actor_id(r.get("admin_name"), r.get("admin_session_id"))
                for r in cur.fetchall()
            }
            current_admin_id = _get_admin_actor()[0]
            if current_admin_id:
                seen_ids_set.add(current_admin_id)
            seen_admins = sorted(x for x in seen_ids_set if x)

        return jsonify(
            {
                "success": True,
                "latest_id": latest_id,
                "admin_ids": seen_admins,
                "admin_names": seen_admins,
                "logs": [_format_audit_log_row(r) for r in rows],
            }
        )
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()



def _verify_double_delete_request(expected_phrase="DELETE", action_label="this item"):
    """Validates Step 1 acknowledgement and Step 2 confirmation phrase for destructive deletions."""
    data = request.get_json(silent=True) or {}
    acknowledged = bool(data.get("confirm_acknowledged"))
    confirm_phrase = (data.get("confirm_phrase") or "").strip().upper()
    if not acknowledged or confirm_phrase != expected_phrase:
        return (
            jsonify(
                {
                    "success": False,
                    "error": (
                        f"Double verification required. Please complete Step 1 confirmation "
                        f"and type {expected_phrase} in Step 2 to remove {action_label}."
                    ),
                }
            ),
            400,
        )
    return None


@app.route("/admin/api/audit-logs", methods=["DELETE"])
@admin_required
def admin_clear_audit_logs():
    """Clears all recorded admin change history logs while preserving AUTO_INCREMENT."""
    if not _is_owner_admin():
        return jsonify({"success": False, "error": f"Only {Config.OWNER_ADMIN_NAME} admin can clear admin history logs."}), 403
    err_resp = _verify_double_delete_request("DELETE", "admin history logs")
    if err_resp:
        return err_resp
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM admin_audit_logs")
            deleted_count = cur.rowcount
            cur.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM admin_audit_logs")
            max_row = cur.fetchone()
            latest_id = int(max_row["max_id"]) if max_row else 0
        return jsonify({"success": True, "deleted_count": deleted_count, "latest_id": latest_id})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()



def _format_page_visit_row(row):
    raw_dt = row.get("visited_at")
    if isinstance(raw_dt, datetime):
        utc_dt = raw_dt.replace(tzinfo=timezone.utc) if raw_dt.tzinfo is None else raw_dt.astimezone(timezone.utc)
        ist_dt = utc_dt.astimezone(IST_TZ)
        visited_at_ist = ist_dt.strftime("%d %b %Y, %I:%M:%S %p IST")
        visited_at_iso = utc_dt.isoformat()
    else:
        visited_at_ist = str(raw_dt or "")
        visited_at_iso = ""
    token = (row.get("visitor_token") or "").strip()
    return {
        "id": int(row["id"]),
        "visitor_token": token,
        "visitor_short": token[:8].upper() if token else "GUEST",
        "page_path": row.get("page_path") or "/",
        "page_label": row.get("page_label") or "Page",
        "ip_address": row.get("ip_address") or "Unknown",
        "visitor_location": row.get("visitor_location") or "",
        "device_type": row.get("device_type") or "Desktop",
        "browser_os": row.get("browser_os") or "",
        "user_agent": row.get("user_agent") or "",
        "referrer": row.get("referrer") or "",
        "team_id": row.get("team_id"),
        "visitor_identity": row.get("visitor_identity") or "",
        "visited_at_ist": visited_at_ist,
        "visited_at_iso": visited_at_iso,
    }


@app.route("/admin/api/visitors", methods=["GET"])
@admin_required
def admin_get_visitors():
    """Returns page visitor logs and summary counts for the Admin Visitors modal."""
    if not _can_view_visitors():
        return jsonify({"success": False, "error": f"Only {Config.OWNER_ADMIN_NAME} admin can view page visitor logs."}), 403
    page_filter = (request.args.get("page") or "all").strip()
    query_text = (request.args.get("q") or "").strip()
    raw_limit = (request.args.get("limit") or "150").strip()
    limit = min(300, max(10, int(raw_limit))) if raw_limit.isdigit() else 150

    clauses = []
    params = []
    if page_filter and page_filter.lower() != "all":
        clauses.append("page_path = %s")
        params.append(page_filter)
    if query_text:
        like_q = f"%{query_text}%"
        clauses.append(
            "(visitor_identity LIKE %s OR ip_address LIKE %s OR visitor_location LIKE %s OR page_label LIKE %s OR browser_os LIKE %s OR device_type LIKE %s OR visitor_token LIKE %s)"
        )
        params.extend([like_q, like_q, like_q, like_q, like_q, like_q, like_q])

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    ist_today_start_utc = (
        datetime.now(IST_TZ)
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )

    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                  COUNT(*) AS total_visits,
                  COUNT(DISTINCT visitor_token) AS unique_visitors,
                  COUNT(DISTINCT CASE WHEN team_id IS NOT NULL THEN team_id END) AS identified_teams
                FROM page_visits
                """
            )
            summary_row = cur.fetchone() or {}

            cur.execute(
                "SELECT COUNT(*) AS today_cnt FROM page_visits WHERE visited_at >= %s",
                (ist_today_start_utc,),
            )
            today_row = cur.fetchone() or {}

            cur.execute(
                """
                SELECT page_path, page_label, COUNT(*) AS visit_count, COUNT(DISTINCT visitor_token) AS unique_count
                FROM page_visits
                GROUP BY page_path, page_label
                ORDER BY visit_count DESC
                """
            )
            breakdown_rows = cur.fetchall()

            cur.execute(
                f"""
                SELECT id, visitor_token, page_path, page_label, ip_address, visitor_location,
                       device_type, browser_os, user_agent, referrer,
                       team_id, visitor_identity, visited_at
                FROM page_visits
                {where_sql}
                ORDER BY id DESC
                LIMIT %s
                """,
                tuple(params + [limit]),
            )
            visit_rows = cur.fetchall()

            # Resolve missing locations for visible rows using cache/local check and up to 5 uncached IPs
            missing_ips = []
            seen_missing = set()
            for r in visit_rows:
                if (r.get("visitor_location") or "").strip():
                    continue
                ip_val = (r.get("ip_address") or "").strip()
                if not ip_val:
                    continue
                cached_loc, hit = _get_cached_ip_location(ip_val)
                if hit:
                    if cached_loc:
                        r["visitor_location"] = cached_loc
                        cur.execute(
                            "UPDATE page_visits SET visitor_location = %s WHERE id = %s",
                            (cached_loc, r["id"]),
                        )
                elif ip_val not in seen_missing:
                    seen_missing.add(ip_val)
                    missing_ips.append(ip_val)

            if missing_ips:
                batch_ips = missing_ips[:5]
                resolved_map = {}
                with ThreadPoolExecutor(max_workers=len(batch_ips)) as pool:
                    futures = {ip_v: pool.submit(_resolve_ip_location_sync, ip_v) for ip_v in batch_ips}
                    for ip_v, fut in futures.items():
                        try:
                            loc_v = fut.result(timeout=3.5)
                        except Exception:
                            loc_v = ""
                        if loc_v:
                            resolved_map[ip_v] = loc_v
                for ip_v, loc_v in resolved_map.items():
                    clean_v, _ = _normalize_ip_for_geo(ip_v)
                    cur.execute(
                        """
                        UPDATE page_visits
                        SET visitor_location = %s
                        WHERE (ip_address = %s OR ip_address = %s)
                          AND (visitor_location IS NULL OR visitor_location = '')
                        """,
                        (loc_v, ip_v, clean_v),
                    )
                for r in visit_rows:
                    if not (r.get("visitor_location") or "").strip():
                        ip_val = (r.get("ip_address") or "").strip()
                        if ip_val in resolved_map:
                            r["visitor_location"] = resolved_map[ip_val]
                for extra_ip in missing_ips[5:]:
                    _schedule_visitor_location_lookup(extra_ip)

        return jsonify(
            {
                "success": True,
                "summary": {
                    "total_visits": int(summary_row.get("total_visits") or 0),
                    "unique_visitors": int(summary_row.get("unique_visitors") or 0),
                    "today_visits": int(today_row.get("today_cnt") or 0),
                    "identified_teams": int(summary_row.get("identified_teams") or 0),
                },
                "page_breakdown": [
                    {
                        "page_path": r["page_path"],
                        "page_label": r["page_label"],
                        "visit_count": int(r["visit_count"] or 0),
                        "unique_count": int(r["unique_count"] or 0),
                    }
                    for r in breakdown_rows
                ],
                "visits": [_format_page_visit_row(r) for r in visit_rows],
            }
        )
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()



@app.route("/admin/api/visitors", methods=["DELETE"])
@admin_required
def admin_clear_visitors():
    """Clears all recorded page visitor logs with double verification."""
    if not _can_view_visitors():
        return jsonify({"success": False, "error": f"Only {Config.OWNER_ADMIN_NAME} admin can manage page visitor logs."}), 403
    err_resp = _verify_double_delete_request("DELETE", "visitor logs")
    if err_resp:
        return err_resp
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM page_visits")
            deleted_count = cur.rowcount
            _log_admin_audit_tx(
                cur,
                category="important",
                action="VISITOR_LOGS_CLEARED",
                title="Cleared Page Visitor Logs",
                details=f"Removed {deleted_count} recorded page visit log(s).",
            )
        return jsonify({"success": True, "deleted_count": deleted_count})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


def _to_utc_dt(raw_dt):
    if not isinstance(raw_dt, datetime):
        return None
    return raw_dt.replace(tzinfo=timezone.utc) if raw_dt.tzinfo is None else raw_dt.astimezone(timezone.utc)


def _format_ist_ts(raw_dt):
    utc_dt = _to_utc_dt(raw_dt)
    if utc_dt is None:
        return "", ""
    ist_dt = utc_dt.astimezone(IST_TZ)
    return ist_dt.strftime("%d %b %Y, %I:%M:%S %p IST"), utc_dt.isoformat()


def _format_duration_text(total_seconds):
    sec = max(0, int(total_seconds or 0))
    if sec < 60:
        return f"{sec}s"
    mins, rem_sec = divmod(sec, 60)
    if mins < 60:
        return f"{mins}m {rem_sec}s"
    hrs, rem_min = divmod(mins, 60)
    if hrs < 24:
        return f"{hrs}h {rem_min}m"
    days, rem_hr = divmod(hrs, 24)
    return f"{days}d {rem_hr}h"


def _format_admin_session_row(row, current_session_id, now_utc):
    logged_in_utc = _to_utc_dt(row.get("logged_in_at"))
    last_seen_utc = _to_utc_dt(row.get("last_seen_at")) or logged_in_utc
    logged_out_utc = _to_utc_dt(row.get("logged_out_at"))
    restricted_utc = _to_utc_dt(row.get("restricted_at"))

    raw_status = (row.get("status") or "ACTIVE").strip().upper()
    is_restricted = bool(int(row.get("is_restricted") or 0) == 1 or raw_status == "RESTRICTED")
    is_owner = bool(int(row.get("is_owner") or 0) == 1)
    is_current = bool(current_session_id and (row.get("session_id") or "").strip() == current_session_id)

    if is_restricted:
        display_status = "RESTRICTED"
    elif raw_status == "LOGGED_OUT":
        display_status = "LOGGED_OUT"
    elif last_seen_utc and (now_utc - last_seen_utc).total_seconds() <= 60:
        display_status = "ONLINE"
    else:
        display_status = "IDLE"

    if display_status == "LOGGED_OUT" and logged_out_utc:
        end_utc = logged_out_utc
    elif display_status == "RESTRICTED" and restricted_utc:
        end_utc = restricted_utc
    elif display_status == "IDLE" and last_seen_utc:
        end_utc = last_seen_utc
    else:
        end_utc = now_utc

    duration_seconds = (
        max(0, int((end_utc - logged_in_utc).total_seconds()))
        if (logged_in_utc and end_utc)
        else 0
    )

    logged_in_ist, logged_in_iso = _format_ist_ts(logged_in_utc)
    last_seen_ist, last_seen_iso = _format_ist_ts(last_seen_utc)
    logged_out_ist, logged_out_iso = _format_ist_ts(logged_out_utc)
    restricted_ist, restricted_iso = _format_ist_ts(restricted_utc)

    return {
        "id": int(row["id"]),
        "session_short": ((row.get("session_id") or "")[:8]).upper(),
        "admin_id": row.get("admin_id") or "Admin",
        "is_owner": is_owner,
        "is_current": is_current,
        "status": raw_status,
        "display_status": display_status,
        "is_restricted": is_restricted,
        "restricted_reason": row.get("restricted_reason") or "",
        "restricted_by": row.get("restricted_by") or "",
        "ip_address": row.get("ip_address") or "Unknown",
        "device_type": row.get("device_type") or "Desktop",
        "browser_os": row.get("browser_os") or "Browser",
        "logged_in_at_ist": logged_in_ist,
        "logged_in_at_iso": logged_in_iso,
        "last_seen_at_ist": last_seen_ist,
        "last_seen_at_iso": last_seen_iso,
        "logged_out_at_ist": logged_out_ist,
        "logged_out_at_iso": logged_out_iso,
        "restricted_at_ist": restricted_ist,
        "restricted_at_iso": restricted_iso,
        "duration_seconds": duration_seconds,
        "duration_text": _format_duration_text(duration_seconds),
    }


def _fetch_admin_sessions_payload(cur, current_session_id, status_filter="all", query_text="", limit=150):
    now_utc = datetime.now(timezone.utc)
    cur.execute(
        """
        SELECT id, session_id, admin_id, is_owner, status, is_restricted,
               restricted_reason, restricted_by, restricted_at,
               ip_address, device_type, browser_os,
               logged_in_at, last_seen_at, logged_out_at
        FROM admin_sessions
        ORDER BY
          CASE
            WHEN is_restricted = 0 AND status = 'ACTIVE' THEN 0
            WHEN is_restricted = 1 OR status = 'RESTRICTED' THEN 1
            ELSE 2
          END ASC,
          last_seen_at DESC,
          id DESC
        LIMIT 300
        """
    )
    all_rows = cur.fetchall()
    formatted_all = [_format_admin_session_row(r, current_session_id, now_utc) for r in all_rows]

    online_now = sum(1 for s in formatted_all if s["display_status"] == "ONLINE")
    active_sessions = sum(1 for s in formatted_all if s["display_status"] in ("ONLINE", "IDLE"))
    other_online = sum(
        1 for s in formatted_all
        if s["display_status"] == "ONLINE" and not s["is_current"] and not s["is_owner"]
    )
    restricted_count = sum(1 for s in formatted_all if s["display_status"] == "RESTRICTED")
    logged_out_count = sum(1 for s in formatted_all if s["display_status"] == "LOGGED_OUT")

    q_low = (query_text or "").strip().lower()
    st_filter = (status_filter or "all").strip().lower()
    filtered = []
    for item in formatted_all:
        if st_filter == "online" and item["display_status"] != "ONLINE":
            continue
        if st_filter == "active" and item["display_status"] not in ("ONLINE", "IDLE"):
            continue
        if st_filter == "restricted" and item["display_status"] != "RESTRICTED":
            continue
        if st_filter == "logged_out" and item["display_status"] != "LOGGED_OUT":
            continue
        if q_low:
            haystack = " ".join(
                [
                    item["admin_id"],
                    item["session_short"],
                    item["ip_address"],
                    item["device_type"],
                    item["browser_os"],
                    item["display_status"],
                    item["restricted_reason"],
                ]
            ).lower()
            if q_low not in haystack:
                continue
        filtered.append(item)
        if len(filtered) >= limit:
            break

    cur.execute(
        "SELECT setting_value FROM settings WHERE setting_key = 'restrict_other_admin_logins' LIMIT 1"
    )
    lock_row = cur.fetchone()
    restrict_other_logins = (
        str(lock_row.get("setting_value") if lock_row else "false").strip().lower()
        in ("1", "true", "yes", "on")
    )

    return {
        "summary": {
            "online_now": online_now,
            "active_sessions": active_sessions,
            "other_online": other_online,
            "restricted_count": restricted_count,
            "logged_out_count": logged_out_count,
            "total_sessions": len(formatted_all),
        },
        "restrict_other_admin_logins": restrict_other_logins,
        "owner_admin_name": Config.OWNER_ADMIN_NAME,
        "sessions": filtered,
    }


@app.route("/admin/api/admin-sessions", methods=["GET"])
@admin_required
def admin_get_sessions():
    """Returns logged-in admin sessions, live status, login/active timestamps, and restriction controls for Owner Admin."""
    if not _is_owner_admin():
        return jsonify({"success": False, "error": f"Only {Config.OWNER_ADMIN_NAME} admin can view admin login status."}), 403

    _, current_session_id = _get_admin_actor()
    status_filter = (request.args.get("status") or "all").strip().lower()
    query_text = (request.args.get("q") or "").strip()
    raw_limit = (request.args.get("limit") or "150").strip()
    limit = min(300, max(10, int(raw_limit))) if raw_limit.isdigit() else 150

    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            payload = _fetch_admin_sessions_payload(
                cur,
                current_session_id=current_session_id,
                status_filter=status_filter,
                query_text=query_text,
                limit=limit,
            )
        return jsonify({"success": True, **payload})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/admin-sessions/<int:session_row_id>/restrict", methods=["POST"])
@admin_required
def admin_toggle_session_restrict(session_row_id):
    """Restricts or unrestricts a specific admin session (Owner Admin only)."""
    if not _is_owner_admin():
        return jsonify({"success": False, "error": f"Only {Config.OWNER_ADMIN_NAME} admin can restrict admin sessions."}), 403

    owner_name, current_session_id = _get_admin_actor()
    data = request.get_json(silent=True) or {}
    action = (data.get("action") or "restrict").strip().lower()
    if action not in ("restrict", "unrestrict"):
        return jsonify({"success": False, "error": "Invalid action."}), 400
    reason = (data.get("reason") or "").strip()[:255]
    utc_now = datetime.now(timezone.utc).replace(tzinfo=None)

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM admin_sessions WHERE id = %s FOR UPDATE", (session_row_id,))
            target = cur.fetchone()
            if not target:
                conn.rollback()
                return jsonify({"success": False, "error": "Admin session record not found."}), 404

            if (target.get("session_id") or "").strip() == current_session_id:
                conn.rollback()
                return jsonify({"success": False, "error": "You cannot restrict your own current active session."}), 400

            if int(target.get("is_owner") or 0) == 1:
                conn.rollback()
                return jsonify({"success": False, "error": f"Admin: {Config.OWNER_ADMIN_NAME} sessions cannot be restricted."}), 400

            target_label = target.get("admin_id") or f"Session #{session_row_id}"
            if action == "restrict":
                final_reason = reason or f"Restricted by {owner_name} admin."
                cur.execute(
                    """
                    UPDATE admin_sessions
                    SET is_restricted = 1,
                        status = 'RESTRICTED',
                        restricted_reason = %s,
                        restricted_by = %s,
                        restricted_at = %s
                    WHERE id = %s
                    """,
                    (final_reason, owner_name[:100], utc_now, session_row_id),
                )
                _log_admin_audit_tx(
                    cur,
                    category="important",
                    action="ADMIN_SESSION_RESTRICTED",
                    title=f"Restricted Admin {target_label}",
                    details=f"Session {target.get('ip_address') or ''} ({target.get('browser_os') or ''}) restricted. {final_reason}".strip(),
                    target_label=target_label,
                )
            else:
                next_status = "LOGGED_OUT" if target.get("logged_out_at") is not None else "ACTIVE"
                cur.execute(
                    """
                    UPDATE admin_sessions
                    SET is_restricted = 0,
                        status = %s,
                        restricted_reason = NULL,
                        restricted_by = NULL,
                        restricted_at = NULL
                    WHERE id = %s
                    """,
                    (next_status, session_row_id),
                )
                _log_admin_audit_tx(
                    cur,
                    category="important",
                    action="ADMIN_SESSION_UNRESTRICTED",
                    title=f"Unrestricted Admin {target_label}",
                    details=f"Removed restriction for {target_label}.",
                    target_label=target_label,
                )

            payload = _fetch_admin_sessions_payload(cur, current_session_id=current_session_id)
        conn.commit()
        return jsonify({"success": True, "action": action, **payload})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/admin-sessions/<int:session_row_id>/rename", methods=["POST"])
@admin_required
def admin_rename_session(session_row_id):
    """Renames an existing non-owner admin login session and syncs its display name (Owner Admin only)."""
    if not _is_owner_admin():
        return jsonify({"success": False, "error": f"Only {Config.OWNER_ADMIN_NAME} admin can edit admin login names."}), 403

    _, current_session_id = _get_admin_actor()
    data = request.get_json(silent=True) or {}
    raw_name = (data.get("admin_name") or data.get("admin_id") or "").strip()
    new_name = " ".join(raw_name.split())
    if len(new_name) < 2 or len(new_name) > 60:
        return jsonify({"success": False, "error": "Admin name must be between 2 and 60 characters."}), 400
    if any(ch in new_name for ch in ("<", ">", "\r", "\n", "\t")):
        return jsonify({"success": False, "error": "Admin name contains invalid characters."}), 400
    if new_name.lower() == Config.OWNER_ADMIN_NAME.lower():
        return jsonify(
            {"success": False, "error": f"Cannot assign Admin: {Config.OWNER_ADMIN_NAME} to another login."}
        ), 400

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM admin_sessions WHERE id = %s FOR UPDATE", (session_row_id,))
            target = cur.fetchone()
            if not target:
                conn.rollback()
                return jsonify({"success": False, "error": "Admin session record not found."}), 404

            target_sid = (target.get("session_id") or "").strip()
            if target_sid == current_session_id or int(target.get("is_owner") or 0) == 1:
                conn.rollback()
                return jsonify({"success": False, "error": f"Admin: {Config.OWNER_ADMIN_NAME} sessions cannot be renamed here."}), 400

            old_name = (target.get("admin_id") or f"Session #{session_row_id}").strip()
            if old_name != new_name:
                cur.execute(
                    "UPDATE admin_sessions SET admin_id = %s WHERE id = %s",
                    (new_name, session_row_id),
                )
                if target_sid:
                    cur.execute(
                        "UPDATE admin_audit_logs SET admin_name = %s WHERE admin_session_id = %s",
                        (new_name, target_sid),
                    )
                _log_admin_audit_tx(
                    cur,
                    category="important",
                    action="ADMIN_SESSION_RENAMED",
                    title=f"Renamed Admin {old_name} to {new_name}",
                    details=f"Updated display name for session {target.get('ip_address') or ''} ({target.get('browser_os') or ''}).".strip(),
                    target_label=new_name,
                )

            payload = _fetch_admin_sessions_payload(cur, current_session_id=current_session_id)
        conn.commit()
        return jsonify({"success": True, "old_name": old_name, "new_name": new_name, **payload})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/admin-sessions/restrict-all-others", methods=["POST"])
@admin_required
def admin_restrict_all_other_sessions():
    """Immediately restricts all currently active non-owner admin sessions."""
    if not _is_owner_admin():
        return jsonify({"success": False, "error": f"Only {Config.OWNER_ADMIN_NAME} admin can restrict admin sessions."}), 403

    owner_name, current_session_id = _get_admin_actor()
    utc_now = datetime.now(timezone.utc).replace(tzinfo=None)
    reason = f"Restricted by {owner_name} admin."

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE admin_sessions
                SET is_restricted = 1,
                    status = 'RESTRICTED',
                    restricted_reason = %s,
                    restricted_by = %s,
                    restricted_at = %s
                WHERE is_owner = 0
                  AND session_id != %s
                  AND is_restricted = 0
                  AND status = 'ACTIVE'
                """,
                (reason, owner_name[:100], utc_now, current_session_id),
            )
            affected_count = cur.rowcount
            _log_admin_audit_tx(
                cur,
                category="important",
                action="ADMIN_ALL_OTHERS_RESTRICTED",
                title="Restricted All Other Active Admin Sessions",
                details=f"Restricted {affected_count} active other admin session(s).",
            )
            payload = _fetch_admin_sessions_payload(cur, current_session_id=current_session_id)
        conn.commit()
        return jsonify({"success": True, "affected_count": affected_count, **payload})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/admin-sessions/toggle-lock", methods=["POST"])
@admin_required
def admin_toggle_other_logins_lock():
    """Toggles whether non-owner admins are blocked from logging in or accessing the panel."""
    if not _is_owner_admin():
        return jsonify({"success": False, "error": f"Only {Config.OWNER_ADMIN_NAME} admin can change admin access lock."}), 403

    owner_name, current_session_id = _get_admin_actor()
    utc_now = datetime.now(timezone.utc).replace(tzinfo=None)

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT setting_value FROM settings WHERE setting_key = 'restrict_other_admin_logins' LIMIT 1"
            )
            row = cur.fetchone()
            currently_locked = (
                str(row.get("setting_value") if row else "false").strip().lower()
                in ("1", "true", "yes", "on")
            )
            new_locked = not currently_locked
            new_val = "true" if new_locked else "false"
            cur.execute(
                """
                INSERT INTO settings (setting_key, setting_value)
                VALUES ('restrict_other_admin_logins', %s)
                ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
                """,
                (new_val,),
            )

            affected_count = 0
            if new_locked:
                cur.execute(
                    """
                    UPDATE admin_sessions
                    SET is_restricted = 1,
                        status = 'RESTRICTED',
                        restricted_reason = %s,
                        restricted_by = %s,
                        restricted_at = %s
                    WHERE is_owner = 0
                      AND session_id != %s
                      AND is_restricted = 0
                      AND status = 'ACTIVE'
                    """,
                    (
                        f"Other admin logins locked by {owner_name} admin.",
                        owner_name[:100],
                        utc_now,
                        current_session_id,
                    ),
                )
                affected_count = cur.rowcount

            _log_admin_audit_tx(
                cur,
                category="important",
                action="ADMIN_LOGINS_RESTRICTED" if new_locked else "ADMIN_LOGINS_ALLOWED",
                title=(
                    f"Restricted All Other Admin Logins ({owner_name} Only)"
                    if new_locked
                    else "Allowed Other Admin Logins"
                ),
                details=(
                    f"Blocked other admin logins and restricted {affected_count} active session(s)."
                    if new_locked
                    else "Other admins can sign in again."
                ),
            )
            payload = _fetch_admin_sessions_payload(cur, current_session_id=current_session_id)
        conn.commit()
        return jsonify({"success": True, "affected_count": affected_count, **payload})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/admin-sessions", methods=["DELETE"])
@admin_required
def admin_clear_sessions_history():
    """Clears historical admin login session records (preserving the current active owner session) with double verification."""
    if not _is_owner_admin():
        return jsonify({"success": False, "error": f"Only {Config.OWNER_ADMIN_NAME} admin can manage admin login logs."}), 403
    err_resp = _verify_double_delete_request("DELETE", "admin login session logs")
    if err_resp:
        return err_resp
    _, current_session_id = _get_admin_actor()
    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM admin_sessions WHERE session_id != %s", (current_session_id,))
            deleted_count = cur.rowcount
            _log_admin_audit_tx(
                cur,
                category="important",
                action="ADMIN_SESSION_LOGS_CLEARED",
                title="Cleared Admin Login Session Logs",
                details=f"Removed {deleted_count} historical admin login session record(s).",
            )
            payload = _fetch_admin_sessions_payload(cur, current_session_id=current_session_id)
        conn.commit()
        return jsonify({"success": True, "deleted_count": deleted_count, **payload})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


def _team_dept_identity_keys(team):
    keys = set()
    if team.get("college_id") is not None and team.get("department_id") is not None:
        keys.add(("id", int(team["college_id"]), int(team["department_id"])))
    col_norm = (team.get("college_name") or "").strip().lower()
    dept_norm = (team.get("department_name") or "").strip().lower()
    if col_norm and dept_norm:
        keys.add(("name", col_norm, dept_norm))
    return keys


def _approve_team_in_tx(cur, team, max_lot_state, seen_dept_keys=None):
    """Approves one team inside an open DB transaction, returning (lot_number, already_approved, conflict_msg)."""
    team_id = team["id"]
    if team["verification_status"] == "APPROVED" and team["lot_number"] is not None:
        return int(team["lot_number"]), True, None

    if seen_dept_keys is not None:
        for k in _team_dept_identity_keys(team):
            if k in seen_dept_keys:
                return None, False, (
                    f"{team['college_name']} ({team['department_name']}) appears more than once in the selected batch."
                )

    cur.execute(
        """
        SELECT id, lot_number FROM teams
        WHERE verification_status = 'APPROVED'
          AND id != %s
          AND (
              (%s IS NOT NULL AND %s IS NOT NULL AND college_id = %s AND department_id = %s)
              OR (LOWER(TRIM(college_name)) = %s AND LOWER(TRIM(department_name)) = %s)
          )
        LIMIT 1
        """,
        (
            team_id,
            team["college_id"],
            team["department_id"],
            team["college_id"],
            team["department_id"],
            (team["college_name"] or "").strip().lower(),
            (team["department_name"] or "").strip().lower(),
        ),
    )
    existing_approved = cur.fetchone()
    if existing_approved:
        return None, False, (
            f"{team['college_name']} ({team['department_name']}) is already approved "
            f"under Lot #{existing_approved['lot_number']}."
        )

    if max_lot_state[0] is None:
        cur.execute(
            "SELECT lot_number FROM teams WHERE lot_number IS NOT NULL ORDER BY lot_number DESC LIMIT 1 FOR UPDATE"
        )
        top_row = cur.fetchone()
        max_lot_state[0] = (
            int(top_row["lot_number"])
            if top_row and top_row["lot_number"] is not None
            else (Config.STARTING_LOT_NUMBER - 1)
        )

    lot_number = max(Config.STARTING_LOT_NUMBER, max_lot_state[0] + 1)
    max_lot_state[0] = lot_number

    cur.execute(
        """
        UPDATE teams
        SET lot_number = %s,
            verification_status = 'APPROVED',
            verified_at = NOW(),
            rejection_reason = NULL,
            receipt_verified = 1,
            receipt_verified_at = NOW()
        WHERE id = %s
        """,
        (lot_number, team_id),
    )
    _rename_team_ppt_by_lot(
        cur,
        team_id,
        lot_number,
        team["college_name"],
        team.get("ppt_path"),
        team.get("ppt_original_name"),
    )
    if seen_dept_keys is not None:
        seen_dept_keys.update(_team_dept_identity_keys(team))
    return lot_number, False, None


@app.route("/admin/api/teams/<int:team_id>/verify", methods=["POST"])
@admin_required
def admin_verify_team(team_id):
    """Approves a pending/rejected team, assigns the next sequential Lot Number, and unlocks events."""
    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM teams WHERE id = %s FOR UPDATE", (team_id,))
            team = cur.fetchone()
            if not team:
                conn.rollback()
                return jsonify({"success": False, "error": "Team not found."}), 404

            lot_number, already_approved, conflict_msg = _approve_team_in_tx(
                cur, team, max_lot_state=[None]
            )
            if conflict_msg:
                conn.rollback()
                return jsonify({"success": False, "error": conflict_msg}), 409
            if already_approved:
                conn.commit()
                return jsonify(
                    {
                        "success": True,
                        "lot_number": lot_number,
                    }
                )
            cur.execute("SELECT setting_key, setting_value FROM settings")
            settings_snapshot = {row["setting_key"]: row["setting_value"] for row in cur.fetchall()}
            participants_map = _fetch_participants_by_team_ids(cur, [team_id])
            _log_admin_audit_tx(
                cur,
                category="team",
                action="TEAM_APPROVED",
                title=f"Approved Team (Lot #{lot_number})",
                details=f"{team['college_name']} ({team['department_name']})",
                target_label=f"Lot #{lot_number}",
            )
        conn.commit()

        ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
        approved_at_str = ist_now.strftime("%d %b %Y, %I:%M %p IST")
        admin_panel_url = f"{_get_public_base_url()}/admin?tab=teams"
        approved_by = _get_admin_actor()[0]
        _send_admin_approval_email_async(
            settings_snapshot=settings_snapshot,
            approved_teams_data=[
                {
                    "lot_number": lot_number,
                    "college_name": team["college_name"],
                    "department_name": team["department_name"],
                    "participants": participants_map.get(team_id, []),
                }
            ],
            approved_at_str=approved_at_str,
            admin_panel_url=admin_panel_url,
            approved_by=approved_by,
        )
        return jsonify(
            {
                "success": True,
                "lot_number": lot_number,
            }
        )
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/teams/verify-bulk", methods=["POST"])
@admin_required
def admin_verify_teams_bulk():
    """Approves multiple selected teams atomically and assigns sequential Lot Numbers."""
    data = request.get_json(silent=True) or {}
    raw_ids = data.get("team_ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        return jsonify({"success": False, "error": "Please select at least one team to approve."}), 400

    team_ids = []
    seen_ids = set()
    for val in raw_ids:
        if isinstance(val, bool):
            continue
        try:
            tid = int(val)
        except (TypeError, ValueError):
            continue
        if tid > 0 and tid not in seen_ids:
            seen_ids.add(tid)
            team_ids.append(tid)

    if not team_ids:
        return jsonify({"success": False, "error": "No valid team IDs provided."}), 400

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            placeholders = ", ".join(["%s"] * len(team_ids))
            cur.execute(
                f"SELECT * FROM teams WHERE id IN ({placeholders}) ORDER BY created_at ASC, id ASC FOR UPDATE",
                tuple(team_ids),
            )
            selected_teams = cur.fetchall()
            if len(selected_teams) != len(team_ids):
                found_ids = {int(t["id"]) for t in selected_teams}
                missing = [str(tid) for tid in team_ids if tid not in found_ids]
                conn.rollback()
                return jsonify(
                    {
                        "success": False,
                        "error": f"Some selected teams were not found (IDs: {', '.join(missing)}). Please refresh and try again.",
                    }
                ), 404

            max_lot_state = [None]
            seen_dept_keys = set()
            approved_list = []

            for team in selected_teams:
                lot_number, already_approved, conflict_msg = _approve_team_in_tx(
                    cur,
                    team,
                    max_lot_state=max_lot_state,
                    seen_dept_keys=seen_dept_keys,
                )
                if conflict_msg:
                    conn.rollback()
                    return jsonify({"success": False, "error": f"Bulk approval stopped: {conflict_msg}"}), 409
                approved_list.append(
                    {
                        "team_id": team["id"],
                        "college_name": team["college_name"],
                        "department_name": team["department_name"],
                        "lot_number": lot_number,
                        "already_approved": already_approved,
                    }
                )

            newly_approved_ids = [t["team_id"] for t in approved_list if not t["already_approved"]]
            settings_snapshot = {}
            participants_map = {}
            if newly_approved_ids:
                cur.execute("SELECT setting_key, setting_value FROM settings")
                settings_snapshot = {row["setting_key"]: row["setting_value"] for row in cur.fetchall()}
                participants_map = _fetch_participants_by_team_ids(cur, newly_approved_ids)
                newly_items = [item for item in approved_list if not item["already_approved"]]
                lots_summary = ", ".join(
                    f"Lot #{item['lot_number']} ({item['college_name']})" for item in newly_items[:5]
                )
                if len(newly_items) > 5:
                    lots_summary += f" +{len(newly_items) - 5} more"
                _log_admin_audit_tx(
                    cur,
                    category="team",
                    action="TEAM_BULK_APPROVED",
                    title=f"Bulk Approved {len(newly_items)} Team(s)",
                    details=lots_summary,
                    target_label=f"{len(newly_items)} Team(s)",
                )

        conn.commit()

        if newly_approved_ids:
            ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
            approved_at_str = ist_now.strftime("%d %b %Y, %I:%M %p IST")
            admin_panel_url = f"{_get_public_base_url()}/admin?tab=teams"
            approved_teams_data = [
                {
                    "lot_number": item["lot_number"],
                    "college_name": item["college_name"],
                    "department_name": item["department_name"],
                    "participants": participants_map.get(item["team_id"], []),
                }
                for item in approved_list
                if not item["already_approved"]
            ]
            approved_by = _get_admin_actor()[0]
            _send_admin_approval_email_async(
                settings_snapshot=settings_snapshot,
                approved_teams_data=approved_teams_data,
                approved_at_str=approved_at_str,
                admin_panel_url=admin_panel_url,
                approved_by=approved_by,
            )

        return jsonify(
            {
                "success": True,
                "approved_count": len(approved_list),
                "approved_teams": approved_list,
            }
        )
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/teams/<int:team_id>/reject", methods=["POST"])
@admin_required
def admin_reject_team(team_id):
    data = request.get_json(silent=True) or {}
    reason = (data.get("reason") or "Details or payment receipt could not be verified.").strip()[:250]
    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, verification_status, college_name, department_name, leader_email FROM teams WHERE id = %s FOR UPDATE",
                (team_id,),
            )
            row = cur.fetchone()
            if not row:
                conn.rollback()
                return jsonify({"success": False, "error": "Team not found."}), 404
            if row["verification_status"] == "APPROVED":
                conn.rollback()
                return jsonify({"success": False, "error": "Approved teams with an assigned Lot Number cannot be rejected."}), 400
            cur.execute(
                """
                UPDATE teams
                SET verification_status = 'REJECTED',
                    rejection_reason = %s,
                    lot_number = NULL
                WHERE id = %s
                """,
                (reason, team_id),
            )
            cur.execute("SELECT setting_key, setting_value FROM settings")
            settings_snapshot = {r["setting_key"]: r["setting_value"] for r in cur.fetchall()}
            participants_map = _fetch_participants_by_team_ids(cur, [team_id])
            _log_admin_audit_tx(
                cur,
                category="team",
                action="TEAM_REJECTED",
                title=f"Rejected Team: {row['college_name']}",
                details=f"{row['department_name']} • Reason: {reason}",
                target_label=row["college_name"],
            )
        conn.commit()

        action_by = _get_admin_actor()[0]
        _send_admin_team_action_email_async(
            settings_snapshot=settings_snapshot,
            subject_title=f"Team Rejected: {row['college_name']} ({row['department_name']})",
            header_title="Team Rejected",
            header_color="#b91c1c",
            action_by=action_by,
            action_at_str=_format_ist_now(),
            detail_rows=[
                ("College", row["college_name"]),
                ("Department", row["department_name"]),
                ("Leader Email", row.get("leader_email") or ""),
                ("Rejection Reason", reason),
            ],
            participants=participants_map.get(team_id, []),
            admin_panel_url=f"{_get_public_base_url()}/admin?tab=verification",
            button_label="Open Verification Desk",
        )
        return jsonify({"success": True})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/teams/<int:team_id>", methods=["DELETE"])
@admin_required
def admin_delete_team(team_id):
    err_resp = _verify_double_delete_request("DELETE", "this team")
    if err_resp:
        return err_resp

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, lot_number, verification_status, college_name, department_name,
                       leader_email, payment_receipt_path, ppt_path
                FROM teams WHERE id = %s FOR UPDATE
                """,
                (team_id,),
            )
            row = cur.fetchone()
            if not row:
                conn.rollback()
                return jsonify({"success": False, "error": "Team not found."}), 404
            cur.execute("SELECT setting_key, setting_value FROM settings")
            settings_snapshot = {r["setting_key"]: r["setting_value"] for r in cur.fetchall()}
            participants_map = _fetch_participants_by_team_ids(cur, [team_id])
            lot_label = f"Lot #{row['lot_number']}" if row.get("lot_number") is not None else row["verification_status"]
            cur.execute("DELETE FROM teams WHERE id = %s", (team_id,))
            _log_admin_audit_tx(
                cur,
                category="team",
                action="TEAM_DELETED",
                title=f"Deleted Team ({lot_label})",
                details=f"{row['college_name']} ({row['department_name']})"
                + (f" • {row['leader_email']}" if row.get("leader_email") else ""),
                target_label=lot_label,
            )
        conn.commit()
        for p in (row["payment_receipt_path"], row["ppt_path"]):
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass

        action_by = _get_admin_actor()[0]
        _send_admin_team_action_email_async(
            settings_snapshot=settings_snapshot,
            subject_title=f"Team Deleted ({lot_label}): {row['college_name']} ({row['department_name']})",
            header_title=f"Team Deleted — {lot_label}",
            header_color="#b91c1c",
            action_by=action_by,
            action_at_str=_format_ist_now(),
            detail_rows=[
                ("Lot / Status", lot_label),
                ("College", row["college_name"]),
                ("Department", row["department_name"]),
                ("Leader Email", row.get("leader_email") or ""),
            ],
            participants=participants_map.get(team_id, []),
            admin_panel_url=f"{_get_public_base_url()}/admin?tab=teams",
            button_label="Open Admin Panel",
        )
        return jsonify({"success": True})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/teams/delete-all", methods=["DELETE", "POST"])
@admin_required
def admin_delete_all_teams():
    err_resp = _verify_double_delete_request("DELETE ALL TEAMS", "all teams")
    if err_resp:
        return err_resp

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, lot_number, verification_status, college_name, department_name,
                       payment_receipt_path, ppt_path
                FROM teams ORDER BY lot_number ASC, id ASC FOR UPDATE
                """
            )
            rows = cur.fetchall()
            if not rows:
                conn.rollback()
                return jsonify({"success": False, "error": "No teams found to delete."}), 404

            cur.execute("SELECT setting_key, setting_value FROM settings")
            settings_snapshot = {r["setting_key"]: r["setting_value"] for r in cur.fetchall()}
            deleted_count = len(rows)
            cur.execute("DELETE FROM teams")
            cur.execute(
                """
                UPDATE settings
                SET setting_value = ''
                WHERE setting_key IN ('overall_winner_team_id', 'overall_runner_team_id')
                """
            )
            _log_admin_audit_tx(
                cur,
                category="team",
                action="ALL_TEAMS_DELETED",
                title=f"Deleted All Teams ({deleted_count})",
                details=f"Permanently removed {deleted_count} team(s) across all statuses.",
                target_label="All Teams",
            )
        conn.commit()
        for row in rows:
            for p in (row.get("payment_receipt_path"), row.get("ppt_path")):
                if p and os.path.exists(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass

        action_by = _get_admin_actor()[0]
        _send_admin_team_action_email_async(
            settings_snapshot=settings_snapshot,
            subject_title=f"All Teams Deleted ({deleted_count} Teams)",
            header_title=f"All Teams Deleted ({deleted_count} Teams)",
            header_color="#b91c1c",
            action_by=action_by,
            action_at_str=_format_ist_now(),
            detail_rows=[("Total Teams Deleted", str(deleted_count))],
            teams_summary=rows,
            admin_panel_url=f"{_get_public_base_url()}/admin",
            button_label="Open Admin Panel",
        )
        return jsonify({"success": True, "deleted_count": deleted_count})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/qr-detect", methods=["POST"])
@admin_required
def admin_detect_qr():
    qr_file = request.files.get("qr_image")
    if not qr_file or not qr_file.filename:
        return jsonify({"success": False, "error": "Please select a QR image file."}), 400
    if not _allowed_file(qr_file.filename, Config.ALLOWED_QR_EXTENSIONS):
        return jsonify({"success": False, "error": "QR image must be PNG, JPG, JPEG, or WEBP."}), 400
    try:
        raw = qr_file.read()
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
        rect, detected = detect_qr_crop_box(img)
        return jsonify(
            {
                "success": True,
                "detected": detected,
                "width": img.width,
                "height": img.height,
                "crop_rect": list(rect),
            }
        )
    except Exception as exc:
        return jsonify({"success": False, "error": f"Could not process image: {exc}"}), 400


@app.route("/admin/api/qr-upload", methods=["POST", "DELETE"])
@admin_required
def admin_manage_qr():
    if request.method == "DELETE":
        err_resp = _verify_double_delete_request("DELETE", "the active Payment QR code")
        if err_resp:
            return err_resp
        if os.path.exists(Config.PAYMENT_QR_PATH):
            os.remove(Config.PAYMENT_QR_PATH)
        _record_admin_audit(
            category="important",
            action="QR_DELETED",
            title="Removed Payment QR Code",
            details="Deleted uploaded payment QR image.",
            target_label="Payment QR",
        )
        return jsonify({"success": True})

    qr_file = request.files.get("qr_image")
    if not qr_file or not qr_file.filename:
        return jsonify({"success": False, "error": "Please choose a QR image file to upload."}), 400
    if not _allowed_file(qr_file.filename, Config.ALLOWED_QR_EXTENSIONS):
        return jsonify({"success": False, "error": "QR image must be PNG, JPG, JPEG, or WEBP."}), 400

    crop_rect = None
    crop_raw = (request.form.get("crop_rect") or "").strip()
    if crop_raw:
        try:
            parsed = json.loads(crop_raw)
            if isinstance(parsed, list) and len(parsed) == 4:
                crop_rect = [float(v) for v in parsed]
        except ValueError:
            crop_rect = None

    try:
        raw = qr_file.read()
        out_buf, final_rect, detected = crop_qr_image(raw, crop_rect=crop_rect, output_size=512)
        with open(Config.PAYMENT_QR_PATH, "wb") as f:
            f.write(out_buf.read())

        decoded_upi_id = (request.form.get("upi_id") or "").strip()
        decoded_payee_name = (request.form.get("payee_name") or "").strip()
        decoded_upi_mc = (request.form.get("upi_mc") or "").strip()
        if decoded_upi_id or decoded_payee_name or decoded_upi_mc:
            s_conn = get_connection(autocommit=True)
            try:
                with s_conn.cursor() as cur:
                    updates = []
                    if decoded_upi_id:
                        updates.append(("payment_upi_id", decoded_upi_id))
                    if decoded_payee_name:
                        updates.append(("payment_payee_name", decoded_payee_name))
                    if decoded_upi_mc:
                        updates.append(("payment_upi_mc", decoded_upi_mc))
                    for sk, sv in updates:
                        cur.execute(
                            """
                            INSERT INTO settings (setting_key, setting_value)
                            VALUES (%s, %s)
                            ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
                            """,
                            (sk, sv),
                        )
            finally:
                s_conn.close()

        _, qr_ver = _payment_qr_info()
        _record_admin_audit(
            category="important",
            action="QR_UPLOADED",
            title="Updated Payment QR Code",
            details=(f"UPI ID: {decoded_upi_id}" if decoded_upi_id else "Uploaded / cropped new payment QR image."),
            target_label="Payment QR",
        )
        return jsonify(
            {
                "success": True,
                "detected": detected,
                "crop_rect": list(final_rect),
                "qr_url": url_for("serve_payment_qr", v=qr_ver),
                "upi_id": decoded_upi_id,
                "payee_name": decoded_payee_name,
                "upi_mc": decoded_upi_mc,
            }
        )
    except Exception as exc:
        return jsonify({"success": False, "error": f"QR crop/save failed: {exc}"}), 400


# ---------------- Admin APIs: Colleges & Departments ---------------- #


@app.route("/admin/api/colleges", methods=["POST"])
@admin_required
def admin_add_college():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"success": False, "error": "College name cannot be empty."}), 400
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO colleges (name) VALUES (%s)", (name,))
            new_id = cur.lastrowid
            _log_admin_audit_tx(
                cur,
                category="important",
                action="COLLEGE_ADDED",
                title=f"Added College: {name}",
                details="Added college to registration directory.",
                target_label=name,
            )
        return jsonify({"success": True, "college": {"id": new_id, "name": name}})
    except Exception as exc:
        return jsonify({"success": False, "error": f"Could not add college (maybe duplicate): {exc}"}), 400
    finally:
        conn.close()


@app.route("/admin/api/colleges/<int:college_id>", methods=["PUT", "DELETE"])
@admin_required
def admin_manage_college(college_id):
    if request.method == "DELETE":
        err_resp = _verify_double_delete_request("DELETE", "this college and its departments")
        if err_resp:
            return err_resp
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            if request.method == "PUT":
                data = request.get_json(silent=True) or {}
                name = (data.get("name") or "").strip()
                if not name:
                    return jsonify({"success": False, "error": "College name is required."}), 400
                cur.execute("SELECT name FROM colleges WHERE id = %s", (college_id,))
                old_row = cur.fetchone()
                old_name = old_row["name"] if old_row else f"ID #{college_id}"
                cur.execute("UPDATE colleges SET name = %s WHERE id = %s", (name, college_id))
                if old_name != name:
                    _log_admin_audit_tx(
                        cur,
                        category="important",
                        action="COLLEGE_UPDATED",
                        title=f"Renamed College",
                        details=f"'{old_name}' -> '{name}'",
                        target_label=name,
                    )
                return jsonify({"success": True})
            else:
                cur.execute("SELECT name FROM colleges WHERE id = %s", (college_id,))
                old_row = cur.fetchone()
                old_name = old_row["name"] if old_row else f"ID #{college_id}"
                cur.execute("DELETE FROM colleges WHERE id = %s", (college_id,))
                _log_admin_audit_tx(
                    cur,
                    category="important",
                    action="COLLEGE_DELETED",
                    title=f"Deleted College: {old_name}",
                    details="Removed college from registration directory.",
                    target_label=old_name,
                )
                return jsonify({"success": True})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    finally:
        conn.close()


@app.route("/admin/api/departments", methods=["POST"])
@admin_required
def admin_add_department():
    data = request.get_json(silent=True) or {}
    college_id = data.get("college_id")
    name = (data.get("name") or "").strip()
    if not college_id or not name:
        return jsonify({"success": False, "error": "College and department name are required."}), 400
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT name FROM colleges WHERE id = %s", (int(college_id),))
            col_row = cur.fetchone()
            col_label = col_row["name"] if col_row else f"College #{college_id}"
            cur.execute(
                "INSERT INTO departments (college_id, name) VALUES (%s, %s)",
                (int(college_id), name),
            )
            new_id = cur.lastrowid
            _log_admin_audit_tx(
                cur,
                category="important",
                action="DEPARTMENT_ADDED",
                title=f"Added Department: {name}",
                details=f"College: {col_label}",
                target_label=col_label,
            )
        return jsonify({"success": True, "department": {"id": new_id, "college_id": int(college_id), "name": name}})
    except Exception as exc:
        return jsonify({"success": False, "error": f"Could not add department: {exc}"}), 400
    finally:
        conn.close()


@app.route("/admin/api/departments/<int:dept_id>", methods=["PUT", "DELETE"])
@admin_required
def admin_manage_department(dept_id):
    if request.method == "DELETE":
        err_resp = _verify_double_delete_request("DELETE", "this department")
        if err_resp:
            return err_resp
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT d.name AS dept_name, c.name AS college_name
                FROM departments d
                LEFT JOIN colleges c ON c.id = d.college_id
                WHERE d.id = %s
                """,
                (dept_id,),
            )
            old_row = cur.fetchone()
            old_dept = old_row["dept_name"] if old_row else f"ID #{dept_id}"
            col_label = old_row["college_name"] if old_row and old_row.get("college_name") else "College"
            if request.method == "PUT":
                data = request.get_json(silent=True) or {}
                name = (data.get("name") or "").strip()
                if not name:
                    return jsonify({"success": False, "error": "Department name is required."}), 400
                cur.execute("UPDATE departments SET name = %s WHERE id = %s", (name, dept_id))
                if old_dept != name:
                    _log_admin_audit_tx(
                        cur,
                        category="important",
                        action="DEPARTMENT_UPDATED",
                        title=f"Renamed Department ({col_label})",
                        details=f"'{old_dept}' -> '{name}'",
                        target_label=name,
                    )
                return jsonify({"success": True})
            else:
                cur.execute("DELETE FROM departments WHERE id = %s", (dept_id,))
                _log_admin_audit_tx(
                    cur,
                    category="important",
                    action="DEPARTMENT_DELETED",
                    title=f"Deleted Department: {old_dept}",
                    details=f"Removed from {col_label}",
                    target_label=col_label,
                )
                return jsonify({"success": True})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    finally:
        conn.close()


# ---------------- Admin APIs: Events, Rules, Coordinators & Settings ---------------- #


def _make_unique_event_slug(cur, name, exclude_event_id=None):
    base = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-") or "event"
    base = base[:55]
    candidate = base
    suffix = 2
    while True:
        if exclude_event_id is not None:
            cur.execute(
                "SELECT id FROM events WHERE slug = %s AND id != %s",
                (candidate, exclude_event_id),
            )
        else:
            cur.execute("SELECT id FROM events WHERE slug = %s", (candidate,))
        if not cur.fetchone():
            return candidate
        candidate = f"{base[:50]}-{suffix}"
        suffix += 1


@app.route("/admin/api/events", methods=["POST"])
@admin_required
def admin_add_event():
    data = request.get_json(silent=True) or {}
    name = _normalize_name(data.get("name"))
    rules = (data.get("rules") or "").strip()
    venue = (data.get("venue") or "").strip()
    prelims_venue = (data.get("prelims_venue") or "").strip()
    prelims_timing = (data.get("prelims_timing") or "").strip()
    timing = (data.get("timing") or "").strip()
    coord_name = (data.get("coordinator_name") or "").strip()
    coord_phone = (data.get("coordinator_phone") or "").strip()
    requires_ppt = 1 if data.get("requires_ppt") else 0
    has_prelims = 1 if data.get("has_prelims") else 0

    if not name or len(name) < 2 or len(name) > 150:
        return jsonify({"success": False, "error": "Event title must be between 2 and 150 characters."}), 400

    try:
        max_participants = int(data.get("max_participants"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Max participants must be a valid whole number."}), 400
    if max_participants < 1 or max_participants > 20:
        return jsonify({"success": False, "error": "Max participants must be between 1 and 20."}), 400

    if not rules:
        return jsonify({"success": False, "error": "Event rules cannot be empty."}), 400

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM events WHERE LOWER(name) = %s", (name.lower(),))
            if cur.fetchone():
                conn.rollback()
                return jsonify({"success": False, "error": "An event with this title already exists."}), 400

            slug = _make_unique_event_slug(cur, name)
            cur.execute("SELECT COALESCE(MAX(display_order), 0) + 1 AS next_ord FROM events")
            next_ord = int(cur.fetchone()["next_ord"])

            cur.execute(
                """
                INSERT INTO events (
                  slug, name, max_participants, requires_ppt, has_prelims, rules,
                  venue, prelims_venue, prelims_timing, timing, coordinator_name, coordinator_phone, display_order
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    slug,
                    name,
                    max_participants,
                    requires_ppt,
                    has_prelims,
                    rules,
                    venue,
                    prelims_venue,
                    prelims_timing,
                    timing,
                    coord_name,
                    coord_phone,
                    next_ord,
                ),
            )
            new_id = cur.lastrowid
            _log_admin_audit_tx(
                cur,
                category="important",
                action="EVENT_ADDED",
                title=f"Added Event: {name}",
                details=f"Max participants: {max_participants}" + (f" • Venue: {venue}" if venue else ""),
                target_label=name,
            )
        conn.commit()
        return jsonify({"success": True, "event_id": new_id, "slug": slug})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/events/<int:event_id>", methods=["PUT", "DELETE"])
@admin_required
def admin_update_event(event_id):
    if request.method == "DELETE":
        err_resp = _verify_double_delete_request("DELETE", "this event")
        if err_resp:
            return err_resp
        conn = get_connection(autocommit=False)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id, name FROM events WHERE id = %s", (event_id,))
                ev = cur.fetchone()
                if not ev:
                    conn.rollback()
                    return jsonify({"success": False, "error": "Event not found."}), 404
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM event_registrations WHERE event_id = %s",
                    (event_id,),
                )
                reg_cnt = int(cur.fetchone()["cnt"])
                if reg_cnt > 0:
                    conn.rollback()
                    return jsonify(
                        {
                            "success": False,
                            "error": f"Cannot delete '{ev['name']}' because {reg_cnt} participant registration(s) already exist for it.",
                        }
                    ), 400
                cur.execute("DELETE FROM events WHERE id = %s", (event_id,))
                _log_admin_audit_tx(
                    cur,
                    category="important",
                    action="EVENT_DELETED",
                    title=f"Deleted Event: {ev['name']}",
                    details="Removed event from schedule.",
                    target_label=ev["name"],
                )
            conn.commit()
            return jsonify({"success": True})
        except Exception as exc:
            conn.rollback()
            return jsonify({"success": False, "error": str(exc)}), 500
        finally:
            conn.close()

    data = request.get_json(silent=True) or {}
    name = _normalize_name(data.get("name"))
    rules = (data.get("rules") or "").strip()
    venue = (data.get("venue") or "").strip()
    prelims_venue = (data.get("prelims_venue") or "").strip()
    prelims_timing = (data.get("prelims_timing") or "").strip()
    timing = (data.get("timing") or "").strip()
    coord_name = (data.get("coordinator_name") or "").strip()
    coord_phone = (data.get("coordinator_phone") or "").strip()
    requires_ppt = 1 if data.get("requires_ppt") else 0
    has_prelims = 1 if data.get("has_prelims") else 0

    if not name or len(name) < 2 or len(name) > 150:
        return jsonify({"success": False, "error": "Event title must be between 2 and 150 characters."}), 400

    try:
        max_participants = int(data.get("max_participants"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Max participants must be a valid whole number."}), 400
    if max_participants < 1 or max_participants > 20:
        return jsonify({"success": False, "error": "Max participants must be between 1 and 20."}), 400

    if not rules:
        return jsonify({"success": False, "error": "Event rules cannot be empty."}), 400

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM events WHERE id = %s", (event_id,))
            if not cur.fetchone():
                conn.rollback()
                return jsonify({"success": False, "error": "Event not found."}), 404

            cur.execute(
                "SELECT id FROM events WHERE LOWER(name) = %s AND id != %s",
                (name.lower(), event_id),
            )
            if cur.fetchone():
                conn.rollback()
                return jsonify({"success": False, "error": "Another event with this title already exists."}), 400

            cur.execute(
                """
                UPDATE events
                SET name = %s, max_participants = %s, requires_ppt = %s, has_prelims = %s,
                    rules = %s, venue = %s, prelims_venue = %s, prelims_timing = %s, timing = %s,
                    coordinator_name = %s, coordinator_phone = %s
                WHERE id = %s
                """,
                (
                    name,
                    max_participants,
                    requires_ppt,
                    has_prelims,
                    rules,
                    venue,
                    prelims_venue,
                    prelims_timing,
                    timing,
                    coord_name,
                    coord_phone,
                    event_id,
                ),
            )
            _log_admin_audit_tx(
                cur,
                category="important",
                action="EVENT_UPDATED",
                title=f"Updated Event: {name}",
                details=f"Updated rules, timing, venue, or coordinator details for {name}.",
                target_label=name,
            )
        conn.commit()
        return jsonify({"success": True})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/events/bulk-rules", methods=["PUT"])
@admin_required
def admin_bulk_update_event_rules():
    data = request.get_json(silent=True) or {}
    rules_items = data.get("rules")
    if isinstance(rules_items, dict):
        rules_items = [{"id": k, "rules": v} for k, v in rules_items.items()]
    if not isinstance(rules_items, list) or not rules_items:
        return jsonify({"success": False, "error": "No event rules provided."}), 400

    parsed_updates = []
    for item in rules_items:
        if not isinstance(item, dict) or not str(item.get("id", "")).isdigit():
            return jsonify({"success": False, "error": "Invalid event ID in rules update."}), 400
        ev_id = int(item["id"])
        rules_text = (item.get("rules") or "").strip()
        if not rules_text:
            return jsonify({"success": False, "error": "Event rules cannot be empty for any event."}), 400
        parsed_updates.append((ev_id, rules_text))

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            for ev_id, rules_text in parsed_updates:
                cur.execute("SELECT id FROM events WHERE id = %s", (ev_id,))
                if not cur.fetchone():
                    conn.rollback()
                    return jsonify({"success": False, "error": f"Event ID {ev_id} not found."}), 404
                cur.execute("UPDATE events SET rules = %s WHERE id = %s", (rules_text, ev_id))
            _log_admin_audit_tx(
                cur,
                category="important",
                action="EVENT_RULES_BULK_UPDATED",
                title=f"Updated Rules for {len(parsed_updates)} Event(s)",
                details="Bulk-updated event rules.",
                target_label="Event Rules",
            )
        conn.commit()
        return jsonify({"success": True, "updated_count": len(parsed_updates)})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/events/bulk-prelims", methods=["POST"])
@admin_required
def admin_bulk_toggle_prelims():
    data = request.get_json(silent=True) or {}
    enabled = 1 if data.get("enabled", True) else 0
    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE events SET has_prelims = %s", (enabled,))
            updated = cur.rowcount
            _log_admin_audit_tx(
                cur,
                category="important",
                action="EVENT_PRELIMS_TOGGLED",
                title=f"Prelims {'Enabled' if enabled else 'Disabled'} for All Events",
                details=f"Updated {updated} event(s).",
                target_label="All Events",
            )
        conn.commit()
        return jsonify({"success": True, "enabled": bool(enabled), "updated_count": updated})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/events/bulk", methods=["PUT"])
@admin_required
def admin_bulk_update_events():
    data = request.get_json(silent=True) or {}
    events_list = data.get("events")
    if not isinstance(events_list, list) or not events_list:
        return jsonify({"success": False, "error": "No events provided for update."}), 400

    parsed_events = []
    seen_names = set()
    for item in events_list:
        if not isinstance(item, dict) or not str(item.get("id", "")).isdigit():
            return jsonify({"success": False, "error": "Invalid event payload."}), 400
        ev_id = int(item["id"])
        name = _normalize_name(item.get("name"))
        rules = (item.get("rules") or "").strip()
        venue = (item.get("venue") or "").strip()
        prelims_venue = (item.get("prelims_venue") or "").strip()
        prelims_timing = (item.get("prelims_timing") or "").strip()
        timing = (item.get("timing") or "").strip()
        coord_name = (item.get("coordinator_name") or "").strip()
        coord_phone = (item.get("coordinator_phone") or "").strip()
        requires_ppt = 1 if item.get("requires_ppt") else 0
        has_prelims = 1 if item.get("has_prelims") else 0

        if not name or len(name) < 2 or len(name) > 150:
            return jsonify({"success": False, "error": "Every event title must be between 2 and 150 characters."}), 400
        if name.lower() in seen_names:
            return jsonify({"success": False, "error": f"Duplicate event title '{name}' is not allowed."}), 400
        seen_names.add(name.lower())

        try:
            max_participants = int(item.get("max_participants"))
        except (TypeError, ValueError):
            return jsonify({"success": False, "error": f"Max participants for '{name}' must be a valid whole number."}), 400
        if max_participants < 1 or max_participants > 20:
            return jsonify({"success": False, "error": f"Max participants for '{name}' must be between 1 and 20."}), 400
        if not rules:
            return jsonify({"success": False, "error": f"Event rules for '{name}' cannot be empty."}), 400

        parsed_events.append(
            (name, max_participants, requires_ppt, has_prelims, rules, venue, prelims_venue, prelims_timing, timing, coord_name, coord_phone, ev_id)
        )

    submitted_ids = [row[-1] for row in parsed_events]
    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            placeholders = ",".join(["%s"] * len(submitted_ids))
            cur.execute(
                f"SELECT id, name FROM events WHERE id NOT IN ({placeholders})",
                tuple(submitted_ids),
            )
            other_names = {r["name"].strip().lower() for r in cur.fetchall()}
            for row in parsed_events:
                if row[0].lower() in other_names:
                    conn.rollback()
                    return jsonify({"success": False, "error": f"Another event named '{row[0]}' already exists."}), 400
                cur.execute("SELECT id FROM events WHERE id = %s", (row[-1],))
                if not cur.fetchone():
                    conn.rollback()
                    return jsonify({"success": False, "error": f"Event ID {row[-1]} not found."}), 404

            for row in parsed_events:
                cur.execute(
                    """
                    UPDATE events
                    SET name = %s, max_participants = %s, requires_ppt = %s, has_prelims = %s,
                        rules = %s, venue = %s, prelims_venue = %s, prelims_timing = %s, timing = %s,
                        coordinator_name = %s, coordinator_phone = %s
                    WHERE id = %s
                    """,
                    row,
                )
            _log_admin_audit_tx(
                cur,
                category="important",
                action="EVENTS_BULK_UPDATED",
                title=f"Bulk Saved {len(parsed_events)} Event(s)",
                details="Saved updates across Events, Rules, Venues, Timings & Coordinators.",
                target_label=f"{len(parsed_events)} Events",
            )
        conn.commit()
        return jsonify({"success": True, "updated_count": len(parsed_events)})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/settings", methods=["PUT"])
@admin_required
def admin_update_settings():
    data = request.get_json(silent=True) or {}
    allowed_keys = {
        "event_title",
        "home_greeting_title",
        "home_venue",
        "home_display_date",
        "home_display_time",
        "home_invitation_message",
        "overall_rules",
        "payment_instructions",
        "payment_upi_id",
        "payment_payee_name",
        "payment_upi_mc",
        "event_date",
        "receipt_date",
        "valedictory_timing",
        "valedictory_venue",
        "event_coordinator_name",
        "event_coordinator_phone",
        "whatsapp_group_link",
        "mail_transport",
        "mail_api_key",
        "mail_webhook_url",
        "mail_webhook_secret",
        "smtp_host",
        "smtp_port",
        "smtp_username",
        "smtp_password",
        "smtp_from_name",
        "smtp_use_tls",
        "smtp_security",
        "mail_custom_subject",
        "mail_custom_body",
        "admin_notification_email",
        "admin_notification_email_2",
        "feedback_enabled",
        "overall_winner_team_id",
        "overall_runner_team_id",
        "winners_music_enabled",
        "hide_coordinator_in_reports",
        "hide_coordinator_in_team_login",
        "winners_music_volume",
    }
    if "winners_music_volume" in data:
        try:
            vol_val = int(float(data.get("winners_music_volume")))
        except (TypeError, ValueError):
            return jsonify({"success": False, "error": "Volume must be a number between 0 and 100."}), 400
        data["winners_music_volume"] = str(max(0, min(100, vol_val)))
    if "event_title" in data:
        ev_title = " ".join(str(data.get("event_title") or "").strip().split())
        if not ev_title or len(ev_title) < 2 or len(ev_title) > 80:
            return jsonify({"success": False, "error": "Competition / Symposium Title must be 2–80 characters."}), 400
        data["event_title"] = ev_title
    if "receipt_date" in data:
        r_date = " ".join(str(data.get("receipt_date") or "").strip().split()) or "07.01.2027"
        if len(r_date) > 40:
            return jsonify({"success": False, "error": "Receipt date must be 40 characters or fewer."}), 400
        data["receipt_date"] = r_date
    if "event_coordinator_name" in data:
        coord_name = " ".join(str(data.get("event_coordinator_name") or "").strip().split())
        if len(coord_name) > 150:
            return jsonify({"success": False, "error": "Event Coordinator Name must be 150 characters or fewer."}), 400
        data["event_coordinator_name"] = coord_name
    if "event_coordinator_phone" in data:
        coord_phone = " ".join(str(data.get("event_coordinator_phone") or "").strip().split())
        if len(coord_phone) > 40:
            return jsonify({"success": False, "error": "Event Coordinator Phone Number must be 40 characters or fewer."}), 400
        data["event_coordinator_phone"] = coord_phone
    for key, label in (
        ("admin_notification_email", "Admin Notification Email 1"),
        ("admin_notification_email_2", "Admin Notification Email 2"),
    ):
        if key in data:
            normalized, _, err_msg = _parse_valid_email_list(data.get(key), field_label=label)
            if err_msg:
                return jsonify({"success": False, "error": err_msg}), 400
            data[key] = normalized

    setting_labels = {
        "event_title": "Symposium Title",
        "home_greeting_title": "Home Greeting Title",
        "home_venue": "Home Venue",
        "home_display_date": "Home Display Date",
        "home_display_time": "Home Inauguration Time",
        "home_invitation_message": "Home Invitation Message",
        "overall_rules": "Overall Rules",
        "payment_instructions": "Payment Instructions",
        "payment_upi_id": "Payment UPI ID",
        "payment_payee_name": "Payment Payee Name",
        "payment_upi_mc": "Payment UPI MC",
        "event_date": "Event Date",
        "receipt_date": "Receipt Date",
        "valedictory_timing": "Valedictory Timing",
        "valedictory_venue": "Valedictory Venue",
        "event_coordinator_name": "Event Coordinator Name",
        "event_coordinator_phone": "Event Coordinator Phone Number",
        "whatsapp_group_link": "WhatsApp Group Link",
        "mail_transport": "Mail Transport",
        "mail_api_key": "Mail API Key",
        "mail_webhook_url": "Mail Webhook URL",
        "mail_webhook_secret": "Mail Webhook Secret",
        "smtp_host": "SMTP Host",
        "smtp_port": "SMTP Port",
        "smtp_username": "SMTP Username",
        "smtp_password": "SMTP Password",
        "smtp_from_name": "SMTP From Name",
        "smtp_use_tls": "SMTP TLS",
        "smtp_security": "SMTP Security",
        "mail_custom_subject": "Email Subject Template",
        "mail_custom_body": "Email Body Template",
        "admin_notification_email": "Admin Alert Email 1",
        "admin_notification_email_2": "Admin Alert Email 2",
        "feedback_enabled": "Feedback Permission",
        "overall_winner_team_id": "Overall Winner",
        "overall_runner_team_id": "Overall Runner-Up",
        "winners_music_enabled": "Winners Music Toggle",
        "winners_music_volume": "Winners Music Volume",
        "hide_coordinator_in_reports": "Hide Coordinator in Reports",
        "hide_coordinator_in_team_login": "Hide Coordinator in Team Login Page",
    }

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT setting_key, setting_value FROM settings")
            existing_settings = {r["setting_key"]: r["setting_value"] for r in cur.fetchall()}
            changed_labels = []
            for k, v in data.items():
                if k in allowed_keys:
                    new_val = str(v)
                    if existing_settings.get(k) != new_val:
                        changed_labels.append(setting_labels.get(k, k))
                    cur.execute(
                        """
                        INSERT INTO settings (setting_key, setting_value)
                        VALUES (%s, %s)
                        ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
                        """,
                        (k, new_val),
                    )
            if changed_labels:
                preview = ", ".join(changed_labels[:5])
                if len(changed_labels) > 5:
                    preview += f" (+{len(changed_labels) - 5} more)"
                _log_admin_audit_tx(
                    cur,
                    category="important",
                    action="SETTINGS_UPDATED",
                    title=f"Updated Settings: {preview}",
                    details=f"Modified fields: {', '.join(changed_labels)}",
                    target_label="Settings",
                )
        conn.commit()
        return jsonify({"success": True})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


def _upsert_setting(cur, key, value):
    cur.execute(
        """
        INSERT INTO settings (setting_key, setting_value)
        VALUES (%s, %s)
        ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
        """,
        (key, str(value)),
    )


@app.route("/admin/api/overall-winners", methods=["POST"])
@admin_required
def admin_save_overall_winners():
    data = request.get_json(silent=True) or {}
    winner_raw = str(data.get("overall_winner_team_id") or "").strip()
    runner_raw = str(data.get("overall_runner_team_id") or "").strip()

    if winner_raw and not winner_raw.isdigit():
        return jsonify({"success": False, "error": "Invalid Overall Winner selection."}), 400
    if runner_raw and not runner_raw.isdigit():
        return jsonify({"success": False, "error": "Invalid Overall Runner-Up selection."}), 400
    if winner_raw and runner_raw and winner_raw == runner_raw:
        return jsonify(
            {"success": False, "error": "Overall Winner and Overall Runner-Up cannot be the same Lot Number."}
        ), 400

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            winner_label = "None"
            runner_label = "None"
            for label, tid in (("Overall Winner", winner_raw), ("Overall Runner-Up", runner_raw)):
                if tid:
                    cur.execute(
                        "SELECT id, lot_number, college_name FROM teams WHERE id = %s AND verification_status = 'APPROVED'",
                        (int(tid),),
                    )
                    t_row = cur.fetchone()
                    if not t_row:
                        conn.rollback()
                        return jsonify({"success": False, "error": f"Selected {label} team is not approved."}), 400
                    formatted = f"Lot #{t_row['lot_number']} ({t_row['college_name']})"
                    if label == "Overall Winner":
                        winner_label = formatted
                    else:
                        runner_label = formatted
            _upsert_setting(cur, "overall_winner_team_id", winner_raw)
            _upsert_setting(cur, "overall_runner_team_id", runner_raw)
            _log_admin_audit_tx(
                cur,
                category="important",
                action="OVERALL_WINNERS_SAVED",
                title="Updated Overall Champions",
                details=f"Winner: {winner_label} | Runner-Up: {runner_label}",
                target_label="Overall Winners",
            )
        conn.commit()
        return jsonify({"success": True})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


def _toggle_coordinator_visibility(
    setting_key,
    checker_fn,
    audit_action,
    label_prefix,
):
    data = request.get_json(silent=True) or {}
    conn = get_connection(autocommit=False)
    try:
        settings = get_settings_dict(conn)
        current_hidden = checker_fn(settings)
        new_hidden = bool(data["disabled"]) if "disabled" in data else (not current_hidden)
        with conn.cursor() as cur:
            _upsert_setting(cur, setting_key, "true" if new_hidden else "false")
            _log_admin_audit_tx(
                cur,
                category="important",
                action=audit_action,
                title=f"{label_prefix} Coordinator {'Disabled' if new_hidden else 'Enabled'}",
                details=(
                    f"Coordinator display in {label_prefix} switched "
                    f"{'OFF (Hidden)' if new_hidden else 'ON (Visible)'}."
                ),
                target_label=label_prefix,
            )
        conn.commit()
        return jsonify({"success": True, setting_key: new_hidden})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/coordinator-reports-toggle", methods=["POST"])
@admin_required
def admin_toggle_coordinator_reports():
    return _toggle_coordinator_visibility(
        setting_key="hide_coordinator_in_reports",
        checker_fn=_is_coordinator_hidden_in_reports,
        audit_action="COORDINATOR_REPORTS_TOGGLED",
        label_prefix="Staff Reports",
    )


@app.route("/admin/api/coordinator-team-login-toggle", methods=["POST"])
@admin_required
def admin_toggle_coordinator_team_login():
    return _toggle_coordinator_visibility(
        setting_key="hide_coordinator_in_team_login",
        checker_fn=_is_coordinator_hidden_in_team_login,
        audit_action="COORDINATOR_TEAM_LOGIN_TOGGLED",
        label_prefix="Team Login Page",
    )


@app.route("/admin/api/team-login-toggle", methods=["POST"])
@admin_required
def admin_toggle_team_login():
    data = request.get_json(silent=True) or {}
    conn = get_connection(autocommit=False)
    try:
        settings = get_settings_dict(conn)
        current_disabled = _is_team_login_disabled(settings)
        if "disabled" in data:
            new_disabled = bool(data["disabled"])
        else:
            new_disabled = not current_disabled
        with conn.cursor() as cur:
            _upsert_setting(cur, "team_login_disabled", "true" if new_disabled else "false")
            _log_admin_audit_tx(
                cur,
                category="important",
                action="TEAM_LOGIN_TOGGLED",
                title=f"Team Login {'Disabled' if new_disabled else 'Enabled'}",
                details=f"Team login portal switched {'OFF (Disabled)' if new_disabled else 'ON (Enabled)'}.",
                target_label="Team Login",
            )
        conn.commit()
        return jsonify({"success": True, "team_login_disabled": new_disabled})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/winners-music", methods=["POST", "DELETE"])
@admin_required
def admin_manage_winners_music():
    if request.method == "DELETE":
        err_resp = _verify_double_delete_request("DELETE", "the Winners Page background music")
        if err_resp:
            return err_resp
    conn = get_connection(autocommit=False)
    try:
        settings = get_settings_dict(conn)
        old_fname = os.path.basename((settings.get("winners_music_filename") or "").strip())

        if request.method == "DELETE":
            if old_fname:
                old_path = os.path.join(Config.MUSIC_UPLOAD_FOLDER, old_fname)
                if os.path.isfile(old_path):
                    try:
                        os.remove(old_path)
                    except OSError:
                        pass
            with conn.cursor() as cur:
                _upsert_setting(cur, "winners_music_filename", "")
                _upsert_setting(cur, "winners_music_original_name", "")
                _log_admin_audit_tx(
                    cur,
                    category="important",
                    action="WINNERS_MUSIC_DELETED",
                    title="Removed Winners Background Music",
                    details="Deleted uploaded winners announcement music.",
                    target_label="Winners Music",
                )
            conn.commit()
            return jsonify({"success": True})

        music_file = request.files.get("music_file")
        if not music_file or not music_file.filename:
            conn.rollback()
            return jsonify({"success": False, "error": "Please select an audio file to upload."}), 400
        if not _allowed_file(music_file.filename, Config.ALLOWED_AUDIO_EXTENSIONS):
            conn.rollback()
            return jsonify(
                {"success": False, "error": "Audio file must be MP3, WAV, OGG, M4A, AAC, or WEBM."}
            ), 400

        orig_name = secure_filename(music_file.filename) or "winners_music.mp3"
        ext = orig_name.rsplit(".", 1)[1].lower() if "." in orig_name else "mp3"
        new_fname = f"winners_bg_{uuid.uuid4().hex}.{ext}"
        new_path = os.path.join(Config.MUSIC_UPLOAD_FOLDER, new_fname)
        music_file.save(new_path)

        if old_fname:
            old_path = os.path.join(Config.MUSIC_UPLOAD_FOLDER, old_fname)
            if os.path.isfile(old_path):
                try:
                    os.remove(old_path)
                except OSError:
                    pass

        with conn.cursor() as cur:
            _upsert_setting(cur, "winners_music_filename", new_fname)
            _upsert_setting(cur, "winners_music_original_name", music_file.filename.strip()[:255] or orig_name)
            _log_admin_audit_tx(
                cur,
                category="important",
                action="WINNERS_MUSIC_UPLOADED",
                title="Uploaded Winners Background Music",
                details=f"File: {music_file.filename.strip()[:255] or orig_name}",
                target_label="Winners Music",
            )
        conn.commit()
        _, _, music_ver = _winners_music_info({"winners_music_filename": new_fname})
        return jsonify(
            {
                "success": True,
                "original_name": music_file.filename.strip()[:255] or orig_name,
                "music_url": url_for("serve_winners_music", v=music_ver),
            }
        )
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/winners-music/toggle", methods=["POST"])
@admin_required
def admin_toggle_winners_music():
    data = request.get_json(silent=True) or {}
    conn = get_connection(autocommit=False)
    try:
        settings = get_settings_dict(conn)
        current_enabled = _is_winners_music_enabled(settings)
        if "enabled" in data:
            new_enabled = bool(data["enabled"])
        else:
            new_enabled = not current_enabled
        with conn.cursor() as cur:
            _upsert_setting(cur, "winners_music_enabled", "true" if new_enabled else "false")
            _log_admin_audit_tx(
                cur,
                category="important",
                action="WINNERS_MUSIC_TOGGLED",
                title=f"Winners Music {'Enabled' if new_enabled else 'Disabled'}",
                details=f"Public winners background music set to {'ON' if new_enabled else 'OFF'}.",
                target_label="Winners Music",
            )
        conn.commit()
        return jsonify({"success": True, "winners_music_enabled": new_enabled})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/symposium/shutdown", methods=["POST"])
@admin_required
def admin_shutdown_symposium():
    data = request.get_json(silent=True) or {}
    confirm_phrase = (data.get("confirm_phrase") or "").strip().upper()
    if confirm_phrase != "SHUTDOWN":
        return jsonify(
            {
                "success": False,
                "error": "Double verification failed. Please type SHUTDOWN exactly to end the competition.",
            }
        ), 400

    disable_team_login = bool(data.get("disable_team_login", False))
    winner_raw = str(data.get("overall_winner_team_id") or "").strip() if "overall_winner_team_id" in data else None
    runner_raw = str(data.get("overall_runner_team_id") or "").strip() if "overall_runner_team_id" in data else None

    if winner_raw and not winner_raw.isdigit():
        return jsonify({"success": False, "error": "Invalid Overall Winner selection."}), 400
    if runner_raw and not runner_raw.isdigit():
        return jsonify({"success": False, "error": "Invalid Overall Runner-Up selection."}), 400
    if winner_raw and runner_raw and winner_raw == runner_raw:
        return jsonify(
            {"success": False, "error": "Overall Winner and Overall Runner-Up cannot be the same Lot Number."}
        ), 400

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            if winner_raw is not None:
                if winner_raw:
                    cur.execute(
                        "SELECT id FROM teams WHERE id = %s AND verification_status = 'APPROVED'",
                        (int(winner_raw),),
                    )
                    if not cur.fetchone():
                        conn.rollback()
                        return jsonify({"success": False, "error": "Selected Overall Winner is not an approved team."}), 400
                _upsert_setting(cur, "overall_winner_team_id", winner_raw)
            if runner_raw is not None:
                if runner_raw:
                    cur.execute(
                        "SELECT id FROM teams WHERE id = %s AND verification_status = 'APPROVED'",
                        (int(runner_raw),),
                    )
                    if not cur.fetchone():
                        conn.rollback()
                        return jsonify({"success": False, "error": "Selected Overall Runner-Up is not an approved team."}), 400
                _upsert_setting(cur, "overall_runner_team_id", runner_raw)

            _upsert_setting(cur, "eyis_ended", "true")
            _upsert_setting(cur, "eyis_ended_at", datetime.now().strftime("%d %b %Y, %I:%M %p"))
            _upsert_setting(cur, "event_started", "false")
            _upsert_setting(cur, "show_results", "false")
            if disable_team_login:
                _upsert_setting(cur, "team_login_disabled", "true")
            _log_admin_audit_tx(
                cur,
                category="important",
                action="COMPETITION_SHUTDOWN",
                title="Competition Shut Down (Ended)",
                details=f"Symposium marked ended • Team Login Disabled: {'Yes' if disable_team_login else 'No'}",
                target_label="Competition Control",
            )
        conn.commit()
        return jsonify(
            {
                "success": True,
                "eyis_ended": True,
                "show_results": False,
                "team_login_disabled": disable_team_login,
            }
        )
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/symposium/show-results", methods=["POST"])
@admin_required
def admin_toggle_show_results():
    data = request.get_json(silent=True) or {}
    conn = get_connection(autocommit=False)
    try:
        settings = get_settings_dict(conn)
        if "show_results" in data:
            new_state = bool(data.get("show_results"))
        else:
            new_state = not _is_show_results_enabled(settings)

        if new_state and not _is_eyis_ended(settings):
            conn.rollback()
            return jsonify(
                {
                    "success": False,
                    "error": "Please shut down the event first before enabling Show Results.",
                }
            ), 400

        with conn.cursor() as cur:
            _upsert_setting(cur, "show_results", "true" if new_state else "false")
            _log_admin_audit_tx(
                cur,
                category="important",
                action="SHOW_RESULTS_TOGGLED",
                title=f"Public Results {'Published (ON)' if new_state else 'Hidden (OFF)'}",
                details=f"Overall & Event Winners public display switched {'ON' if new_state else 'OFF'}.",
                target_label="Results Visibility",
            )
        conn.commit()
        return jsonify({"success": True, "show_results": new_state})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/symposium/start-event", methods=["POST"])
@admin_required
def admin_toggle_start_event():
    data = request.get_json(silent=True) or {}
    conn = get_connection(autocommit=False)
    try:
        settings = get_settings_dict(conn)
        if "started" in data:
            new_state = bool(data.get("started"))
        else:
            new_state = not _is_event_started(settings)

        with conn.cursor() as cur:
            _upsert_setting(cur, "event_started", "true" if new_state else "false")
            if new_state:
                _upsert_setting(cur, "eyis_ended", "false")
                _upsert_setting(cur, "show_results", "false")
            _log_admin_audit_tx(
                cur,
                category="important",
                action="EVENT_LIVE_TOGGLED",
                title=f"Event Live Status: {'Started' if new_state else 'Stopped'}",
                details=f"Symposium live mode switched {'ON' if new_state else 'OFF'}.",
                target_label="Competition Control",
            )
        conn.commit()
        return jsonify(
            {
                "success": True,
                "event_started": new_state,
                "eyis_ended": False if new_state else _is_eyis_ended(settings),
            }
        )
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/symposium/reopen", methods=["POST"])
@admin_required
def admin_reopen_symposium():
    data = request.get_json(silent=True) or {}
    enable_team_login = bool(data.get("enable_team_login", True))
    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            _upsert_setting(cur, "eyis_ended", "false")
            _upsert_setting(cur, "event_started", "false")
            _upsert_setting(cur, "show_results", "false")
            if enable_team_login:
                _upsert_setting(cur, "team_login_disabled", "false")
            _log_admin_audit_tx(
                cur,
                category="important",
                action="COMPETITION_REOPENED",
                title="Reopened Competition",
                details=f"Registrations reopened • Team Login Enabled: {'Yes' if enable_team_login else 'No'}",
                target_label="Competition Control",
            )
        conn.commit()
        return jsonify({"success": True, "eyis_ended": False, "event_started": False, "show_results": False})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/feedback/permission", methods=["POST"])
@admin_required
def admin_toggle_feedback_permission():
    data = request.get_json(silent=True) or {}
    conn = get_connection(autocommit=False)
    try:
        settings = get_settings_dict(conn)
        current = _is_feedback_enabled(settings)
        if "enabled" in data:
            new_state = bool(data["enabled"])
        else:
            new_state = not current
        val_str = "true" if new_state else "false"
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO settings (setting_key, setting_value)
                VALUES ('feedback_enabled', %s)
                ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
                """,
                (val_str,),
            )
            _log_admin_audit_tx(
                cur,
                category="important",
                action="FEEDBACK_PERMISSION_TOGGLED",
                title=f"Team Feedback Form {'Enabled (ON)' if new_state else 'Disabled (OFF)'}",
                details=f"Team feedback submission permission set to {'ON' if new_state else 'OFF'}.",
                target_label="Feedback",
            )
        conn.commit()
        return jsonify({"success": True, "feedback_enabled": new_state})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/feedback/<int:feedback_id>", methods=["DELETE"])
@admin_required
def admin_delete_feedback(feedback_id):
    err_resp = _verify_double_delete_request("DELETE", "this feedback entry")
    if err_resp:
        return err_resp
    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM event_feedback WHERE id = %s", (feedback_id,))
            deleted = cur.rowcount
            if deleted:
                _log_admin_audit_tx(
                    cur,
                    category="important",
                    action="FEEDBACK_DELETED",
                    title="Deleted Event Feedback Entry",
                    details=f"Removed event feedback ID #{feedback_id}.",
                    target_label="Feedback",
                )
        conn.commit()
        if not deleted:
            return jsonify({"success": False, "error": "Feedback entry not found."}), 404
        return jsonify({"success": True})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/general-feedback/<int:gf_id>", methods=["DELETE"])
@admin_required
def admin_delete_general_feedback(gf_id):
    err_resp = _verify_double_delete_request("DELETE", "this general feedback entry")
    if err_resp:
        return err_resp
    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM general_feedback WHERE id = %s", (gf_id,))
            deleted = cur.rowcount
            if deleted:
                _log_admin_audit_tx(
                    cur,
                    category="important",
                    action="GENERAL_FEEDBACK_DELETED",
                    title="Deleted General Feedback Entry",
                    details=f"Removed general feedback ID #{gf_id}.",
                    target_label="Feedback",
                )
        conn.commit()
        if not deleted:
            return jsonify({"success": False, "error": "General feedback entry not found."}), 404
        return jsonify({"success": True})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


# ---------------- Admin APIs: Edit Team Participant Names & File Downloads ---------------- #


@app.route("/admin/api/registrations/<int:reg_id>", methods=["PUT"])
@admin_required
def admin_update_participant_name(reg_id):
    data = request.get_json(silent=True) or {}
    new_name = _normalize_name(data.get("participant_name"))
    if not _validate_participant_name(new_name):
        return jsonify(
            {"success": False, "error": "Participant name must contain letters and spaces only."}
        ), 400

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT er.team_id, er.participant_name AS old_name, e.name AS event_name,
                       t.lot_number, t.verification_status, t.college_name, t.department_name
                FROM event_registrations er
                JOIN events e ON e.id = er.event_id
                JOIN teams t ON t.id = er.team_id
                WHERE er.id = %s
                """,
                (reg_id,),
            )
            row = cur.fetchone()
            if not row:
                conn.rollback()
                return jsonify({"success": False, "error": "Registration entry not found."}), 404
            team_id = row["team_id"]
            old_name = row["old_name"]

            cur.execute(
                "UPDATE event_registrations SET participant_name = %s WHERE id = %s",
                (new_name, reg_id),
            )
            cur.execute("SELECT COUNT(*) AS cnt FROM event_registrations WHERE team_id = %s", (team_id,))
            unique_count = int(cur.fetchone()["cnt"])
            cur.execute(
                "UPDATE teams SET unique_participant_count = %s WHERE id = %s",
                (unique_count, team_id),
            )
            settings_snapshot = {}
            if old_name != new_name:
                cur.execute("SELECT setting_key, setting_value FROM settings")
                settings_snapshot = {r["setting_key"]: r["setting_value"] for r in cur.fetchall()}
                lot_lbl = f"Lot #{row['lot_number']}" if row.get("lot_number") is not None else row["verification_status"]
                _log_admin_audit_tx(
                    cur,
                    category="team",
                    action="PARTICIPANT_RENAMED",
                    title=f"Updated Participant Name ({lot_lbl})",
                    details=f"{row['college_name']} • {row['event_name']}: '{old_name}' -> '{new_name}'",
                    target_label=lot_lbl,
                )
        conn.commit()

        if old_name != new_name:
            lot_label = f"Lot #{row['lot_number']}" if row.get("lot_number") is not None else row["verification_status"]
            action_by = _get_admin_actor()[0]
            target_tab = "teams" if row["verification_status"] == "APPROVED" else "verification"
            _send_admin_team_action_email_async(
                settings_snapshot=settings_snapshot,
                subject_title=f"Participant Name Updated ({lot_label}): {row['college_name']}",
                header_title=f"Team Modified — Participant Name ({lot_label})",
                header_color="#1d4ed8",
                action_by=action_by,
                action_at_str=_format_ist_now(),
                detail_rows=[
                    ("Lot / Status", lot_label),
                    ("College", row["college_name"]),
                    ("Department", row["department_name"]),
                    ("Event", row["event_name"]),
                    ("Previous Name", old_name),
                    ("Updated Name", new_name),
                ],
                admin_panel_url=f"{_get_public_base_url()}/admin?tab={target_tab}",
                button_label="Open Admin Panel",
            )
        return jsonify({"success": True, "participant_name": new_name, "unique_participant_count": unique_count})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/teams/<int:team_id>/college-department", methods=["PUT"])
@admin_required
def admin_update_team_college_dept(team_id):
    data = request.get_json(silent=True) or {}
    college_name = _normalize_name(data.get("college_name"))
    department_name = _normalize_name(data.get("department_name"))

    if not college_name or len(college_name) < 3 or len(college_name) > 255:
        return jsonify(
            {"success": False, "error": "College name must be between 3 and 255 characters."}
        ), 400
    if not department_name or len(department_name) < 2 or len(department_name) > 255:
        return jsonify(
            {"success": False, "error": "Department name must be between 2 and 255 characters."}
        ), 400

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, verification_status, lot_number, college_name, department_name,
                       ppt_path, ppt_original_name
                FROM teams WHERE id = %s FOR UPDATE
                """,
                (team_id,),
            )
            team = cur.fetchone()
            if not team:
                conn.rollback()
                return jsonify({"success": False, "error": "Team not found."}), 404
            old_college = team["college_name"]
            old_dept = team["department_name"]

            cur.execute(
                "SELECT id FROM colleges WHERE LOWER(TRIM(name)) = %s LIMIT 1",
                (college_name.lower(),),
            )
            matched_college = cur.fetchone()
            new_college_id = matched_college["id"] if matched_college else None
            new_dept_id = None
            if new_college_id is not None:
                cur.execute(
                    """
                    SELECT id FROM departments
                    WHERE college_id = %s AND LOWER(TRIM(name)) = %s
                    LIMIT 1
                    """,
                    (new_college_id, department_name.lower()),
                )
                matched_dept = cur.fetchone()
                if matched_dept:
                    new_dept_id = matched_dept["id"]

            if team["verification_status"] == "APPROVED":
                cur.execute(
                    """
                    SELECT id, lot_number FROM teams
                    WHERE verification_status = 'APPROVED'
                      AND id != %s
                      AND (
                          (%s IS NOT NULL AND %s IS NOT NULL AND college_id = %s AND department_id = %s)
                          OR (LOWER(TRIM(college_name)) = %s AND LOWER(TRIM(department_name)) = %s)
                      )
                    LIMIT 1
                    """,
                    (
                        team_id,
                        new_college_id,
                        new_dept_id,
                        new_college_id,
                        new_dept_id,
                        college_name.lower(),
                        department_name.lower(),
                    ),
                )
                conflict = cur.fetchone()
                if conflict:
                    conn.rollback()
                    return jsonify(
                        {
                            "success": False,
                            "error": (
                                f"{college_name} ({department_name}) is already registered and approved "
                                f"under Lot #{conflict['lot_number']}."
                            ),
                        }
                    ), 409

            cur.execute(
                """
                UPDATE teams
                SET college_id = %s,
                    college_name = %s,
                    department_id = %s,
                    department_name = %s
                WHERE id = %s
                """,
                (new_college_id, college_name, new_dept_id, department_name, team_id),
            )
            if team.get("lot_number") is not None and team.get("ppt_path"):
                _rename_team_ppt_by_lot(
                    cur,
                    team_id,
                    team["lot_number"],
                    college_name,
                    team.get("ppt_path"),
                    team.get("ppt_original_name"),
                )
            changed = (old_college != college_name) or (old_dept != department_name)
            settings_snapshot = {}
            participants_map = {}
            if changed:
                cur.execute("SELECT setting_key, setting_value FROM settings")
                settings_snapshot = {r["setting_key"]: r["setting_value"] for r in cur.fetchall()}
                participants_map = _fetch_participants_by_team_ids(cur, [team_id])
                lot_lbl = f"Lot #{team['lot_number']}" if team.get("lot_number") is not None else team["verification_status"]
                _log_admin_audit_tx(
                    cur,
                    category="team",
                    action="TEAM_COLLEGE_DEPT_UPDATED",
                    title=f"Updated Team College / Dept ({lot_lbl})",
                    details=f"College: '{old_college}' -> '{college_name}' | Dept: '{old_dept}' -> '{department_name}'",
                    target_label=lot_lbl,
                )
        conn.commit()

        if changed:
            lot_label = f"Lot #{team['lot_number']}" if team.get("lot_number") is not None else team["verification_status"]
            action_by = _get_admin_actor()[0]
            target_tab = "teams" if team["verification_status"] == "APPROVED" else "verification"
            _send_admin_team_action_email_async(
                settings_snapshot=settings_snapshot,
                subject_title=f"College / Department Updated ({lot_label}): {college_name}",
                header_title=f"Team Modified — College / Department ({lot_label})",
                header_color="#1d4ed8",
                action_by=action_by,
                action_at_str=_format_ist_now(),
                detail_rows=[
                    ("Lot / Status", lot_label),
                    ("Previous College", old_college),
                    ("Updated College", college_name),
                    ("Previous Department", old_dept),
                    ("Updated Department", department_name),
                ],
                participants=participants_map.get(team_id, []),
                admin_panel_url=f"{_get_public_base_url()}/admin?tab={target_tab}",
                button_label="Open Admin Panel",
            )
        return jsonify(
            {
                "success": True,
                "team_id": team_id,
                "college_name": college_name,
                "department_name": department_name,
            }
        )
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/files/receipt/<int:team_id>")
@admin_required
def admin_download_receipt(team_id):
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT payment_receipt_path, payment_receipt_original_name FROM teams WHERE id = %s",
                (team_id,),
            )
            row = cur.fetchone()
    finally:
        conn.close()
    if not row or not row["payment_receipt_path"] or not os.path.exists(row["payment_receipt_path"]):
        return "Receipt file not found.", 404
    return send_file(
        row["payment_receipt_path"],
        as_attachment=False,
        download_name=row["payment_receipt_original_name"],
    )


@app.route("/admin/files/ppt/<int:team_id>")
@admin_required
def admin_download_ppt(team_id):
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT lot_number, college_name, ppt_path, ppt_original_name FROM teams WHERE id = %s",
                (team_id,),
            )
            row = cur.fetchone()
    finally:
        conn.close()
    if not row or not row["ppt_path"] or not os.path.exists(row["ppt_path"]):
        return "Presentation file not found.", 404
    orig_name = row["ppt_original_name"] or os.path.basename(row["ppt_path"])
    ext = orig_name.rsplit(".", 1)[1].lower() if "." in orig_name else "pptx"
    if row["lot_number"] is not None:
        dl_name = f"Lot_{row['lot_number']}_{_safe_zip_part(row['college_name'])}.{ext}"
    else:
        dl_name = orig_name
    return send_file(
        row["ppt_path"],
        as_attachment=True,
        download_name=dl_name,
    )


@app.route("/admin/api/teams/<int:team_id>/upload-ppt", methods=["POST"])
@admin_required
def admin_upload_team_ppt(team_id):
    """Allows Admin to manually upload (or replace) a team's PPT file, renamed by Lot Number."""
    ppt_file = request.files.get("paper_ppt")
    if not ppt_file or not ppt_file.filename:
        return jsonify({"success": False, "error": "Please select a .ppt or .pptx file to upload."}), 400
    if not _allowed_file(ppt_file.filename, Config.ALLOWED_PPT_EXTENSIONS):
        return jsonify({"success": False, "error": "Presentation file must be in .ppt or .pptx format."}), 400
    if _exceeds_max_file_size(ppt_file):
        return jsonify({"success": False, "error": "Presentation file must be 15 MB or less."}), 400

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, lot_number, verification_status, college_name, department_name, ppt_path
                FROM teams WHERE id = %s FOR UPDATE
                """,
                (team_id,),
            )
            team = cur.fetchone()
            if not team:
                conn.rollback()
                return jsonify({"success": False, "error": "Team not found."}), 404

            had_old_ppt = bool(team.get("ppt_path"))
            ppt_disk_path, ppt_orig = _save_team_ppt_file(
                ppt_file,
                lot_number=team.get("lot_number"),
                college_name=team["college_name"],
                team_id=team_id,
                old_path=team.get("ppt_path"),
            )
            cur.execute(
                "UPDATE teams SET ppt_path = %s, ppt_original_name = %s WHERE id = %s",
                (ppt_disk_path, ppt_orig, team_id),
            )
            cur.execute("SELECT setting_key, setting_value FROM settings")
            settings_snapshot = {r["setting_key"]: r["setting_value"] for r in cur.fetchall()}
            participants_map = _fetch_participants_by_team_ids(cur, [team_id])
            lot_lbl = f"Lot #{team['lot_number']}" if team.get("lot_number") is not None else f"Team #{team_id}"
            _log_admin_audit_tx(
                cur,
                category="team",
                action="TEAM_PPT_UPLOADED",
                title=f"Uploaded / Replaced PPT ({lot_lbl})",
                details=f"{team['college_name']} • File: {ppt_orig}",
                target_label=lot_lbl,
                admin_name="Team Request",
                admin_session_id=f"team-ppt-{team_id}",
            )
        conn.commit()

        action_label = "Replaced" if had_old_ppt else "Uploaded"
        action_by = _get_admin_actor()[0]
        target_tab = "teams" if team.get("verification_status") == "APPROVED" else "verification"
        _send_admin_team_action_email_async(
            settings_snapshot=settings_snapshot,
            subject_title=f"Team PPT {action_label} ({lot_lbl}): {team['college_name']}",
            header_title=f"Team Modified — PPT {action_label} ({lot_lbl})",
            header_color="#1d4ed8",
            action_by=action_by,
            action_at_str=_format_ist_now(),
            detail_rows=[
                ("Lot / Status", lot_lbl),
                ("College", team["college_name"]),
                ("Department", team["department_name"]),
                ("Uploaded File", ppt_orig),
            ],
            participants=participants_map.get(team_id, []),
            admin_panel_url=f"{_get_public_base_url()}/admin?tab={target_tab}",
            button_label="Open Admin Panel",
        )
        return jsonify(
            {
                "success": True,
                "team_id": team_id,
                "stored_filename": os.path.basename(ppt_disk_path),
                "original_name": ppt_orig,
                "download_url": url_for("admin_download_ppt", team_id=team_id),
            }
        )
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": f"Could not upload presentation file: {exc}"}), 500
    finally:
        conn.close()


@app.route("/admin/files/download-all-receipts")
@admin_required
def admin_download_all_receipts():
    """
    Packages uploaded payment receipts into a single ZIP archive.
    - scope=approved (default): Approved teams' receipts named Lot_<lot>_<College>_<Dept>.<ext>.
    - scope=pending: Pending teams' receipts named Pending_Team_<id>_<College>_<Dept>.<ext>.
    - scope=all: All teams' receipts grouped into 01_Approved/, 02_Pending/, and 03_Rejected/ folders.
    """
    scope = (request.args.get("scope") or "approved").strip().lower()
    if scope not in ("approved", "pending", "all"):
        scope = "approved"

    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            if scope == "approved":
                cur.execute(
                    """
                    SELECT id, lot_number, verification_status, college_name, department_name,
                           payment_receipt_path, payment_receipt_original_name
                    FROM teams
                    WHERE verification_status = 'APPROVED' AND payment_receipt_path IS NOT NULL
                    ORDER BY lot_number ASC, id ASC
                    """
                )
            elif scope == "pending":
                cur.execute(
                    """
                    SELECT id, lot_number, verification_status, college_name, department_name,
                           payment_receipt_path, payment_receipt_original_name
                    FROM teams
                    WHERE verification_status = 'PENDING' AND payment_receipt_path IS NOT NULL
                    ORDER BY created_at ASC, id ASC
                    """
                )
            else:
                cur.execute(
                    """
                    SELECT id, lot_number, verification_status, college_name, department_name,
                           payment_receipt_path, payment_receipt_original_name
                    FROM teams
                    WHERE payment_receipt_path IS NOT NULL
                    ORDER BY
                        CASE verification_status
                            WHEN 'APPROVED' THEN 1
                            WHEN 'PENDING' THEN 2
                            ELSE 3
                        END ASC,
                        lot_number ASC,
                        id ASC
                    """
                )
            rows = cur.fetchall()
    finally:
        conn.close()

    valid_rows = [r for r in rows if r["payment_receipt_path"] and os.path.exists(r["payment_receipt_path"])]
    if not valid_rows:
        if scope == "pending":
            return "No payment receipt files found for pending teams.", 404
        if scope == "all":
            return "No payment receipt files have been uploaded yet.", 404
        return "No payment receipt files found for approved teams yet.", 404

    zip_buf = io.BytesIO()
    used_arcnames = set()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for r in valid_rows:
            orig = r["payment_receipt_original_name"] or os.path.basename(r["payment_receipt_path"])
            if "." in orig:
                ext = orig.rsplit(".", 1)[1].lower()
            elif "." in r["payment_receipt_path"]:
                ext = r["payment_receipt_path"].rsplit(".", 1)[1].lower()
            else:
                ext = "bin"

            college_part = _safe_zip_part(r["college_name"])
            dept_part = _safe_zip_part(r["department_name"])
            status = (r.get("verification_status") or "").upper()

            if status == "APPROVED" and r["lot_number"] is not None:
                base_name = f"Lot_{r['lot_number']}_{college_part}_{dept_part}"
            elif status == "PENDING":
                base_name = f"Pending_Team_{r['id']}_{college_part}_{dept_part}"
            else:
                base_name = f"Rejected_Team_{r['id']}_{college_part}_{dept_part}"

            if scope == "all":
                folder = (
                    "01_Approved"
                    if status == "APPROVED"
                    else ("02_Pending" if status == "PENDING" else "03_Rejected")
                )
                arcname = f"{folder}/{base_name}.{ext}"
            else:
                arcname = f"{base_name}.{ext}"

            if arcname in used_arcnames:
                prefix, suffix = arcname.rsplit(".", 1)
                arcname = f"{prefix}_ID{r['id']}.{suffix}"
            used_arcnames.add(arcname)
            zf.write(r["payment_receipt_path"], arcname=arcname)

    ev_title = _get_event_title(_get_request_settings())
    ev_slug = _safe_zip_part(ev_title)
    dl_suffix = (
        "Pending_Team_Receipts.zip"
        if scope == "pending"
        else ("All_Team_Receipts.zip" if scope == "all" else "Approved_Team_Receipts.zip")
    )
    zip_buf.seek(0)
    return send_file(
        zip_buf,
        mimetype="application/zip",
        as_attachment=True,
        download_name=f"{ev_slug}_{dl_suffix}",
    )


@app.route("/admin/files/download-all-ppts")
@admin_required
def admin_download_all_ppts():
    """
    Packages all approved teams' Paper Presentation files (.ppt/.pptx)
    into a single ZIP renamed as Lot_<lot_number>_<College_Name>.<ext>.
    """
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, lot_number, college_name, ppt_path, ppt_original_name
                FROM teams
                WHERE verification_status = 'APPROVED' AND ppt_path IS NOT NULL
                ORDER BY lot_number ASC
                """
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    valid_rows = [r for r in rows if r["ppt_path"] and os.path.exists(r["ppt_path"])]
    if not valid_rows:
        return "No Paper Presentation files have been uploaded by approved teams yet.", 404

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for r in valid_rows:
            orig = r["ppt_original_name"] or os.path.basename(r["ppt_path"])
            ext = orig.rsplit(".", 1)[1].lower() if "." in orig else "pptx"
            arcname = f"Lot_{r['lot_number']}_{_safe_zip_part(r['college_name'])}.{ext}"
            zf.write(r["ppt_path"], arcname=arcname)

    ev_title = _get_event_title(_get_request_settings())
    ev_slug = _safe_zip_part(ev_title)
    zip_buf.seek(0)
    return send_file(
        zip_buf,
        mimetype="application/zip",
        as_attachment=True,
        download_name=f"{ev_slug}_All_Paper_Presentations.zip",
    )


# ---------------- Admin PDF Reports ---------------- #


@app.route("/admin/reports/event-preview")
@admin_required
def admin_preview_event_report():
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        hide_coord_reports = _is_coordinator_hidden_in_reports(settings)
        events = _fetch_all_events(conn)
    finally:
        conn.close()

    first_ev = events[0] if events else None
    sample_event = {
        "name": (first_ev.get("name") if first_ev else None) or "Software Contest",
        "venue": (first_ev.get("venue") if first_ev else None) or "IT Lab - I",
        "timing": (first_ev.get("timing") if first_ev else None) or "10:30 AM - 12:00 PM",
        "has_prelims": bool(first_ev.get("has_prelims")) if first_ev else False,
        "prelims_timing": (first_ev.get("prelims_timing") if first_ev else None) or "",
        "prelims_venue": (first_ev.get("prelims_venue") if first_ev else None) or "",
        "coordinator_name": (first_ev.get("coordinator_name") if first_ev else None) or "Sample Staff Coordinator",
        "coordinator_phone": (first_ev.get("coordinator_phone") if first_ev else None) or "9876543210",
    }
    sample_rows = [
        {
            "lot_number": 11,
            "participant_name": "Arun Kumar S",
            "college_name": "Sample Arts & Science College",
            "department_name": "B.Sc. Information Technology",
        },
        {
            "lot_number": 11,
            "participant_name": "Karthik Raja M",
            "college_name": "Sample Arts & Science College",
            "department_name": "B.Sc. Information Technology",
        },
        {
            "lot_number": 14,
            "participant_name": "Priya Dharshini R",
            "college_name": "National Engineering College",
            "department_name": "B.E. Computer Science",
        },
        {
            "lot_number": 18,
            "participant_name": "Divya Bharathi K",
            "college_name": "Madurai Kamaraj University College",
            "department_name": "B.C.A.",
        },
        {
            "lot_number": 21,
            "participant_name": "Vigneshwaran P",
            "college_name": "Sri Ramasamy Naidu Memorial College",
            "department_name": "B.Sc. Computer Science",
        },
    ]

    ev_slug = _safe_zip_part(ev_title)
    pdf_buf = generate_staff_event_report_pdf(
        [{"event": sample_event, "rows": sample_rows}],
        event_title=ev_title,
        subtitle_tag="SAMPLE PREVIEW",
        hide_coordinator=hide_coord_reports,
    )
    return send_file(
        pdf_buf,
        mimetype="application/pdf",
        as_attachment=False,
        download_name=f"{ev_slug}_Sample_Event_Report.pdf",
    )


@app.route("/admin/reports/event-pdf")
@admin_required
def admin_export_event_pdf():
    event_id_raw = request.args.get("event_id", "all")
    from_lot_raw = request.args.get("from_lot", "")
    lots_raw = request.args.get("lots", "")
    from_lot, lot_list = _parse_lot_filter_params(from_lot_raw, lots_raw)
    supplement_active = (from_lot is not None) or bool(lot_list)

    lot_clauses = []
    lot_params = []
    subtitle_parts = []
    if lot_list:
        placeholders = ",".join(["%s"] * len(lot_list))
        lot_clauses.append(f"t.lot_number IN ({placeholders})")
        lot_params.extend(lot_list)
        lot_preview = ", ".join(str(n) for n in lot_list[:8])
        if len(lot_list) > 8:
            lot_preview += ", ..."
        subtitle_parts.append(f"LOTS: {lot_preview}")
    if from_lot is not None:
        lot_clauses.append("t.lot_number >= %s")
        lot_params.append(from_lot)
        subtitle_parts.append(f"FROM LOT #{from_lot}")

    extra_sql = (" AND " + " AND ".join(lot_clauses)) if lot_clauses else ""
    subtitle_tag = ("SUPPLEMENTARY: " + " & ".join(subtitle_parts)) if subtitle_parts else None

    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        with conn.cursor() as cur:
            if event_id_raw != "all" and event_id_raw.isdigit():
                cur.execute("SELECT * FROM events WHERE id = %s", (int(event_id_raw),))
                events = cur.fetchall()
            else:
                events = _fetch_all_events(conn)

            events_with_rows = []
            for ev in events:
                cur.execute(
                    f"""
                    SELECT t.lot_number, er.participant_name, t.college_name, t.department_name
                    FROM event_registrations er
                    JOIN teams t ON t.id = er.team_id
                    WHERE er.event_id = %s AND t.verification_status = 'APPROVED'{extra_sql}
                    ORDER BY t.lot_number ASC, er.slot_index ASC
                    """,
                    tuple([ev["id"]] + lot_params),
                )
                rows = cur.fetchall()
                events_with_rows.append({"event": ev, "rows": rows})
    finally:
        conn.close()

    if supplement_active and event_id_raw == "all":
        non_empty = [item for item in events_with_rows if item["rows"]]
        if non_empty:
            events_with_rows = non_empty

    ev_slug = _safe_zip_part(ev_title)
    hide_coord_reports = _is_coordinator_hidden_in_reports(settings)
    pdf_buf = generate_staff_event_report_pdf(
        events_with_rows,
        event_title=ev_title,
        subtitle_tag=subtitle_tag,
        hide_coordinator=hide_coord_reports,
    )
    sup_tag = "_Supplementary" if supplement_active else ""
    fname = (
        f"{ev_slug}{sup_tag}_Event_Report_{events_with_rows[0]['event']['slug']}.pdf"
        if len(events_with_rows) == 1
        else f"{ev_slug}{sup_tag}_All_Events_Staff_Report.pdf"
    )
    return send_file(pdf_buf, mimetype="application/pdf", as_attachment=True, download_name=fname)


@app.route("/admin/reports/winners-pdf")
@admin_required
def admin_export_winners_pdf():
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        events_with_winners = _fetch_events_with_winners(conn)
    finally:
        conn.close()

    ev_slug = _safe_zip_part(ev_title)
    pdf_buf = generate_winners_list_pdf(events_with_winners, event_title=ev_title)
    return send_file(
        pdf_buf,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{ev_slug}_Event_Wise_Winners_List.pdf",
    )


@app.route("/admin/reports/participations-pdf")
@admin_required
def admin_export_participations_pdf():
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM teams WHERE verification_status = 'APPROVED' ORDER BY lot_number ASC")
            teams = cur.fetchall()
            teams_with_participations = []
            for team in teams:
                cur.execute(
                    """
                    SELECT er.*, e.name AS event_name
                    FROM event_registrations er
                    JOIN events e ON e.id = er.event_id
                    WHERE er.team_id = %s
                    ORDER BY e.display_order ASC, er.slot_index ASC
                    """,
                    (team["id"],),
                )
                regs = cur.fetchall()
                eligible = filter_certificate_registrations(regs)
                participations = [r for r in eligible if r.get("winner_rank") not in (1, 2, 3)]
                team_copy = dict(team)
                team_copy["participations"] = participations
                teams_with_participations.append(team_copy)
    finally:
        conn.close()

    ev_slug = _safe_zip_part(ev_title)
    pdf_buf = generate_team_participations_pdf(teams_with_participations, event_title=ev_title)
    return send_file(
        pdf_buf,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{ev_slug}_Team_Wise_Participations_List.pdf",
    )


@app.route("/admin/reports/team-leader-summary-pdf")
@admin_required
def admin_export_team_leader_summary_pdf():
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM teams WHERE verification_status = 'APPROVED' ORDER BY lot_number ASC")
            teams = cur.fetchall()
            cur.execute(
                """
                SELECT er.team_id, er.winner_rank
                FROM event_registrations er
                JOIN teams t ON t.id = er.team_id
                WHERE t.verification_status = 'APPROVED'
                """
            )
            regs = cur.fetchall()
    finally:
        conn.close()

    regs_by_team = {}
    for r in regs:
        regs_by_team.setdefault(r["team_id"], []).append(r)

    teams_summary = []
    for team in teams:
        team_regs = regs_by_team.get(team["id"], [])
        non_merit_count = len(filter_certificate_registrations(team_regs, participation_only=True))
        raw_dt = team.get("created_at")
        utc_dt = _to_utc_dt(raw_dt)
        if utc_dt is not None:
            pay_date_str = utc_dt.astimezone(IST_TZ).strftime("%d-%m-%Y")
        else:
            pay_date_str = str(raw_dt or "—")

        teams_summary.append(
            {
                "lot_number": team.get("lot_number"),
                "leader_email": team.get("leader_email"),
                "college_name": team.get("college_name"),
                "department_name": team.get("department_name"),
                "total_participants": int(team.get("unique_participant_count") or 0),
                "non_merit_participations": non_merit_count,
                "total_amount": int(team.get("total_amount") or 0),
                "payment_date_display": pay_date_str,
            }
        )

    ev_slug = _safe_zip_part(ev_title)
    pdf_buf = generate_team_leader_summary_pdf(teams_summary, event_title=ev_title)
    return send_file(
        pdf_buf,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{ev_slug}_Team_Leader_Payment_Summary.pdf",
    )


@app.route("/admin/reports/feedback-pdf")
@admin_required
def admin_export_feedback_pdf():
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT ef.id, ef.team_id, ef.event_id, ef.rating, ef.feedback_text,
                       ef.created_at, ef.updated_at,
                       e.name AS event_name, e.display_order,
                       t.lot_number, t.college_name, t.department_name, t.leader_email
                FROM event_feedback ef
                JOIN events e ON e.id = ef.event_id
                JOIN teams t ON t.id = ef.team_id
                ORDER BY t.lot_number ASC, e.display_order ASC
                """
            )
            feedback_list = cur.fetchall()
            cur.execute(
                """
                SELECT gf.id, gf.team_id, gf.rating, gf.feedback_text,
                       gf.created_at, gf.updated_at,
                       t.lot_number, t.college_name, t.department_name, t.leader_email
                FROM general_feedback gf
                JOIN teams t ON t.id = gf.team_id
                ORDER BY t.lot_number ASC
                """
            )
            general_feedback_list = cur.fetchall()
            cur.execute("SELECT * FROM teams WHERE verification_status = 'APPROVED' ORDER BY lot_number ASC")
            approved_teams = cur.fetchall()
    finally:
        conn.close()

    submitted_ids = {fb["team_id"] for fb in feedback_list} | {g["team_id"] for g in general_feedback_list}
    missing_teams = [t for t in approved_teams if t["id"] not in submitted_ids]
    fb_avg = (
        round(sum(fb["rating"] for fb in feedback_list) / len(feedback_list), 1)
        if feedback_list
        else None
    )
    gen_avg = (
        round(sum(g["rating"] for g in general_feedback_list) / len(general_feedback_list), 1)
        if general_feedback_list
        else None
    )
    ev_slug = _safe_zip_part(ev_title)
    pdf_buf = generate_detailed_feedback_pdf(
        feedback_list,
        missing_feedback_teams=missing_teams,
        feedback_avg=fb_avg,
        general_feedback_list=general_feedback_list,
        general_avg=gen_avg,
        event_title=ev_title,
    )
    return send_file(
        pdf_buf,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{ev_slug}_Detailed_Feedback_Report.pdf",
    )


@app.route("/admin/reports/team-verification-pdf")
@admin_required
def admin_export_team_verification_pdf():
    team_id_raw = request.args.get("team_id", "all")
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        with conn.cursor() as cur:
            if team_id_raw != "all" and team_id_raw.isdigit():
                cur.execute("SELECT * FROM teams WHERE id = %s", (int(team_id_raw),))
                teams = cur.fetchall()
            else:
                cur.execute("SELECT * FROM teams WHERE verification_status = 'APPROVED' ORDER BY lot_number ASC")
                teams = cur.fetchall()

            teams_data = []
            for team in teams:
                cur.execute(
                    """
                    SELECT er.*, e.name AS event_name
                    FROM event_registrations er
                    JOIN events e ON e.id = er.event_id
                    WHERE er.team_id = %s
                    ORDER BY e.display_order ASC, er.slot_index ASC
                    """,
                    (team["id"],),
                )
                regs = cur.fetchall()
                team_copy = dict(team)
                team_copy["events"] = _group_registrations_by_event(regs)
                teams_data.append(team_copy)
    finally:
        conn.close()

    if not teams_data:
        return "No teams registered yet.", 404

    ev_slug = _safe_zip_part(ev_title)
    pdf_buf = generate_team_verification_pdf(teams_data, event_title=ev_title)
    fname = (
        f"{ev_slug}_Verification_Lot_{teams_data[0]['lot_number']}.pdf"
        if len(teams_data) == 1
        else f"{ev_slug}_All_Teams_Verification_Sheets.pdf"
    )
    return send_file(pdf_buf, mimetype="application/pdf", as_attachment=True, download_name=fname)


# ---------------- Admin Certificates, Winners & Email Dispatch ---------------- #


@app.route("/admin/api/winners", methods=["POST"])
@admin_required
def admin_save_winners():
    """
    Expects JSON: {"winners": {"<event_id>": {"1": team_id_or_null, "2": team_id_or_null, "3": team_id_or_null}}}
    Assigns winner_rank to ALL participants belonging to that Lot Number (team_id) in that event.
    """
    data = request.get_json(silent=True) or {}
    winners_map = data.get("winners", {})
    if not isinstance(winners_map, dict):
        return jsonify({"success": False, "error": "Invalid winners payload."}), 400

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            # Reset existing ranks first
            cur.execute("UPDATE event_registrations SET winner_rank = NULL")
            cur.execute("SELECT id, name FROM events")
            ev_names = {int(r["id"]): r["name"] for r in cur.fetchall()}
            cur.execute("SELECT id, lot_number FROM teams WHERE verification_status = 'APPROVED'")
            team_lots = {int(r["id"]): r["lot_number"] for r in cur.fetchall()}
            winner_summary_parts = []
            for ev_id_str, ranks in winners_map.items():
                if not str(ev_id_str).isdigit() or not isinstance(ranks, dict):
                    continue
                ev_id = int(ev_id_str)
                used_team_ids = set()
                ev_rank_parts = []
                for rank_num in (1, 2, 3):
                    team_id_val = ranks.get(str(rank_num))
                    if team_id_val and str(team_id_val).isdigit():
                        team_id_int = int(team_id_val)
                        if team_id_int in used_team_ids:
                            conn.rollback()
                            return jsonify(
                                {
                                    "success": False,
                                    "error": "The same Lot Number cannot hold two prize ranks in the same event.",
                                }
                            ), 400
                        used_team_ids.add(team_id_int)
                        cur.execute(
                            "UPDATE event_registrations SET winner_rank = %s WHERE team_id = %s AND event_id = %s",
                            (rank_num, team_id_int, ev_id),
                        )
                        lot_num = team_lots.get(team_id_int, team_id_int)
                        ev_rank_parts.append(f"#{rank_num} Lot {lot_num}")
                if ev_rank_parts:
                    winner_summary_parts.append(f"{ev_names.get(ev_id, f'Event {ev_id}')}: {', '.join(ev_rank_parts)}")
            summary_txt = "; ".join(winner_summary_parts) if winner_summary_parts else "Cleared all event winner rankings."
            _log_admin_audit_tx(
                cur,
                category="important",
                action="EVENT_WINNERS_SAVED",
                title="Updated Event Winners",
                details=summary_txt[:1000],
                target_label="Event Winners",
            )
        conn.commit()
        return jsonify({"success": True})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/files/signature/<role>")
@admin_required
def admin_serve_signature(role):
    role_key = (role or "").strip().lower()
    if role_key == "hod":
        sig_path = Config.HOD_SIGNATURE_PATH
    elif role_key == "principal":
        sig_path = Config.PRINCIPAL_SIGNATURE_PATH
    else:
        return "Invalid signature role.", 404
    if not os.path.exists(sig_path):
        return "Signature not uploaded.", 404
    with open(sig_path, "rb") as sf:
        data = sf.read()
    resp = send_file(io.BytesIO(data), mimetype="image/png", as_attachment=False)
    resp.headers["Cache-Control"] = "no-store, max-age=0"
    return resp


@app.route("/admin/api/signature/<role>", methods=["POST", "DELETE"])
@admin_required
def admin_manage_signature(role):
    role_key = (role or "").strip().lower()
    if role_key == "hod":
        sig_path = Config.HOD_SIGNATURE_PATH
        role_label = "HOD"
    elif role_key == "principal":
        sig_path = Config.PRINCIPAL_SIGNATURE_PATH
        role_label = "Principal"
    else:
        return jsonify({"success": False, "error": "Invalid signature role."}), 400

    if request.method == "DELETE":
        err_resp = _verify_double_delete_request("DELETE", f"the {role_label} signature")
        if err_resp:
            return err_resp
        if os.path.exists(sig_path):
            try:
                os.remove(sig_path)
            except OSError as exc:
                return jsonify({"success": False, "error": f"Could not remove {role_label} signature: {exc}"}), 500
        _record_admin_audit(
            category="important",
            action="SIGNATURE_DELETED",
            title=f"Removed {role_label} Signature",
            details=f"Deleted {role_label} certificate signature image.",
            target_label=f"{role_label} Signature",
        )
        return jsonify({"success": True, "role": role_key})

    sig_file = request.files.get("signature_image")
    if not sig_file or not sig_file.filename:
        return jsonify({"success": False, "error": f"Please select a {role_label} signature image file."}), 400
    if not _allowed_file(sig_file.filename, Config.ALLOWED_SIGNATURE_EXTENSIONS):
        return jsonify(
            {"success": False, "error": "Signature image must be PNG, JPG, JPEG, or WEBP."}
        ), 400

    try:
        raw = sig_file.read()
        out_buf, out_w, out_h = enhance_signature_image(raw)
        os.makedirs(Config.SIGNATURE_UPLOAD_FOLDER, exist_ok=True)
        with open(sig_path, "wb") as f:
            f.write(out_buf.read())
        ver = int(os.path.getmtime(sig_path))
        _record_admin_audit(
            category="important",
            action="SIGNATURE_UPLOADED",
            title=f"Uploaded {role_label} Signature",
            details=f"Processed {role_label} signature ({out_w}x{out_h}).",
            target_label=f"{role_label} Signature",
        )
        return jsonify(
            {
                "success": True,
                "role": role_key,
                "width": out_w,
                "height": out_h,
                "preview_url": url_for("admin_serve_signature", role=role_key, v=ver),
            }
        )
    except Exception as exc:
        return jsonify({"success": False, "error": f"Could not process {role_label} signature: {exc}"}), 400


@app.route("/admin/certificate/preview")
@admin_required
def admin_preview_certificate():
    rank_raw = request.args.get("rank", "")
    winner_rank = int(rank_raw) if rank_raw in ("1", "2", "3") else None
    reg_id_raw = request.args.get("reg_id", "")
    sig_info = _signature_paths_and_info()

    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        ev_slug = _safe_zip_part(ev_title)
        event_date = settings.get("event_date", "7th January, 2027")

        if reg_id_raw.isdigit():
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT er.participant_name, er.winner_rank, e.name AS event_name,
                           t.college_name, t.department_name
                    FROM event_registrations er
                    JOIN events e ON e.id = er.event_id
                    JOIN teams t ON t.id = er.team_id
                    WHERE er.id = %s
                    """,
                    (int(reg_id_raw),),
                )
                row = cur.fetchone()
                if row:
                    buf = generate_certificate_pdf(
                        participant_name=row["participant_name"],
                        college_name=row["college_name"],
                        department_name=row["department_name"],
                        event_name=row["event_name"],
                        winner_rank=row["winner_rank"],
                        event_date=event_date,
                        logo_path=LOGO_PATH,
                        event_title=ev_title,
                        hod_sig_path=sig_info["hod_sig_path"],
                        principal_sig_path=sig_info["principal_sig_path"],
                    )
                    return send_file(
                        buf,
                        mimetype="application/pdf",
                        as_attachment=False,
                        download_name="Certificate_Preview.pdf",
                    )
    finally:
        conn.close()

    buf = generate_certificate_pdf(
        participant_name="Sample Participant",
        college_name="Sample Arts & Science College",
        department_name="B.Sc. Information Technology",
        event_name="Software Contest",
        winner_rank=winner_rank,
        event_date=event_date,
        logo_path=LOGO_PATH,
        event_title=ev_title,
        hod_sig_path=sig_info["hod_sig_path"],
        principal_sig_path=sig_info["principal_sig_path"],
    )
    return send_file(
        buf,
        mimetype="application/pdf",
        as_attachment=False,
        download_name=f"{ev_slug}_Certificate_Preview.pdf",
    )


def _safe_zip_part(text, max_len=60):
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(text or ""))
    joined = "_".join(filter(None, cleaned.split("_"))) or "item"
    if max_len and len(joined) > max_len:
        joined = joined[:max_len].rstrip("_-") or "item"
    return joined


def _unique_zip_arcname(used_arcnames, arcname):
    if arcname not in used_arcnames:
        used_arcnames.add(arcname)
        return arcname
    if "." in arcname:
        stem, ext = arcname.rsplit(".", 1)
        dot_ext = f".{ext}"
    else:
        stem, dot_ext = arcname, ""
    idx = 2
    while True:
        candidate = f"{stem}_{idx}{dot_ext}"
        if candidate not in used_arcnames:
            used_arcnames.add(candidate)
            return candidate
        idx += 1


class _ZipEmptyError(Exception):
    def __init__(self, message, status_code=404):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


_ZIP_JOBS_DIR = os.path.join(tempfile.gettempdir(), "eyis_zip_jobs")
_ZIP_JOB_ID_RE = re.compile(r"^[a-f0-9]{32}$")


def _cleanup_old_zip_jobs(max_age_seconds=1800):
    if not os.path.isdir(_ZIP_JOBS_DIR):
        return
    now = time.time()
    try:
        for entry in os.listdir(_ZIP_JOBS_DIR):
            job_dir = os.path.join(_ZIP_JOBS_DIR, entry)
            try:
                if os.path.isdir(job_dir) and (now - os.path.getmtime(job_dir)) > max_age_seconds:
                    shutil.rmtree(job_dir, ignore_errors=True)
            except OSError:
                pass
    except OSError:
        pass


def _write_zip_job_status(job_dir, payload, ignore_transient=False):
    os.makedirs(job_dir, exist_ok=True)
    status_path = os.path.join(job_dir, "status.json")
    tmp_path = os.path.join(job_dir, f"status.{uuid.uuid4().hex[:8]}.tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f)

    last_err = None
    for attempt in range(8):
        try:
            os.replace(tmp_path, status_path)
            return
        except OSError as exc:
            last_err = exc
            time.sleep(0.015 * (attempt + 1))

    # Fallback direct write if Windows file lock prevents atomic replace
    try:
        with open(status_path, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        return
    except OSError as exc:
        last_err = exc
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass

    if not ignore_transient and last_err is not None:
        raise last_err


def _read_zip_job_status(job_dir):
    status_path = os.path.join(job_dir, "status.json")
    if not os.path.isfile(status_path):
        return None
    for attempt in range(6):
        try:
            with open(status_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            time.sleep(0.015 * (attempt + 1))
    return None


def _build_certificates_zip_archive(
    team_id_raw="all",
    cert_type="all",
    include_receipt=False,
    date_override="",
    output_path=None,
    progress_cb=None,
):
    """
    Fetches required data in minimal batch SQL queries, closes the DB connection,
    generates certificate/receipt PDFs, and writes a ZIP archive to output_path
    (or a SpooledTemporaryFile when output_path is None).
    Returns (archive_target, download_name, meta_dict).
    """
    team_id_raw = (team_id_raw or "all").strip()
    cert_type = (cert_type or "all").strip().lower()
    winners_only = cert_type == "winners"
    participation_only = cert_type == "participation"
    date_override = " ".join((date_override or "").strip().split())

    sig_info = _signature_paths_and_info()
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        ev_slug = _safe_zip_part(ev_title, max_len=40)
        event_date = settings.get("event_date", "7th January, 2027")
        receipt_date = date_override or (settings.get("receipt_date") or "07.01.2027").strip() or "07.01.2027"

        with conn.cursor() as cur:
            if winners_only:
                cur.execute(
                    """
                    SELECT er.*, e.name AS event_name, e.display_order,
                           t.lot_number, t.college_name, t.department_name
                    FROM event_registrations er
                    JOIN events e ON e.id = er.event_id
                    JOIN teams t ON t.id = er.team_id
                    WHERE t.verification_status = 'APPROVED'
                      AND er.winner_rank IN (1, 2, 3)
                    ORDER BY e.display_order ASC, er.winner_rank ASC, t.lot_number ASC, er.slot_index ASC
                    """
                )
                winner_rows = cur.fetchall()
                teams = []
                regs_by_team = {}
            else:
                winner_rows = []
                if team_id_raw != "all" and team_id_raw.isdigit():
                    cur.execute(
                        "SELECT * FROM teams WHERE id = %s AND verification_status = 'APPROVED'",
                        (int(team_id_raw),),
                    )
                    teams = cur.fetchall()
                else:
                    cur.execute("SELECT * FROM teams WHERE verification_status = 'APPROVED' ORDER BY lot_number ASC, id ASC")
                    teams = cur.fetchall()

                regs_by_team = {}
                if teams:
                    team_ids = [t["id"] for t in teams]
                    placeholders = ", ".join(["%s"] * len(team_ids))
                    cur.execute(
                        f"""
                        SELECT er.*, e.name AS event_name
                        FROM event_registrations er
                        JOIN events e ON e.id = er.event_id
                        WHERE er.team_id IN ({placeholders})
                        ORDER BY er.team_id ASC, e.display_order ASC, er.slot_index ASC
                        """,
                        tuple(team_ids),
                    )
                    for r in cur.fetchall():
                        regs_by_team.setdefault(r["team_id"], []).append(r)
    finally:
        conn.close()

    if winners_only:
        if not winner_rows:
            raise _ZipEmptyError("No event winners have been selected yet.", 404)

        total_items = len(winner_rows)
        if progress_cb:
            progress_cb(0, total_items, f"Preparing {total_items} winner certificate(s)...")

        archive_target = output_path if output_path else tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024)
        used_arcnames = set()
        try:
            with zipfile.ZipFile(archive_target, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
                for idx, reg in enumerate(winner_rows, start=1):
                    pdf_buf = generate_certificate_pdf(
                        participant_name=reg["participant_name"],
                        college_name=reg["college_name"],
                        department_name=reg["department_name"],
                        event_name=reg["event_name"],
                        winner_rank=reg["winner_rank"],
                        event_date=event_date,
                        logo_path=LOGO_PATH,
                        event_title=ev_title,
                        hod_sig_path=sig_info["hod_sig_path"],
                        principal_sig_path=sig_info["principal_sig_path"],
                    )
                    ev_folder = f"{int(reg.get('display_order') or 0):02d}_{_safe_zip_part(reg['event_name'], max_len=40)}"
                    lot_tag = f"Lot{reg['lot_number']}" if reg.get("lot_number") is not None else "Team"
                    pdf_name = (
                        f"{ev_slug}_Place{reg['winner_rank']}_{lot_tag}"
                        f"_{_safe_zip_part(reg['college_name'], max_len=36)}_{_safe_zip_part(reg['participant_name'], max_len=36)}.pdf"
                    )
                    arcname = _unique_zip_arcname(used_arcnames, f"{ev_folder}/{pdf_name}")
                    zf.writestr(arcname, pdf_buf.getvalue())
                    if progress_cb:
                        progress_cb(idx, total_items, f"{reg['event_name']} — {reg['participant_name']}")
        except Exception:
            if not output_path:
                archive_target.close()
            raise

        if not output_path:
            archive_target.seek(0)
            file_size = archive_target.seek(0, os.SEEK_END)
            archive_target.seek(0)
        else:
            file_size = os.path.getsize(output_path)

        return (
            archive_target,
            f"{ev_slug}_All_Events_Winners_Certificates.zip",
            {"cert_count": total_items, "team_count": len({r["team_id"] for r in winner_rows}), "file_size_bytes": file_size},
        )

    if not teams:
        raise _ZipEmptyError("No approved teams found.", 404)

    single_team = len(teams) == 1 and team_id_raw != "all"
    team_plans = []
    total_pdfs = 0
    for team in teams:
        regs = regs_by_team.get(team["id"], [])
        cert_regs = filter_certificate_registrations(regs, participation_only=participation_only) if regs else []
        if not cert_regs and not include_receipt:
            continue
        winners_excluded = max(0, len(regs) - len(cert_regs)) if participation_only else 0
        team_plans.append((team, cert_regs, winners_excluded))
        total_pdfs += len(cert_regs) + (1 if include_receipt else 0)

    if total_pdfs == 0:
        if participation_only:
            raise _ZipEmptyError(
                "No participation certificates found (all registered participants are event winners or no registrations exist).",
                404,
            )
        raise _ZipEmptyError("No certificates found for the selected team(s).", 404)

    if progress_cb:
        progress_cb(0, total_pdfs, f"Starting ZIP generation for {len(team_plans)} team(s)...")

    archive_target = output_path if output_path else tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024)
    used_arcnames = set()
    used_folders = set()
    summary_rows = []
    completed_pdfs = 0

    try:
        with zipfile.ZipFile(archive_target, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            for team, cert_regs, winners_excluded in team_plans:
                lot_no = team.get("lot_number")
                lot_token = f"Lot{lot_no}" if lot_no is not None else f"Team{team['id']}"
                lot_folder_prefix = f"Lot_{lot_no}" if lot_no is not None else f"Team_{team['id']}"
                college_slug = _safe_zip_part(team["college_name"], max_len=42)

                folder_name = ""
                if not single_team:
                    candidate_folder = f"{lot_folder_prefix}_{college_slug}"
                    if candidate_folder in used_folders:
                        candidate_folder = f"{lot_folder_prefix}_{college_slug}_ID{team['id']}"
                    used_folders.add(candidate_folder)
                    folder_name = candidate_folder

                team_label = f"Lot #{lot_no} — {team['college_name']}" if lot_no is not None else team["college_name"]

                for reg in cert_regs:
                    pdf_buf = generate_certificate_pdf(
                        participant_name=reg["participant_name"],
                        college_name=team["college_name"],
                        department_name=team["department_name"],
                        event_name=reg["event_name"],
                        winner_rank=reg.get("winner_rank"),
                        event_date=event_date,
                        logo_path=LOGO_PATH,
                        event_title=ev_title,
                        hod_sig_path=sig_info["hod_sig_path"],
                        principal_sig_path=sig_info["principal_sig_path"],
                    )
                    rank_tag = (
                        f"Winner_{reg['winner_rank']}"
                        if reg.get("winner_rank") in (1, 2, 3)
                        else "Participation"
                    )
                    pdf_name = (
                        f"{ev_slug}_{lot_token}_{_safe_zip_part(reg['event_name'], max_len=36)}"
                        f"_{_safe_zip_part(reg['participant_name'], max_len=36)}_{rank_tag}.pdf"
                    )
                    raw_arcname = pdf_name if single_team else f"{folder_name}/{pdf_name}"
                    arcname = _unique_zip_arcname(used_arcnames, raw_arcname)
                    zf.writestr(arcname, pdf_buf.getvalue())
                    completed_pdfs += 1
                    if progress_cb:
                        progress_cb(completed_pdfs, total_pdfs, f"{team_label} ({reg['participant_name']})")

                if include_receipt:
                    receipt_pdf_buf = generate_payment_receipt_pdf(
                        team=team,
                        receipt_date=receipt_date,
                        event_title=ev_title,
                        logo_path=LOGO_PATH,
                        hod_sig_path=sig_info["hod_sig_path"],
                    )
                    receipt_name = f"{lot_folder_prefix}_Payment_Receipt.pdf"
                    raw_receipt_arcname = receipt_name if single_team else f"{folder_name}/{receipt_name}"
                    receipt_arcname = _unique_zip_arcname(used_arcnames, raw_receipt_arcname)
                    zf.writestr(receipt_arcname, receipt_pdf_buf.getvalue())
                    completed_pdfs += 1
                    if progress_cb:
                        progress_cb(completed_pdfs, total_pdfs, f"{team_label} (Payment Receipt)")

                summary_rows.append(
                    [
                        lot_no if lot_no is not None else team["id"],
                        team.get("college_name") or "",
                        team.get("department_name") or "",
                        team.get("leader_email") or "",
                        team.get("unique_participant_count") or 0,
                        team.get("total_amount") or 0,
                        receipt_date if include_receipt else "—",
                        len(cert_regs),
                        winners_excluded,
                        "Yes" if include_receipt else "No",
                        folder_name or "(Root)",
                    ]
                )

            if len(team_plans) > 1:
                csv_buf = io.StringIO()
                writer = csv.writer(csv_buf)
                writer.writerow(
                    [
                        "Lot No",
                        "College Name",
                        "Department",
                        "Leader Email",
                        "Unique Participants",
                        "Total Fee Paid (Rs.)",
                        "Receipt Date",
                        "Certificates Included",
                        "Winners Excluded",
                        "Payment Receipt Included",
                        "ZIP Folder",
                    ]
                )
                writer.writerows(summary_rows)
                summary_name = _unique_zip_arcname(used_arcnames, "00_Summary_Checklist.csv")
                zf.writestr(summary_name, ("\ufeff" + csv_buf.getvalue()).encode("utf-8"))
    except Exception:
        if not output_path:
            archive_target.close()
        raise

    if not output_path:
        archive_target.seek(0)
        file_size = archive_target.seek(0, os.SEEK_END)
        archive_target.seek(0)
    else:
        file_size = os.path.getsize(output_path)

    receipt_suffix = (
        "_With_Payment_Receipt"
        if include_receipt and single_team
        else ("_With_Payment_Receipts" if include_receipt else "")
    )
    if single_team:
        t0 = teams[0]
        lot_dl = f"Lot{t0['lot_number']}" if t0.get("lot_number") is not None else f"Team{t0['id']}"
        suffix = "Participation_Certificates" if participation_only else "Certificates"
        dl_name = f"{ev_slug}_{lot_dl}_{_safe_zip_part(t0['college_name'], max_len=40)}_{suffix}{receipt_suffix}.zip"
    else:
        dl_name = (
            f"{ev_slug}_All_Teams_Participation_Certificates{receipt_suffix}.zip"
            if participation_only and include_receipt
            else (
                f"{ev_slug}_All_Colleges_Participation_Certificates.zip"
                if participation_only
                else f"{ev_slug}_All_Colleges_Certificates{receipt_suffix}.zip"
            )
        )

    return (
        archive_target,
        dl_name,
        {"cert_count": completed_pdfs, "team_count": len(team_plans), "file_size_bytes": file_size},
    )


@app.route("/admin/certificates/download-zip")
@admin_required
def admin_download_certificates_zip():
    """
    Downloads generated certificates as PDFs packaged into a ZIP file.
    - team_id=<id>: ZIP containing that team's certificate PDFs.
    - team_id=all&type=all: ZIP containing one folder per team/college with their certificate PDFs.
    - team_id=all&type=winners: ZIP containing ONLY 1st/2nd/3rd place winner certificates across all events.
    - team_id=all&type=participation: ZIP containing ONLY non-winning participation certificates across all teams.
    - team_id=<id>&type=participation: ZIP containing ONLY non-winning participation certificates for that team.
    - include_receipt=1: Also includes each team's generated Official Payment Receipt PDF in its folder.
    """
    team_id_raw = request.args.get("team_id", "all")
    cert_type = (request.args.get("type") or "all").strip().lower()
    include_receipt = _parse_bool_flag(request.args.get("include_receipt"), default=False)
    date_override = request.args.get("receipt_date") or ""

    try:
        zip_file, dl_name, _ = _build_certificates_zip_archive(
            team_id_raw=team_id_raw,
            cert_type=cert_type,
            include_receipt=include_receipt,
            date_override=date_override,
        )
        return send_file(
            zip_file,
            mimetype="application/zip",
            as_attachment=True,
            download_name=dl_name,
        )
    except _ZipEmptyError as exc:
        return exc.message, exc.status_code
    except Exception as exc:
        app.logger.exception("Failed to generate certificates ZIP archive")
        return f"Failed to generate certificates ZIP: {exc}", 500


@app.route("/admin/certificates/prepare-zip", methods=["POST"])
@admin_required
def admin_prepare_certificates_zip():
    """Starts background ZIP generation (multi-worker safe via temp job directory) and returns a job_id."""
    _cleanup_old_zip_jobs()
    data = request.get_json(silent=True) or {}
    team_id_raw = str(data.get("team_id") or request.args.get("team_id") or "all").strip()
    cert_type = str(data.get("type") or request.args.get("type") or "all").strip().lower()
    include_receipt = _parse_bool_flag(
        data.get("include_receipt") if "include_receipt" in data else request.args.get("include_receipt"),
        default=False,
    )
    date_override = str(data.get("receipt_date") or request.args.get("receipt_date") or "").strip()

    job_id = uuid.uuid4().hex
    job_dir = os.path.join(_ZIP_JOBS_DIR, job_id)
    archive_path = os.path.join(job_dir, "archive.zip")

    _write_zip_job_status(
        job_dir,
        {
            "status": "running",
            "completed": 0,
            "total": 0,
            "percent": 0,
            "current_label": "Initializing ZIP builder...",
            "cert_count": 0,
            "team_count": 0,
            "file_size_bytes": 0,
            "download_name": "",
            "error": "",
        },
    )

    def _worker():
        last_write_ts = [0.0]

        def _on_progress(completed, total, label):
            now = time.monotonic()
            if completed < total and completed > 0 and (now - last_write_ts[0]) < 0.25:
                return
            last_write_ts[0] = now
            pct = int(round((completed / total) * 100)) if total > 0 else 0
            _write_zip_job_status(
                job_dir,
                {
                    "status": "running",
                    "completed": completed,
                    "total": total,
                    "percent": min(99, pct),
                    "current_label": label,
                    "cert_count": 0,
                    "team_count": 0,
                    "file_size_bytes": 0,
                    "download_name": "",
                    "error": "",
                },
                ignore_transient=True,
            )

        try:
            _, dl_name, meta = _build_certificates_zip_archive(
                team_id_raw=team_id_raw,
                cert_type=cert_type,
                include_receipt=include_receipt,
                date_override=date_override,
                output_path=archive_path,
                progress_cb=_on_progress,
            )
            _write_zip_job_status(
                job_dir,
                {
                    "status": "ready",
                    "completed": meta["cert_count"],
                    "total": meta["cert_count"],
                    "percent": 100,
                    "current_label": "ZIP archive ready!",
                    "cert_count": meta["cert_count"],
                    "team_count": meta["team_count"],
                    "file_size_bytes": meta["file_size_bytes"],
                    "download_name": dl_name,
                    "error": "",
                },
            )
        except _ZipEmptyError as exc:
            _write_zip_job_status(
                job_dir,
                {
                    "status": "error",
                    "completed": 0,
                    "total": 0,
                    "percent": 0,
                    "current_label": "",
                    "cert_count": 0,
                    "team_count": 0,
                    "file_size_bytes": 0,
                    "download_name": "",
                    "error": exc.message,
                },
            )
        except Exception as exc:
            app.logger.exception("Async certificates ZIP job %s failed", job_id)
            _write_zip_job_status(
                job_dir,
                {
                    "status": "error",
                    "completed": 0,
                    "total": 0,
                    "percent": 0,
                    "current_label": "",
                    "cert_count": 0,
                    "team_count": 0,
                    "file_size_bytes": 0,
                    "download_name": "",
                    "error": f"Failed to generate ZIP: {exc}",
                },
            )

    t = threading.Thread(target=_worker, name=f"CertZipJob-{job_id[:8]}", daemon=True)
    t.start()
    return jsonify({"success": True, "job_id": job_id})


@app.route("/admin/certificates/zip-status/<job_id>", methods=["GET"])
@admin_required
def admin_certificates_zip_status(job_id):
    if not _ZIP_JOB_ID_RE.match(job_id or ""):
        return jsonify({"success": False, "error": "Invalid ZIP job ID."}), 400
    job_dir = os.path.join(_ZIP_JOBS_DIR, job_id)
    info = _read_zip_job_status(job_dir)
    if not info:
        return jsonify({"success": False, "error": "ZIP generation job not found or expired."}), 404
    return jsonify({"success": True, **info})


@app.route("/admin/certificates/zip-download/<job_id>", methods=["GET"])
@admin_required
def admin_certificates_zip_download(job_id):
    if not _ZIP_JOB_ID_RE.match(job_id or ""):
        return "Invalid ZIP job ID.", 400
    job_dir = os.path.join(_ZIP_JOBS_DIR, job_id)
    info = _read_zip_job_status(job_dir)
    archive_path = os.path.join(job_dir, "archive.zip")
    if not info or info.get("status") != "ready" or not os.path.isfile(archive_path):
        return "Prepared ZIP archive is not ready or has expired.", 404
    dl_name = info.get("download_name") or "Certificates.zip"
    return send_file(
        archive_path,
        mimetype="application/zip",
        as_attachment=True,
        download_name=dl_name,
    )


@app.route("/admin/payment-receipt/preview")
@admin_required
def admin_preview_payment_receipt():
    team_id_raw = (request.args.get("team_id") or "").strip()
    date_override = " ".join((request.args.get("receipt_date") or "").strip().split())
    as_download = _parse_bool_flag(request.args.get("download"), default=False)

    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        ev_slug = _safe_zip_part(ev_title)
        receipt_date = date_override or (settings.get("receipt_date") or "07.01.2027").strip() or "07.01.2027"

        team = None
        if team_id_raw.isdigit():
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM teams WHERE id = %s", (int(team_id_raw),))
                team = cur.fetchone()
            if not team:
                return "Team not found.", 404
    finally:
        conn.close()

    if team is None:
        team = {
            "id": 0,
            "lot_number": 21,
            "college_name": "Sample Arts & Science College",
            "department_name": "B.Sc. Information Technology",
            "unique_participant_count": 4,
            "total_amount": 944,
        }
        dl_name = f"{ev_slug}_Sample_Payment_Receipt.pdf"
    else:
        lot_part = f"Lot_{team['lot_number']}" if team.get("lot_number") is not None else f"Team_{team['id']}"
        dl_name = f"{lot_part}_Payment_Receipt.pdf"

    sig_info = _signature_paths_and_info()
    pdf_buf = generate_payment_receipt_pdf(
        team=team,
        receipt_date=receipt_date,
        event_title=ev_title,
        logo_path=LOGO_PATH,
        hod_sig_path=sig_info["hod_sig_path"],
    )
    return send_file(
        pdf_buf,
        mimetype="application/pdf",
        as_attachment=as_download,
        download_name=dl_name,
    )


@app.route("/admin/payment-receipts/download-zip")
@admin_required
def admin_download_payment_receipts_zip():
    """
    Packages generated Official Payment Receipt PDFs into a ZIP archive.
    - team_id=<id>: ZIP containing that team's generated Payment Receipt PDF.
    - team_id=all: ZIP containing generated Payment Receipt PDFs for all approved teams.
    """
    team_id_raw = (request.args.get("team_id") or "all").strip()
    date_override = " ".join((request.args.get("receipt_date") or "").strip().split())

    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        ev_slug = _safe_zip_part(ev_title)
        receipt_date = date_override or (settings.get("receipt_date") or "07.01.2027").strip() or "07.01.2027"
        with conn.cursor() as cur:
            if team_id_raw != "all" and team_id_raw.isdigit():
                cur.execute(
                    "SELECT * FROM teams WHERE id = %s AND verification_status = 'APPROVED'",
                    (int(team_id_raw),),
                )
                teams = cur.fetchall()
            else:
                cur.execute("SELECT * FROM teams WHERE verification_status = 'APPROVED' ORDER BY lot_number ASC, id ASC")
                teams = cur.fetchall()
    finally:
        conn.close()

    if not teams:
        return "No approved teams found to generate payment receipts.", 404

    sig_info = _signature_paths_and_info()
    zip_file = tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024)
    used_arcnames = set()
    summary_rows = []
    try:
        with zipfile.ZipFile(zip_file, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            for team in teams:
                pdf_buf = generate_payment_receipt_pdf(
                    team=team,
                    receipt_date=receipt_date,
                    event_title=ev_title,
                    logo_path=LOGO_PATH,
                    hod_sig_path=sig_info["hod_sig_path"],
                )
                lot_no = team.get("lot_number")
                lot_label = f"Lot_{lot_no}" if lot_no is not None else f"Team_{team['id']}"
                pdf_name = _unique_zip_arcname(used_arcnames, f"{lot_label}_Payment_Receipt.pdf")
                zf.writestr(pdf_name, pdf_buf.getvalue())
                summary_rows.append(
                    [
                        lot_no if lot_no is not None else team["id"],
                        team.get("college_name") or "",
                        team.get("department_name") or "",
                        team.get("unique_participant_count") or 0,
                        team.get("total_amount") or 0,
                        receipt_date,
                        pdf_name,
                    ]
                )

            if len(teams) > 1:
                csv_buf = io.StringIO()
                writer = csv.writer(csv_buf)
                writer.writerow(
                    ["Lot No", "College Name", "Department", "Unique Participants", "Total Fee Paid (Rs.)", "Receipt Date", "Receipt File"]
                )
                writer.writerows(summary_rows)
                summary_name = _unique_zip_arcname(used_arcnames, "00_Payment_Receipts_Summary.csv")
                zf.writestr(summary_name, ("\ufeff" + csv_buf.getvalue()).encode("utf-8"))

        zip_file.seek(0)
        if len(teams) == 1 and team_id_raw != "all":
            t0 = teams[0]
            lot_dl = f"Lot{t0['lot_number']}" if t0.get("lot_number") is not None else f"Team{t0['id']}"
            dl_name = f"{ev_slug}_{lot_dl}_{_safe_zip_part(t0['college_name'], max_len=40)}_Payment_Receipt.zip"
        else:
            dl_name = f"{ev_slug}_All_Teams_Generated_Payment_Receipts.zip"

        return send_file(
            zip_file,
            mimetype="application/zip",
            as_attachment=True,
            download_name=dl_name,
        )
    except Exception as exc:
        zip_file.close()
        app.logger.exception("Failed to generate payment receipts ZIP")
        return f"Failed to generate payment receipts ZIP: {exc}", 500


@app.route("/admin/api/test-smtp", methods=["POST"])
@admin_required
def admin_test_smtp():
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
    finally:
        conn.close()
    try:
        cfg = test_smtp_connection(settings)
        msg = cfg.get("display_summary") or (
            f"SMTP connection & login succeeded ({cfg['host']}:{cfg['port']} via {cfg['security'].upper()})."
        )
        return jsonify({"success": True, "message": msg})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400


@app.route("/admin/api/test-admin-notification", methods=["POST"])
@admin_required
def admin_test_notification_email():
    data = request.get_json(silent=True) or {}

    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
    finally:
        conn.close()

    if "admin_notification_email" in data or "admin_notification_email_2" in data:
        merged_settings = dict(settings)
        if "admin_notification_email" in data:
            norm1, _, err1 = _parse_valid_email_list(data.get("admin_notification_email"), "Admin Notification Email 1")
            if err1:
                return jsonify({"success": False, "error": err1}), 400
            merged_settings["admin_notification_email"] = norm1
        if "admin_notification_email_2" in data:
            norm2, _, err2 = _parse_valid_email_list(data.get("admin_notification_email_2"), "Admin Notification Email 2")
            if err2:
                return jsonify({"success": False, "error": err2}), 400
            merged_settings["admin_notification_email_2"] = norm2
        target_emails = _get_admin_notification_emails(merged_settings)
    else:
        target_emails = _get_admin_notification_emails(settings)

    if not target_emails:
        return jsonify(
            {
                "success": False,
                "error": "Please enter and save at least one valid Admin Notification Email address first.",
            }
        ), 400

    ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    submitted_at_str = ist_now.strftime("%d %b %Y, %I:%M %p IST")
    admin_verify_url = f"{_get_public_base_url()}/admin?tab=verification"
    sample_participants = [
        {"participant_name": "Sample Participant 1", "event_name": "Software Contest"},
        {"participant_name": "Sample Participant 2", "event_name": "Quiz"},
    ]
    try:
        send_admin_verification_request_email(
            recipient_email=target_emails,
            settings=settings,
            college_name="Sample College (Test Alert)",
            department_name="B.Sc. Information Technology",
            participants=sample_participants,
            submitted_at_str=submitted_at_str,
            admin_verify_url=admin_verify_url,
        )
        return jsonify(
            {
                "success": True,
                "message": f"Test verification alert email sent to: {', '.join(target_emails)}.",
            }
        )
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400


def _parse_bool_flag(val, default=True):
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("true", "1", "yes", "on"):
        return True
    if s in ("false", "0", "no", "off"):
        return False
    return default


def _build_extra_email_attachment(file_storage, custom_name=""):
    if not file_storage or not file_storage.filename:
        return None
    orig_safe = secure_filename(file_storage.filename) or "attachment"
    orig_ext = orig_safe.rsplit(".", 1)[1].lower() if "." in orig_safe else ""
    custom_clean = secure_filename((custom_name or "").strip())
    if custom_clean:
        final_name = f"{custom_clean}.{orig_ext}" if (orig_ext and "." not in custom_clean) else custom_clean
    else:
        final_name = orig_safe

    raw_bytes = file_storage.read()
    if not raw_bytes:
        raise ValueError("Uploaded extra attachment file is empty.")

    mime_type, _ = mimetypes.guess_type(final_name)
    if not mime_type:
        mime_type = file_storage.mimetype or "application/octet-stream"
    if "/" in mime_type:
        maintype, subtype = mime_type.split("/", 1)
    else:
        maintype, subtype = "application", "octet-stream"
    return {
        "filename": final_name,
        "maintype": maintype,
        "subtype": subtype,
        "content_type": f"{maintype}/{subtype}",
        "data": raw_bytes,
    }


@app.route("/admin/api/send-certificates", methods=["POST"])
@admin_required
def admin_send_certificates():
    if request.files or request.form:
        data = request.form
    else:
        data = request.get_json(silent=True) or {}

    team_id_target = data.get("team_id")  # None/"all" or specific team_id
    cert_scope = (data.get("cert_scope") or "all").strip().lower()
    if cert_scope not in ("all", "participation", "receipt_only"):
        return jsonify({"success": False, "error": "Invalid certificate / receipt dispatch option."}), 400
    participation_only = cert_scope == "participation"
    receipt_only = cert_scope == "receipt_only"

    if "include_generated_receipt" in data:
        include_generated_receipt = _parse_bool_flag(data.get("include_generated_receipt"), default=True)
    elif "include_receipt" in data:
        include_generated_receipt = _parse_bool_flag(data.get("include_receipt"), default=True)
    else:
        include_generated_receipt = True

    include_uploaded_ss = _parse_bool_flag(data.get("include_uploaded_ss"), default=False)
    receipt_date_override = " ".join((data.get("receipt_date") or "").strip().split())
    if receipt_only and not include_generated_receipt and not include_uploaded_ss:
        include_generated_receipt = True

    confirm_phrase = (data.get("confirm_phrase") or "").strip().upper()
    if confirm_phrase != "PUBLISH":
        return jsonify(
            {
                "success": False,
                "error": "Second-step confirmation failed. Please type PUBLISH to confirm sending emails.",
            }
        ), 400

    extra_file = request.files.get("extra_file")
    extra_file_name = (data.get("extra_file_name") or "").strip()
    custom_subject = (data.get("custom_subject") or "").strip()
    custom_body = data.get("custom_body") or ""
    if not custom_body.strip():
        custom_body = ""
    try:
        extra_attachment = _build_extra_email_attachment(extra_file, extra_file_name)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400

    conn = get_connection(autocommit=True)
    smtp_server = None
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        effective_receipt_date = (
            receipt_date_override or (settings.get("receipt_date") or "07.01.2027").strip() or "07.01.2027"
        )
        with conn.cursor() as cur:
            if team_id_target and str(team_id_target).isdigit():
                cur.execute(
                    "SELECT * FROM teams WHERE id = %s AND verification_status = 'APPROVED'",
                    (int(team_id_target),),
                )
                teams = cur.fetchall()
            else:
                cur.execute("SELECT * FROM teams WHERE verification_status = 'APPROVED' ORDER BY lot_number ASC")
                teams = cur.fetchall()

        if not teams:
            return jsonify({"success": False, "error": "No registered teams found to email."}), 400

        try:
            smtp_cfg = _resolve_smtp_config(settings)
            smtp_server = open_smtp_connection(smtp_cfg)
        except Exception as exc:
            return jsonify({"success": False, "error": str(exc)}), 400

        results = []
        sent_count = 0
        skipped_count = 0
        failed_count = 0
        subject_suffix = " & Payment Receipt" if (include_generated_receipt or include_uploaded_ss) else ""

        for team in teams:
            team_file = request.files.get(f"team_extra_file_{team['id']}")
            team_file_name = (data.get(f"team_extra_file_name_{team['id']}") or "").strip()
            try:
                team_extra_attachment = _build_extra_email_attachment(team_file, team_file_name)
            except ValueError as exc:
                return jsonify(
                    {
                        "success": False,
                        "error": f"Lot #{team['lot_number']} attachment error: {exc}",
                    }
                ), 400

            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT er.*, e.name AS event_name
                    FROM event_registrations er
                    JOIN events e ON e.id = er.event_id
                    WHERE er.team_id = %s
                    ORDER BY e.display_order ASC, er.slot_index ASC
                    """,
                    (team["id"],),
                )
                regs = cur.fetchall()

            part_regs = filter_certificate_registrations(regs, participation_only=True) if participation_only else regs
            if participation_only and not part_regs and not (
                include_generated_receipt or include_uploaded_ss or extra_attachment or team_extra_attachment
            ):
                default_skip_subj = f"{ev_title} Participation Certificates{subject_suffix} | Lot #{team['lot_number']}"
                subject = (
                    " ".join(
                        _render_email_template(
                            custom_subject,
                            {
                                "event_title": ev_title,
                                "lot_number": str(team["lot_number"]),
                                "college_name": team["college_name"],
                                "department_name": team["department_name"],
                                "leader_email": team["leader_email"],
                            },
                        ).splitlines()
                    ).strip()
                    if custom_subject
                    else default_skip_subj
                ) or default_skip_subj
                status = "SKIPPED"
                err_msg = "Skipped (Participation Only): no non-winning participants in this team"
                skipped_count += 1
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO email_logs (team_id, recipient_email, subject, status, error_message)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (team["id"], team["leader_email"], subject, status, err_msg),
                    )
                results.append(
                    {
                        "lot_number": team["lot_number"],
                        "email": team["leader_email"],
                        "status": status,
                        "error": err_msg,
                    }
                )
                continue

            try:
                subject, smtp_server = send_team_certificates_email(
                    team,
                    regs,
                    settings,
                    LOGO_PATH,
                    server=smtp_server,
                    participation_only=participation_only,
                    receipt_only=receipt_only,
                    include_generated_receipt=include_generated_receipt,
                    include_uploaded_ss=include_uploaded_ss,
                    receipt_date=effective_receipt_date,
                    extra_attachment=extra_attachment,
                    team_extra_attachment=team_extra_attachment,
                    custom_subject=custom_subject or None,
                    custom_body=custom_body or None,
                )
                status = "SENT"
                delivered_parts = []
                if not receipt_only and part_regs:
                    delivered_parts.append("Participation certificates" if participation_only else "Certificates")
                if include_generated_receipt:
                    delivered_parts.append("Generated Payment Receipt (PDF)")
                if include_uploaded_ss:
                    delivered_parts.append("Uploaded Payment SS")
                if team_extra_attachment:
                    delivered_parts.append(team_extra_attachment["filename"])
                if extra_attachment:
                    delivered_parts.append(extra_attachment["filename"])
                err_msg = f"{' + '.join(delivered_parts)} delivered" if delivered_parts else None
                sent_count += 1
            except Exception as exc:
                if receipt_only:
                    default_fail_subj = f"{ev_title} Official Payment Receipt | Lot #{team['lot_number']}"
                else:
                    cert_label = "Participation Certificates" if participation_only else "Certificates"
                    default_fail_subj = f"{ev_title} {cert_label}{subject_suffix} | Lot #{team['lot_number']}"
                subject = (
                    " ".join(
                        _render_email_template(
                            custom_subject,
                            {
                                "event_title": ev_title,
                                "lot_number": str(team["lot_number"]),
                                "college_name": team["college_name"],
                                "department_name": team["department_name"],
                                "leader_email": team["leader_email"],
                            },
                        ).splitlines()
                    ).strip()
                    if custom_subject
                    else default_fail_subj
                ) or default_fail_subj
                status = "FAILED"
                err_msg = str(exc)
                failed_count += 1

            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO email_logs (team_id, recipient_email, subject, status, error_message)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (team["id"], team["leader_email"], subject, status, err_msg),
                )

            results.append(
                {
                    "lot_number": team["lot_number"],
                    "email": team["leader_email"],
                    "status": status,
                    "error": err_msg,
                }
            )

        _record_admin_audit(
            category="important",
            action="CERTIFICATES_DISPATCHED",
            title=f"Dispatched Emails ({cert_scope.replace('_', ' ').title()})",
            details=f"Sent: {sent_count}, Skipped: {skipped_count}, Failed: {failed_count} ({len(teams)} team(s) targeted)",
            target_label="Certificate / Mail Dispatch",
        )
        return jsonify(
            {
                "success": failed_count == 0,
                "sent_count": sent_count,
                "skipped_count": skipped_count,
                "failed_count": failed_count,
                "cert_scope": cert_scope,
                "results": results,
            }
        )
    finally:
        if smtp_server is not None and hasattr(smtp_server, "quit"):
            try:
                smtp_server.quit()
            except Exception:
                pass
        conn.close()


# ---------------- Admin Full System Backup (ZIP + Local Storage) ---------------- #


def _resolve_safe_backup_path(filename):
    safe_name = os.path.basename(filename or "").strip()
    if not safe_name or not safe_name.lower().endswith(".zip"):
        return None, None
    base_dir = os.path.realpath(Config.BACKUP_FOLDER)
    full_path = os.path.realpath(os.path.join(base_dir, safe_name))
    if not full_path.startswith(base_dir + os.sep):
        return None, None
    return safe_name, full_path


@app.route("/admin/backup/export")
@admin_required
def admin_export_full_backup():
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        with _auto_backup_lock:
            info = create_full_backup_zip(conn, Config, ev_title, backup_type="manual")
    except Exception as exc:
        return f"Backup generation failed: {exc}", 500
    finally:
        conn.close()

    return send_file(
        info["path"],
        mimetype="application/zip",
        as_attachment=True,
        download_name=info["filename"],
    )


@app.route("/admin/api/backup/create", methods=["POST"])
@admin_required
def admin_create_local_backup():
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        with _auto_backup_lock:
            info = create_full_backup_zip(conn, Config, ev_title, backup_type="manual")
        backups = list_local_backups(Config.BACKUP_FOLDER)
        _record_admin_audit(
            category="important",
            action="BACKUP_CREATED",
            title="Created Local System Backup",
            details=f"File: {info['filename']} ({info['size_label']})",
            target_label="System Backup",
        )
        return jsonify(
            {
                "success": True,
                "backup": {
                    "filename": info["filename"],
                    "path": info["path"],
                    "size_label": info["size_label"],
                    "created_at": info["created_at"],
                    "receipts_count": info["receipts_count"],
                    "ppts_count": info["ppts_count"],
                    "teams_count": info["teams_count"],
                    "removed_old_count": info.get("removed_old_count", 0),
                },
                "backups": backups,
            }
        )
    except Exception as exc:
        return jsonify({"success": False, "error": f"Backup creation failed: {exc}"}), 500
    finally:
        conn.close()


@app.route("/admin/backup/download/<path:filename>")
@admin_required
def admin_download_local_backup(filename):
    safe_name, full_path = _resolve_safe_backup_path(filename)
    if not full_path or not os.path.isfile(full_path):
        return "Backup file not found.", 404
    return send_file(
        full_path,
        mimetype="application/zip",
        as_attachment=True,
        download_name=safe_name,
    )


@app.route("/admin/api/backup/<path:filename>", methods=["DELETE"])
@admin_required
def admin_delete_local_backup(filename):
    err_resp = _verify_double_delete_request("DELETE", "this local backup file")
    if err_resp:
        return err_resp
    _, full_path = _resolve_safe_backup_path(filename)
    if not full_path or not os.path.isfile(full_path):
        return jsonify({"success": False, "error": "Backup file not found."}), 404
    try:
        os.remove(full_path)
    except OSError as exc:
        return jsonify({"success": False, "error": f"Could not delete backup: {exc}"}), 500
    _record_admin_audit(
        category="important",
        action="BACKUP_DELETED",
        title="Deleted Local Backup",
        details=f"Removed backup file: {os.path.basename(full_path)}",
        target_label="System Backup",
    )
    return jsonify({"success": True, "backups": list_local_backups(Config.BACKUP_FOLDER)})


@app.route("/admin/api/backup/auto-toggle", methods=["POST"])
@admin_required
def admin_toggle_auto_backup():
    """Enables or stops the 12-hour automatic system backup scheduler."""
    data = request.get_json(silent=True) or {}
    conn = get_connection(autocommit=False)
    try:
        settings = get_settings_dict(conn)
        current_enabled = _is_auto_backup_enabled(settings)
        if "enabled" in data:
            new_enabled = bool(data.get("enabled"))
        else:
            new_enabled = not current_enabled

        with conn.cursor() as cur:
            _upsert_setting(cur, "auto_backup_enabled", "true" if new_enabled else "false")
            _log_admin_audit_tx(
                cur,
                category="important",
                action="AUTO_BACKUP_TOGGLED",
                title=f"Auto Backup {'Enabled' if new_enabled else 'Stopped'}",
                details=f"12-hour scheduled automatic backup switched {'ON' if new_enabled else 'OFF (Stopped)'}.",
                target_label="System Backup",
            )
        conn.commit()

        with _auto_backup_lock:
            state = load_backup_state(Config.BACKUP_FOLDER)
            state["auto_backup_enabled"] = new_enabled
            save_backup_state(Config.BACKUP_FOLDER, state)

        return jsonify({"success": True, "auto_backup_enabled": new_enabled})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


if __name__ == "__main__":
    ensure_database_and_tables()
    _start_auto_backup_scheduler()
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=os.getenv("FLASK_ENV") == "development")
