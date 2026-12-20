import hmac
import io
import json
import os
import re
import threading
import uuid
import zipfile
from datetime import datetime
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
from PIL import Image, ImageOps
from pypdf import PdfReader
from werkzeug.utils import secure_filename

from config import Config
from db import (
    CERT_TEMPLATE_CATEGORIES,
    default_cert_layout_dict,
    ensure_database_and_tables,
    get_connection,
    get_settings_dict,
)
from demo_receipt import extract_upi_id, generate_demo_payment_screenshot
from mailer import (
    _resolve_smtp_config,
    open_smtp_connection,
    send_team_certificates_email,
    test_smtp_connection,
)
from pdf_generator import (
    filter_certificate_registrations,
    generate_certificate_pdf,
    generate_detailed_feedback_pdf,
    generate_staff_event_report_pdf,
    generate_team_participations_pdf,
    generate_team_verification_pdf,
    generate_winners_list_pdf,
)
from qr_cropper import crop_qr_image, detect_qr_crop_box

app = Flask(__name__)
app.config.from_object(Config)

os.makedirs(Config.RECEIPT_UPLOAD_FOLDER, exist_ok=True)
os.makedirs(Config.PPT_UPLOAD_FOLDER, exist_ok=True)
os.makedirs(Config.QR_UPLOAD_FOLDER, exist_ok=True)
os.makedirs(Config.CERT_TEMPLATE_UPLOAD_FOLDER, exist_ok=True)

_db_init_lock = threading.Lock()
_db_initialized = False


@app.before_request
def _ensure_db_once():
    global _db_initialized
    if _db_initialized:
        return
    with _db_init_lock:
        if not _db_initialized:
            ensure_database_and_tables()
            _db_initialized = True

NAME_REGEX = re.compile(r"^[A-Za-z ]+$")
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
LOGO_PATH = os.path.join(app.root_path, "static", "images", "college_logo.png")


def _allowed_file(filename, allowed_set):
    if not filename or "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in allowed_set


def _normalize_name(raw_name):
    cleaned = " ".join((raw_name or "").strip().split())
    return cleaned


def _validate_participant_name(name):
    if not name or len(name) < 2 or len(name) > 100:
        return False
    return bool(NAME_REGEX.match(name))


def _is_admin_authenticated():
    return bool(session.get("is_admin") and session.get("admin_secret_ok"))


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not _is_admin_authenticated():
            if request.path.startswith("/admin/api"):
                return jsonify({"success": False, "error": "Admin authentication required."}), 401
            return redirect(url_for("admin_login"))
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
            SELECT er.*, e.name AS event_name, e.slug AS event_slug, e.display_order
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


def _get_event_title(settings=None):
    val = ((settings or {}).get("event_title") or "").strip()
    return val or "EYIS-2k'27"


def _is_eyis_ended(settings=None):
    return str((settings or {}).get("eyis_ended", "false")).strip().lower() == "true"


def _is_team_login_disabled(settings=None):
    return str((settings or {}).get("team_login_disabled", "false")).strip().lower() == "true"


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
        "eyis_ended": _is_eyis_ended(settings),
        "team_login_disabled": _is_team_login_disabled(settings),
    }


def _template_category_for_rank(winner_rank):
    return {1: "first", 2: "second", 3: "third"}.get(winner_rank, "participation")


def _get_active_cert_templates(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT * FROM certificate_templates
            WHERE is_active = 1
            ORDER BY id DESC
            """
        )
        rows = cur.fetchall()
    active = {}
    for row in rows:
        cat = row["category"]
        if cat not in active:
            active[cat] = row
    return active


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
            events_with_winners = _fetch_events_with_winners(conn)
            overall_winner, overall_runner = _fetch_overall_winners(conn, settings)
            return render_template(
                "index_ended.html",
                events=events,
                events_with_winners=events_with_winners,
                overall_winner=overall_winner,
                overall_runner=overall_runner,
                eyis_ended_at=(settings.get("eyis_ended_at") or "").strip(),
                event_date=(settings.get("event_date") or "").strip(),
                feedback_enabled=_is_feedback_enabled(settings),
                logged_in_team=bool(session.get("team_id")),
            )
    finally:
        conn.close()
    return render_template(
        "index.html",
        overall_rules=settings.get("overall_rules", ""),
        events=events,
        logged_in_team=bool(session.get("team_id")),
    )


def _payment_qr_info():
    if os.path.exists(Config.PAYMENT_QR_PATH):
        return True, int(os.path.getmtime(Config.PAYMENT_QR_PATH))
    return False, 0


@app.route("/payment-qr.png")
def serve_payment_qr():
    if not os.path.exists(Config.PAYMENT_QR_PATH):
        return "Payment QR code not configured.", 404
    with open(Config.PAYMENT_QR_PATH, "rb") as qf:
        data = qf.read()
    resp = send_file(io.BytesIO(data), mimetype="image/png", as_attachment=False)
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
    qr_path = Config.PAYMENT_QR_PATH if os.path.exists(Config.PAYMENT_QR_PATH) else None
    buf = generate_demo_payment_screenshot(
        upi_id=upi_id,
        amount=Config.FEE_PER_PARTICIPANT,
        qr_path=qr_path,
        payee_name=payee_name,
    )
    resp = send_file(buf, mimetype="image/png", as_attachment=False)
    resp.headers["Cache-Control"] = "no-store, max-age=0"
    return resp


@app.route("/register")
def register_page():
    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        g._cached_settings = settings
        if _is_eyis_ended(settings):
            return render_template(
                "register.html",
                registration_closed=True,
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
            cur.execute(
                """
                SELECT c.id, c.name
                FROM colleges c
                WHERE EXISTS (
                    SELECT 1
                    FROM departments d
                    WHERE d.college_id = c.id
                      AND NOT EXISTS (
                          SELECT 1
                          FROM teams t
                          WHERE t.verification_status = 'APPROVED'
                            AND (
                                (t.college_id = c.id AND t.department_id = d.id)
                                OR (
                                    LOWER(TRIM(t.college_name)) = LOWER(TRIM(c.name))
                                    AND LOWER(TRIM(t.department_name)) = LOWER(TRIM(d.name))
                                )
                            )
                      )
                )
                ORDER BY c.name ASC
                """
            )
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

    college_id_raw = request.form.get("college_id", "").strip()
    department_id_raw = request.form.get("department_id", "").strip()
    other_college_name = _normalize_name(request.form.get("other_college_name"))
    other_department_name = _normalize_name(request.form.get("other_department_name"))
    leader_email = (request.form.get("leader_email") or "").strip().lower()
    events_raw = request.form.get("events_json", "{}")

    is_other_college = college_id_raw == "other"
    if is_other_college:
        if not other_college_name or len(other_college_name) < 3 or len(other_college_name) > 255:
            return jsonify({"success": False, "error": "Please enter a valid College Name (3–255 characters)."}), 400
        if not other_department_name or len(other_department_name) < 2 or len(other_department_name) > 255:
            return jsonify({"success": False, "error": "Please enter a valid Department Name (2–255 characters)."}), 400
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

    ppt_file = request.files.get("paper_ppt")

    conn = get_connection(autocommit=False)
    saved_paths = []
    try:
        with conn.cursor() as cur:
            if is_other_college:
                college = {"id": None, "name": other_college_name}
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
            if not is_other_college:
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

            if ppt_required:
                if not ppt_file or not ppt_file.filename:
                    conn.rollback()
                    return jsonify(
                        {
                            "success": False,
                            "error": "Paper Presentation requires uploading a .ppt, .pptx, or .pdf file.",
                        }
                    ), 400
                if not _allowed_file(ppt_file.filename, Config.ALLOWED_PPT_EXTENSIONS):
                    conn.rollback()
                    return jsonify(
                        {
                            "success": False,
                            "error": "Paper Presentation file must be in .ppt, .pptx, or .pdf format.",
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
                ppt_orig = secure_filename(ppt_file.filename)
                ppt_disk_name = f"{uuid.uuid4().hex}_{ppt_orig}"
                ppt_disk_path = os.path.join(Config.PPT_UPLOAD_FOLDER, ppt_disk_name)
                ppt_file.save(ppt_disk_path)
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

        conn.commit()

        session["team_id"] = team_id
        session["team_email"] = leader_email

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

    registered_events = _group_registrations_by_event(regs)
    registered_event_ids = {ev["event_id"] for ev in registered_events}
    just_registered = request.args.get("registered") == "1"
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
        feedback_enabled=feedback_enabled,
        feedback_by_event=feedback_by_event,
        general_feedback=general_feedback,
        just_registered=just_registered,
        whatsapp_group_link=whatsapp_group_link,
        valedictory_timing=valedictory_timing,
        valedictory_venue=valedictory_venue,
    )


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
                            "Lot Number access is locked to prevent unauthorized access or edits — "
                            "only the Team Leader / Coordinator can log in using their registered email to view or update feedback."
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
                            "Lot Number access is now locked — please log in with the Team Leader / Coordinator Email to view or update feedback."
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

    registered_events = _group_registrations_by_event(regs) if team else []
    registered_event_ids = {ev["event_id"] for ev in registered_events}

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

            if not is_email_authenticated and _team_has_any_feedback(cur, team_id):
                conn.rollback()
                session.pop("feedback_team_id", None)
                return jsonify(
                    {
                        "success": False,
                        "locked": True,
                        "error": (
                            f"Feedback for Lot Number {team['lot_number']} has already been submitted. "
                            "Further submissions or edits via Lot Number are disabled — only the Team Leader / Coordinator "
                            "can submit or edit feedback by logging in with their Team Leader Email."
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
        locked_after_submit = False
        if not is_email_authenticated:
            session.pop("feedback_team_id", None)
            locked_after_submit = True
        return jsonify(
            {
                "success": True,
                "saved_count": len(entries_to_save),
                "saved_general": bool(general_entry),
                "locked_after_submit": locked_after_submit,
            }
        )
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": f"Could not save feedback: {exc}"}), 500
    finally:
        conn.close()


# ---------------- Admin Authentication & Panel ---------------- #


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if _is_admin_authenticated():
        return redirect(url_for("admin_dashboard"))

    if request.args.get("reset") == "1":
        session.pop("admin_pending_secret", None)
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        step = (request.form.get("step") or "credentials").strip()
        if step == "secret":
            if not session.get("admin_pending_secret"):
                flash("Please sign in with username and password first.", "error")
                return redirect(url_for("admin_login"))
            secret_code = (request.form.get("secret_code") or "").strip()
            if hmac.compare_digest(secret_code, Config.ADMIN_SECRET_CODE):
                session.pop("admin_pending_secret", None)
                session["is_admin"] = True
                session["admin_secret_ok"] = True
                return redirect(url_for("admin_dashboard"))
            flash("Invalid admin secret code.", "error")
            return render_template("admin_login.html", verify_secret=True)

        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        valid_user = hmac.compare_digest(username, Config.ADMIN_USERNAME)
        valid_pass = hmac.compare_digest(password, Config.ADMIN_PASSWORD)
        if valid_user and valid_pass:
            session["admin_pending_secret"] = True
            return render_template("admin_login.html", verify_secret=True)
        flash("Invalid admin username or password.", "error")

    return render_template("admin_login.html", verify_secret=bool(session.get("admin_pending_secret")))


@app.route("/admin/logout")
def admin_logout():
    session.pop("is_admin", None)
    session.pop("admin_secret_ok", None)
    session.pop("admin_pending_secret", None)
    return redirect(url_for("admin_login"))


@app.route("/admin")
@admin_required
def admin_dashboard():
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
                SELECT er.*, e.name AS event_name, e.display_order,
                       t.lot_number, t.college_name, t.department_name, t.leader_email, t.verification_status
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

    has_qr, qr_ver = _payment_qr_info()
    events_with_winners_count = sum(
        1 for ev in events if any(e.get("winner_rank") for e in team_entries_by_event.get(ev["id"], []))
    )
    return render_template(
        "admin_dashboard.html",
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
            "feedback_count": feedback_count,
            "events_with_winners_count": events_with_winners_count,
        },
        env_smtp_configured=bool(Config.SMTP_USERNAME and Config.SMTP_PASSWORD),
        has_payment_qr=has_qr,
        qr_version=qr_ver,
    )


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

            if team["verification_status"] == "APPROVED" and team["lot_number"] is not None:
                conn.commit()
                return jsonify({"success": True, "lot_number": team["lot_number"]})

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
                conn.rollback()
                return jsonify(
                    {
                        "success": False,
                        "error": (
                            f"{team['college_name']} ({team['department_name']}) is already approved "
                            f"under Lot #{existing_approved['lot_number']}."
                        ),
                    }
                ), 409

            cur.execute(
                "SELECT lot_number FROM teams WHERE lot_number IS NOT NULL ORDER BY lot_number DESC LIMIT 1 FOR UPDATE"
            )
            top_row = cur.fetchone()
            max_lot = (
                int(top_row["lot_number"])
                if top_row and top_row["lot_number"] is not None
                else (Config.STARTING_LOT_NUMBER - 1)
            )
            lot_number = max(Config.STARTING_LOT_NUMBER, max_lot + 1)

            cur.execute(
                """
                UPDATE teams
                SET lot_number = %s,
                    verification_status = 'APPROVED',
                    verified_at = NOW(),
                    rejection_reason = NULL
                WHERE id = %s
                """,
                (lot_number, team_id),
            )
        conn.commit()
        return jsonify({"success": True, "lot_number": lot_number})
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
            cur.execute("SELECT verification_status FROM teams WHERE id = %s FOR UPDATE", (team_id,))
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
        conn.commit()
        return jsonify({"success": True})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/teams/<int:team_id>", methods=["DELETE"])
@admin_required
def admin_delete_team(team_id):
    data = request.get_json(silent=True) or {}
    confirm_phrase = (data.get("confirm_phrase") or "").strip().upper()

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT verification_status, payment_receipt_path, ppt_path FROM teams WHERE id = %s FOR UPDATE",
                (team_id,),
            )
            row = cur.fetchone()
            if not row:
                conn.rollback()
                return jsonify({"success": False, "error": "Team not found."}), 404
            if row["verification_status"] == "APPROVED" and confirm_phrase != "DELETE":
                conn.rollback()
                return jsonify(
                    {
                        "success": False,
                        "error": "Double confirmation required. Please type DELETE to remove an approved team.",
                    }
                ), 400
            cur.execute("DELETE FROM teams WHERE id = %s", (team_id,))
        conn.commit()
        for p in (row["payment_receipt_path"], row["ppt_path"]):
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        return jsonify({"success": True})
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
        if os.path.exists(Config.PAYMENT_QR_PATH):
            os.remove(Config.PAYMENT_QR_PATH)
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
        return jsonify({"success": True, "college": {"id": new_id, "name": name}})
    except Exception as exc:
        return jsonify({"success": False, "error": f"Could not add college (maybe duplicate): {exc}"}), 400
    finally:
        conn.close()


@app.route("/admin/api/colleges/<int:college_id>", methods=["PUT", "DELETE"])
@admin_required
def admin_manage_college(college_id):
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            if request.method == "PUT":
                data = request.get_json(silent=True) or {}
                name = (data.get("name") or "").strip()
                if not name:
                    return jsonify({"success": False, "error": "College name is required."}), 400
                cur.execute("UPDATE colleges SET name = %s WHERE id = %s", (name, college_id))
                return jsonify({"success": True})
            else:
                cur.execute("DELETE FROM colleges WHERE id = %s", (college_id,))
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
            cur.execute(
                "INSERT INTO departments (college_id, name) VALUES (%s, %s)",
                (int(college_id), name),
            )
            new_id = cur.lastrowid
        return jsonify({"success": True, "department": {"id": new_id, "college_id": int(college_id), "name": name}})
    except Exception as exc:
        return jsonify({"success": False, "error": f"Could not add department: {exc}"}), 400
    finally:
        conn.close()


@app.route("/admin/api/departments/<int:dept_id>", methods=["PUT", "DELETE"])
@admin_required
def admin_manage_department(dept_id):
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            if request.method == "PUT":
                data = request.get_json(silent=True) or {}
                name = (data.get("name") or "").strip()
                if not name:
                    return jsonify({"success": False, "error": "Department name is required."}), 400
                cur.execute("UPDATE departments SET name = %s WHERE id = %s", (name, dept_id))
                return jsonify({"success": True})
            else:
                cur.execute("DELETE FROM departments WHERE id = %s", (dept_id,))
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
        "overall_rules",
        "payment_instructions",
        "payment_upi_id",
        "payment_payee_name",
        "payment_upi_mc",
        "event_date",
        "valedictory_timing",
        "valedictory_venue",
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
        "feedback_enabled",
        "overall_winner_team_id",
        "overall_runner_team_id",
    }
    if "event_title" in data:
        ev_title = " ".join(str(data.get("event_title") or "").strip().split())
        if not ev_title or len(ev_title) < 2 or len(ev_title) > 80:
            return jsonify({"success": False, "error": "Competition / Symposium Title must be 2–80 characters."}), 400
        data["event_title"] = ev_title

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            for k, v in data.items():
                if k in allowed_keys:
                    cur.execute(
                        """
                        INSERT INTO settings (setting_key, setting_value)
                        VALUES (%s, %s)
                        ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
                        """,
                        (k, str(v)),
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
            for label, tid in (("Overall Winner", winner_raw), ("Overall Runner-Up", runner_raw)):
                if tid:
                    cur.execute(
                        "SELECT id FROM teams WHERE id = %s AND verification_status = 'APPROVED'",
                        (int(tid),),
                    )
                    if not cur.fetchone():
                        conn.rollback()
                        return jsonify({"success": False, "error": f"Selected {label} team is not approved."}), 400
            _upsert_setting(cur, "overall_winner_team_id", winner_raw)
            _upsert_setting(cur, "overall_runner_team_id", runner_raw)
        conn.commit()
        return jsonify({"success": True})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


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
        conn.commit()
        return jsonify({"success": True, "team_login_disabled": new_disabled})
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
            if disable_team_login:
                _upsert_setting(cur, "team_login_disabled", "true")
        conn.commit()
        return jsonify({"success": True, "eyis_ended": True, "team_login_disabled": disable_team_login})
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
            if enable_team_login:
                _upsert_setting(cur, "team_login_disabled", "false")
        conn.commit()
        return jsonify({"success": True, "eyis_ended": False})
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
    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM event_feedback WHERE id = %s", (feedback_id,))
            deleted = cur.rowcount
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
    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM general_feedback WHERE id = %s", (gf_id,))
            deleted = cur.rowcount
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
            cur.execute("SELECT team_id FROM event_registrations WHERE id = %s", (reg_id,))
            row = cur.fetchone()
            if not row:
                conn.rollback()
                return jsonify({"success": False, "error": "Registration entry not found."}), 404
            team_id = row["team_id"]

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
        conn.commit()
        return jsonify({"success": True, "participant_name": new_name, "unique_participant_count": unique_count})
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


@app.route("/admin/files/download-all-ppts")
@admin_required
def admin_download_all_ppts():
    """
    Packages all approved teams' Paper Presentation files (.ppt/.pptx/.pdf)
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


@app.route("/admin/reports/event-pdf")
@admin_required
def admin_export_event_pdf():
    event_id_raw = request.args.get("event_id", "all")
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
                    """
                    SELECT t.lot_number, er.participant_name, t.college_name, t.department_name
                    FROM event_registrations er
                    JOIN teams t ON t.id = er.team_id
                    WHERE er.event_id = %s AND t.verification_status = 'APPROVED'
                    ORDER BY t.lot_number ASC, er.slot_index ASC
                    """,
                    (ev["id"],),
                )
                rows = cur.fetchall()
                events_with_rows.append({"event": ev, "rows": rows})
    finally:
        conn.close()

    ev_slug = _safe_zip_part(ev_title)
    pdf_buf = generate_staff_event_report_pdf(events_with_rows, event_title=ev_title)
    fname = (
        f"{ev_slug}_Event_Report_{events_with_rows[0]['event']['slug']}.pdf"
        if len(events_with_rows) == 1
        else f"{ev_slug}_All_Events_Staff_Report.pdf"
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
            for ev_id_str, ranks in winners_map.items():
                if not str(ev_id_str).isdigit() or not isinstance(ranks, dict):
                    continue
                ev_id = int(ev_id_str)
                used_team_ids = set()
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
        conn.commit()
        return jsonify({"success": True})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/certificate/preview")
@admin_required
def admin_preview_certificate():
    rank_raw = request.args.get("rank", "")
    winner_rank = int(rank_raw) if rank_raw in ("1", "2", "3") else None
    reg_id_raw = request.args.get("reg_id", "")
    tpl_id_raw = request.args.get("template_id", "")

    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        ev_slug = _safe_zip_part(ev_title)
        event_date = settings.get("event_date", "7th January, 2027")
        active_templates = _get_active_cert_templates(conn)

        override_tpl = None
        if tpl_id_raw.isdigit():
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM certificate_templates WHERE id = %s", (int(tpl_id_raw),))
                override_tpl = cur.fetchone()
                if override_tpl and override_tpl["category"] in ("first", "second", "third"):
                    winner_rank = {"first": 1, "second": 2, "third": 3}[override_tpl["category"]]
                elif override_tpl and override_tpl["category"] == "participation":
                    winner_rank = None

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
                    cat = _template_category_for_rank(row["winner_rank"])
                    buf = generate_certificate_pdf(
                        participant_name=row["participant_name"],
                        college_name=row["college_name"],
                        department_name=row["department_name"],
                        event_name=row["event_name"],
                        winner_rank=row["winner_rank"],
                        event_date=event_date,
                        logo_path=LOGO_PATH,
                        event_title=ev_title,
                        template_record=override_tpl or active_templates.get(cat),
                    )
                    return send_file(
                        buf,
                        mimetype="application/pdf",
                        as_attachment=False,
                        download_name="Certificate_Preview.pdf",
                    )
    finally:
        conn.close()

    cat = _template_category_for_rank(winner_rank)
    buf = generate_certificate_pdf(
        participant_name="Sample Participant",
        college_name="Sample Arts & Science College",
        department_name="B.Sc. Information Technology",
        event_name="Software Contest",
        winner_rank=winner_rank,
        event_date=event_date,
        logo_path=LOGO_PATH,
        event_title=ev_title,
        template_record=override_tpl or active_templates.get(cat),
    )
    return send_file(
        buf,
        mimetype="application/pdf",
        as_attachment=False,
        download_name=f"{ev_slug}_Certificate_Preview.pdf",
    )


def _safe_zip_part(text):
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(text))
    return "_".join(filter(None, cleaned.split("_"))) or "item"


@app.route("/admin/certificates/download-zip")
@admin_required
def admin_download_certificates_zip():
    """
    Downloads generated certificates as PDFs packaged into a ZIP file.
    - team_id=<id>: ZIP containing that team's certificate PDFs.
    - team_id=all&type=all: ZIP containing one folder per team/college with their certificate PDFs.
    - team_id=all&type=winners: ZIP containing ONLY 1st/2nd/3rd place winner certificates across all events.
    """
    team_id_raw = request.args.get("team_id", "all")
    cert_type = (request.args.get("type") or "all").strip().lower()
    winners_only = cert_type == "winners"

    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        ev_slug = _safe_zip_part(ev_title)
        event_date = settings.get("event_date", "7th January, 2027")
        active_templates = _get_active_cert_templates(conn)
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
                if not winner_rows:
                    return "No event winners have been selected yet.", 404

                zip_buf = io.BytesIO()
                with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
                    for reg in winner_rows:
                        cat = _template_category_for_rank(reg["winner_rank"])
                        pdf_buf = generate_certificate_pdf(
                            participant_name=reg["participant_name"],
                            college_name=reg["college_name"],
                            department_name=reg["department_name"],
                            event_name=reg["event_name"],
                            winner_rank=reg["winner_rank"],
                            event_date=event_date,
                            logo_path=LOGO_PATH,
                            event_title=ev_title,
                            template_record=active_templates.get(cat),
                        )
                        ev_folder = f"{int(reg['display_order']):02d}_{_safe_zip_part(reg['event_name'])}"
                        pdf_name = (
                            f"{ev_slug}_Place{reg['winner_rank']}_Lot{reg['lot_number']}"
                            f"_{_safe_zip_part(reg['college_name'])}_{_safe_zip_part(reg['participant_name'])}.pdf"
                        )
                        zf.writestr(f"{ev_folder}/{pdf_name}", pdf_buf.read())

                zip_buf.seek(0)
                return send_file(
                    zip_buf,
                    mimetype="application/zip",
                    as_attachment=True,
                    download_name=f"{ev_slug}_All_Events_Winners_Certificates.zip",
                )

            if team_id_raw != "all" and team_id_raw.isdigit():
                cur.execute(
                    "SELECT * FROM teams WHERE id = %s AND verification_status = 'APPROVED'",
                    (int(team_id_raw),),
                )
                teams = cur.fetchall()
            else:
                cur.execute("SELECT * FROM teams WHERE verification_status = 'APPROVED' ORDER BY lot_number ASC")
                teams = cur.fetchall()

            if not teams:
                return "No registered teams found.", 404

            zip_buf = io.BytesIO()
            with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
                single_team = len(teams) == 1 and team_id_raw != "all"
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
                    if not regs:
                        continue

                    lot_no = team["lot_number"]
                    college_slug = _safe_zip_part(team["college_name"])

                    cert_regs = filter_certificate_registrations(regs)
                    for reg in cert_regs:
                        cat = _template_category_for_rank(reg.get("winner_rank"))
                        pdf_buf = generate_certificate_pdf(
                            participant_name=reg["participant_name"],
                            college_name=team["college_name"],
                            department_name=team["department_name"],
                            event_name=reg["event_name"],
                            winner_rank=reg.get("winner_rank"),
                            event_date=event_date,
                            logo_path=LOGO_PATH,
                            event_title=ev_title,
                            template_record=active_templates.get(cat),
                        )
                        rank_tag = (
                            f"Winner_{reg['winner_rank']}"
                            if reg.get("winner_rank") in (1, 2, 3)
                            else "Participation"
                        )
                        pdf_name = (
                            f"{ev_slug}_Lot{lot_no}_{_safe_zip_part(reg['event_name'])}"
                            f"_{_safe_zip_part(reg['participant_name'])}_{rank_tag}.pdf"
                        )
                        arcname = (
                            pdf_name
                            if single_team
                            else f"Lot_{lot_no}_{college_slug}/{pdf_name}"
                        )
                        zf.writestr(arcname, pdf_buf.read())

            zip_buf.seek(0)
            if len(teams) == 1 and team_id_raw != "all":
                t0 = teams[0]
                dl_name = f"{ev_slug}_Lot{t0['lot_number']}_{_safe_zip_part(t0['college_name'])}_Certificates.zip"
            else:
                dl_name = f"{ev_slug}_All_Colleges_Certificates.zip"

            return send_file(
                zip_buf,
                mimetype="application/zip",
                as_attachment=True,
                download_name=dl_name,
            )
    finally:
        conn.close()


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


@app.route("/admin/api/send-certificates", methods=["POST"])
@admin_required
def admin_send_certificates():
    data = request.get_json(silent=True) or {}
    team_id_target = data.get("team_id")  # None/"all" or specific team_id
    confirm_phrase = (data.get("confirm_phrase") or "").strip().upper()
    if confirm_phrase != "PUBLISH":
        return jsonify(
            {
                "success": False,
                "error": "Second-step confirmation failed. Please type PUBLISH to confirm sending certificates and receipts.",
            }
        ), 400

    conn = get_connection(autocommit=True)
    smtp_server = None
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        active_templates = _get_active_cert_templates(conn)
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
        failed_count = 0

        for team in teams:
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

            try:
                subject, smtp_server = send_team_certificates_email(
                    team, regs, settings, LOGO_PATH, server=smtp_server, active_templates=active_templates
                )
                status = "SENT"
                err_msg = None
                sent_count += 1
            except Exception as exc:
                subject = f"{ev_title} Certificates & Payment Receipt | Lot #{team['lot_number']}"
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

        return jsonify(
            {
                "success": failed_count == 0,
                "sent_count": sent_count,
                "failed_count": failed_count,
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


# ---------------- Admin Certificate Templates (Separate Page & History) ---------------- #


_CERT_CATEGORY_META = {
    "first": {"label": "1st Place (First Winner)", "badge": "1st Place"},
    "second": {"label": "2nd Place (Second Winner)", "badge": "2nd Place"},
    "third": {"label": "3rd Place (Third Winner)", "badge": "3rd Place"},
    "participation": {"label": "Participation Certificate", "badge": "Participation"},
}


def _sanitize_layout_payload(raw_layout, category):
    base = default_cert_layout_dict(category)
    if not isinstance(raw_layout, dict):
        return base
    allowed_fonts = {
        "Helvetica",
        "Helvetica-Bold",
        "Helvetica-Oblique",
        "Helvetica-BoldOblique",
        "Times-Roman",
        "Times-Bold",
        "Times-Italic",
        "Times-BoldItalic",
        "Courier",
        "Courier-Bold",
    }
    for key, defaults in base.items():
        incoming = raw_layout.get(key)
        if not isinstance(incoming, dict):
            continue
        defaults["enabled"] = bool(incoming.get("enabled", defaults["enabled"]))
        try:
            defaults["x_pct"] = max(0.0, min(100.0, round(float(incoming.get("x_pct", defaults["x_pct"])), 2)))
        except (TypeError, ValueError):
            pass
        try:
            defaults["y_pct"] = max(0.0, min(100.0, round(float(incoming.get("y_pct", defaults["y_pct"])), 2)))
        except (TypeError, ValueError):
            pass
        try:
            defaults["font_size"] = max(8, min(72, int(round(float(incoming.get("font_size", defaults["font_size"]))))))
        except (TypeError, ValueError):
            pass
        try:
            defaults["max_width_pct"] = max(
                20.0, min(96.0, round(float(incoming.get("max_width_pct", defaults["max_width_pct"])), 1))
            )
        except (TypeError, ValueError):
            pass
        font_family = str(incoming.get("font_family") or defaults["font_family"])
        if font_family in allowed_fonts:
            defaults["font_family"] = font_family
        col = str(incoming.get("color") or defaults["color"]).strip()
        if re.match(r"^#[0-9A-Fa-f]{6}$", col):
            defaults["color"] = col
        align = str(incoming.get("align") or defaults["align"]).strip().lower()
        if align in ("left", "center", "right"):
            defaults["align"] = align
        defaults["prefix"] = str(incoming.get("prefix") or "")[:40]
        defaults["suffix"] = str(incoming.get("suffix") or "")[:40]
    return base


@app.route("/admin/certificate-templates")
@admin_required
def admin_certificate_templates():
    selected_cat = (request.args.get("category") or "first").strip().lower()
    if selected_cat not in CERT_TEMPLATE_CATEGORIES:
        selected_cat = "first"

    conn = get_connection(autocommit=True)
    try:
        settings = get_settings_dict(conn)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT * FROM certificate_templates
                ORDER BY FIELD(category, 'first', 'second', 'third', 'participation'), version_number DESC, id DESC
                """
            )
            all_rows = cur.fetchall()
    finally:
        conn.close()

    history_by_cat = {c: [] for c in CERT_TEMPLATE_CATEGORIES}
    active_by_cat = {}
    for row in all_rows:
        item = dict(row)
        try:
            item["layout"] = _sanitize_layout_payload(json.loads(item.get("layout_json") or "{}"), item["category"])
        except (TypeError, ValueError):
            item["layout"] = default_cert_layout_dict(item["category"])
        cat = item["category"]
        if cat in history_by_cat:
            history_by_cat[cat].append(item)
            if item["is_active"] and cat not in active_by_cat:
                active_by_cat[cat] = item

    return render_template(
        "admin_cert_templates.html",
        selected_cat=selected_cat,
        category_meta=_CERT_CATEGORY_META,
        categories=CERT_TEMPLATE_CATEGORIES,
        history_by_cat=history_by_cat,
        active_by_cat=active_by_cat,
        event_date=(settings.get("event_date") or "7th January, 2027").strip(),
    )


@app.route("/admin/certificate-templates/file/<int:tpl_id>")
@admin_required
def admin_serve_cert_template_file(tpl_id):
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT template_type, file_path, original_filename FROM certificate_templates WHERE id = %s",
                (tpl_id,),
            )
            row = cur.fetchone()
    finally:
        conn.close()

    if not row or row["template_type"] == "builtin" or not row["file_path"] or not os.path.exists(row["file_path"]):
        return "Template file not found.", 404
    resp = send_file(row["file_path"], as_attachment=False, download_name=row["original_filename"] or "template")
    resp.headers["Cache-Control"] = "no-store, max-age=0"
    return resp


@app.route("/admin/api/certificate-templates/upload", methods=["POST"])
@admin_required
def admin_upload_cert_template():
    category = (request.form.get("category") or "").strip().lower()
    if category not in CERT_TEMPLATE_CATEGORIES:
        return jsonify({"success": False, "error": "Invalid certificate category."}), 400

    tpl_file = request.files.get("template_file")
    if not tpl_file or not tpl_file.filename:
        return jsonify({"success": False, "error": "Please select a certificate template file (PNG, JPG, WEBP, or PDF)."}), 400
    if not _allowed_file(tpl_file.filename, Config.ALLOWED_CERT_TEMPLATE_EXTENSIONS):
        return jsonify(
            {"success": False, "error": "Certificate template must be a PNG, JPG, JPEG, WEBP, or PDF file."}
        ), 400

    orig_name = secure_filename(tpl_file.filename)
    ext = orig_name.rsplit(".", 1)[1].lower()
    tpl_name = " ".join((request.form.get("template_name") or "").strip().split())
    if not tpl_name:
        tpl_name = os.path.splitext(orig_name)[0][:140] or f"Custom {category.title()} Template"
    notes = (request.form.get("notes") or "").strip()[:250] or f"Uploaded {ext.upper()} template"

    disk_name = f"{category}_{uuid.uuid4().hex}_{orig_name}"
    disk_path = os.path.join(Config.CERT_TEMPLATE_UPLOAD_FOLDER, disk_name)
    tpl_file.save(disk_path)

    try:
        if ext == "pdf":
            reader = PdfReader(disk_path)
            if not reader.pages:
                raise ValueError("Uploaded PDF has no pages.")
            p0 = reader.pages[0]
            page_w = float(p0.mediabox.width)
            page_h = float(p0.mediabox.height)
            tpl_type = "pdf"
        else:
            with Image.open(disk_path) as raw_im:
                im = ImageOps.exif_transpose(raw_im)
                if im.size != raw_im.size or ext == "webp":
                    norm_path = os.path.splitext(disk_path)[0] + "_norm.png"
                    im.save(norm_path, format="PNG")
                    if os.path.exists(disk_path):
                        os.remove(disk_path)
                    disk_path = norm_path
                iw, ih = im.size
            if iw >= ih:
                page_w = 841.89
                page_h = page_w * (float(ih) / float(max(1, iw)))
            else:
                page_h = 841.89
                page_w = page_h * (float(iw) / float(max(1, ih)))
            tpl_type = "image"
    except Exception as exc:
        if os.path.exists(disk_path):
            try:
                os.remove(disk_path)
            except OSError:
                pass
        return jsonify({"success": False, "error": f"Invalid template file: {exc}"}), 400

    conn = get_connection(autocommit=False)
    try:
        settings = get_settings_dict(conn)
        ev_title = _get_event_title(settings)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COALESCE(MAX(version_number), 0) AS max_ver FROM certificate_templates WHERE category = %s",
                (category,),
            )
            next_ver = int(cur.fetchone()["max_ver"]) + 1

            cur.execute(
                """
                SELECT template_type, layout_json FROM certificate_templates
                WHERE category = %s AND is_active = 1
                ORDER BY id DESC LIMIT 1
                """,
                (category,),
            )
            prev_row = cur.fetchone()
            layout_dict = default_cert_layout_dict(category)
            if prev_row and prev_row["template_type"] in ("image", "pdf"):
                try:
                    layout_dict = _sanitize_layout_payload(json.loads(prev_row["layout_json"] or "{}"), category)
                except (TypeError, ValueError):
                    pass

            cur.execute("UPDATE certificate_templates SET is_active = 0 WHERE category = %s", (category,))
            cur.execute(
                """
                INSERT INTO certificate_templates (
                  category, version_number, template_name, template_type,
                  file_path, original_filename, page_width, page_height,
                  layout_json, eyis_title_snapshot, is_active, notes
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, %s)
                """,
                (
                    category,
                    next_ver,
                    tpl_name[:180],
                    tpl_type,
                    disk_path,
                    orig_name[:255],
                    round(page_w, 2),
                    round(page_h, 2),
                    json.dumps(layout_dict),
                    ev_title,
                    notes,
                ),
            )
            new_id = cur.lastrowid
        conn.commit()
        return jsonify({"success": True, "template_id": new_id, "version_number": next_ver, "category": category})
    except Exception as exc:
        conn.rollback()
        if os.path.exists(disk_path):
            try:
                os.remove(disk_path)
            except OSError:
                pass
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/certificate-templates/<int:tpl_id>/layout", methods=["PUT"])
@admin_required
def admin_save_cert_template_layout(tpl_id):
    data = request.get_json(silent=True) or {}
    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM certificate_templates WHERE id = %s FOR UPDATE", (tpl_id,))
            row = cur.fetchone()
            if not row:
                conn.rollback()
                return jsonify({"success": False, "error": "Template version not found."}), 404
            sanitized = _sanitize_layout_payload(data.get("layout"), row["category"])
            tpl_name = " ".join((data.get("template_name") or row["template_name"]).strip().split())[:180]
            if not tpl_name:
                tpl_name = row["template_name"]
            cur.execute(
                """
                UPDATE certificate_templates
                SET layout_json = %s, template_name = %s
                WHERE id = %s
                """,
                (json.dumps(sanitized), tpl_name, tpl_id),
            )
        conn.commit()
        return jsonify({"success": True, "layout": sanitized})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/certificate-templates/<int:tpl_id>/revert", methods=["POST"])
@admin_required
def admin_revert_cert_template(tpl_id):
    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM certificate_templates WHERE id = %s FOR UPDATE", (tpl_id,))
            row = cur.fetchone()
            if not row:
                conn.rollback()
                return jsonify({"success": False, "error": "Template version not found."}), 404
            if row["template_type"] in ("image", "pdf") and (not row["file_path"] or not os.path.exists(row["file_path"])):
                conn.rollback()
                return jsonify(
                    {"success": False, "error": "The uploaded file for this older version is no longer on disk."}
                ), 400
            cur.execute("UPDATE certificate_templates SET is_active = 0 WHERE category = %s", (row["category"],))
            cur.execute("UPDATE certificate_templates SET is_active = 1 WHERE id = %s", (tpl_id,))
        conn.commit()
        return jsonify(
            {
                "success": True,
                "category": row["category"],
                "version_number": row["version_number"],
                "template_name": row["template_name"],
            }
        )
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/certificate-templates/revert-all-builtin", methods=["POST"])
@admin_required
def admin_revert_all_cert_templates_builtin():
    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            for cat in CERT_TEMPLATE_CATEGORIES:
                cur.execute(
                    """
                    SELECT id FROM certificate_templates
                    WHERE category = %s AND template_type = 'builtin'
                    ORDER BY version_number ASC, id ASC LIMIT 1
                    """,
                    (cat,),
                )
                builtin_row = cur.fetchone()
                if builtin_row:
                    cur.execute("UPDATE certificate_templates SET is_active = 0 WHERE category = %s", (cat,))
                    cur.execute("UPDATE certificate_templates SET is_active = 1 WHERE id = %s", (builtin_row["id"],))
        conn.commit()
        return jsonify({"success": True})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/admin/api/certificate-templates/<int:tpl_id>/copy-layout", methods=["POST"])
@admin_required
def admin_copy_cert_template_layout(tpl_id):
    data = request.get_json(silent=True) or {}
    source_cat = (data.get("source_category") or "").strip().lower()
    if source_cat not in CERT_TEMPLATE_CATEGORIES:
        return jsonify({"success": False, "error": "Invalid source category."}), 400
    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM certificate_templates WHERE id = %s FOR UPDATE", (tpl_id,))
            target = cur.fetchone()
            if not target:
                conn.rollback()
                return jsonify({"success": False, "error": "Target template not found."}), 404
            cur.execute(
                """
                SELECT layout_json FROM certificate_templates
                WHERE category = %s AND is_active = 1
                ORDER BY id DESC LIMIT 1
                """,
                (source_cat,),
            )
            src = cur.fetchone()
            if not src:
                conn.rollback()
                return jsonify({"success": False, "error": "Source template not found."}), 404
            sanitized = _sanitize_layout_payload(json.loads(src["layout_json"] or "{}"), target["category"])
            cur.execute(
                "UPDATE certificate_templates SET layout_json = %s WHERE id = %s",
                (json.dumps(sanitized), tpl_id),
            )
        conn.commit()
        return jsonify({"success": True, "layout": sanitized})
    except Exception as exc:
        conn.rollback()
        return jsonify({"success": False, "error": str(exc)}), 500
    finally:
        conn.close()


if __name__ == "__main__":
    ensure_database_and_tables()
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=os.getenv("FLASK_ENV") == "development")
