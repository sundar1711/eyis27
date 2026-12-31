import csv
import hashlib
import io
import json
import os
import re
import time
import zipfile
from datetime import date, datetime
from decimal import Decimal

ORDERED_TABLES = [
    "colleges",
    "departments",
    "events",
    "settings",
    "teams",
    "event_registrations",
    "email_logs",
    "event_feedback",
    "general_feedback",
    "admin_audit_logs",
    "page_visits",
]

STATE_FILENAME = ".backup_state.json"


def _safe_part(text, fallback="item"):
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", str(text or "")).strip("_")
    return cleaned[:60] or fallback


def _json_default(obj):
    if isinstance(obj, (datetime, date)):
        return obj.isoformat(sep=" ")
    if isinstance(obj, Decimal):
        return float(obj)
    return str(obj)


def _format_size(num_bytes):
    size = float(num_bytes or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{num_bytes} B"


def _unique_arcname(arcname, used_names):
    if arcname not in used_names:
        used_names.add(arcname)
        return arcname
    base, ext = os.path.splitext(arcname)
    idx = 2
    while f"{base}_{idx}{ext}" in used_names:
        idx += 1
    candidate = f"{base}_{idx}{ext}"
    used_names.add(candidate)
    return candidate


def _fetch_table_names(cur):
    cur.execute("SHOW TABLES")
    raw_rows = cur.fetchall() or []
    discovered = [list(r.values())[0] for r in raw_rows if r]
    ordered = [t for t in ORDERED_TABLES if t in discovered]
    for t in discovered:
        if t not in ordered:
            ordered.append(t)
    return ordered


def compute_state_signature(conn, config_cls):
    """Computes a deterministic SHA-256 fingerprint of all DB tables and upload folders."""
    hasher = hashlib.sha256()

    with conn.cursor() as cur:
        tables = _fetch_table_names(cur)
        for tbl in tables:
            hasher.update(f"TABLE:{tbl}\n".encode("utf-8"))
            checksum_val = None
            try:
                cur.execute(f"CHECKSUM TABLE `{tbl}`")
                chk_row = cur.fetchone() or {}
                checksum_val = chk_row.get("Checksum")
            except Exception:
                checksum_val = None

            if checksum_val is not None:
                hasher.update(f"CHK:{checksum_val}\n".encode("utf-8"))
            else:
                cur.execute(f"SELECT * FROM `{tbl}`")
                rows = cur.fetchall() or []
                hasher.update(
                    json.dumps(rows, sort_keys=True, default=_json_default).encode("utf-8")
                )

    for folder_label, folder_path in (
        ("receipts", config_cls.RECEIPT_UPLOAD_FOLDER),
        ("ppts", config_cls.PPT_UPLOAD_FOLDER),
        ("qr", config_cls.QR_UPLOAD_FOLDER),
        ("music", config_cls.MUSIC_UPLOAD_FOLDER),
        ("signatures", config_cls.SIGNATURE_UPLOAD_FOLDER),
    ):
        hasher.update(f"DIR:{folder_label}\n".encode("utf-8"))
        if os.path.isdir(folder_path):
            for fname in sorted(os.listdir(folder_path)):
                fpath = os.path.join(folder_path, fname)
                if os.path.isfile(fpath):
                    st = os.stat(fpath)
                    hasher.update(f"{fname}:{st.st_size}:{int(st.st_mtime)}\n".encode("utf-8"))

    return hasher.hexdigest()


def load_backup_state(backup_folder):
    state_path = os.path.join(backup_folder, STATE_FILENAME)
    if not os.path.isfile(state_path):
        return {}
    try:
        with open(state_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_backup_state(backup_folder, state):
    os.makedirs(backup_folder, exist_ok=True)
    state_path = os.path.join(backup_folder, STATE_FILENAME)
    tmp_path = state_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp_path, state_path)


def _build_sql_exports(conn, db_name, event_title, timestamp_str):
    """Generates both schema-only SQL and full schema+data SQL from the live database."""
    schema_lines = [
        f"-- {event_title} Latest Database Schema",
        f"-- Exported at: {timestamp_str}",
        f"CREATE DATABASE IF NOT EXISTS `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;",
        f"USE `{db_name}`;",
        "",
        "SET NAMES utf8mb4;",
        "SET FOREIGN_KEY_CHECKS = 0;",
        "",
    ]

    full_lines = [
        f"-- {event_title} Full Database Backup (Latest Schema + Data)",
        f"-- Exported at: {timestamp_str}",
        f"CREATE DATABASE IF NOT EXISTS `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;",
        f"USE `{db_name}`;",
        "",
        "SET NAMES utf8mb4;",
        "SET FOREIGN_KEY_CHECKS = 0;",
        "",
    ]

    table_counts = {}
    with conn.cursor() as cur:
        tables = _fetch_table_names(cur)
        for tbl in tables:
            cur.execute(f"SHOW CREATE TABLE `{tbl}`")
            create_row = cur.fetchone() or {}
            create_sql = create_row.get("Create Table")
            if not create_sql and len(create_row) >= 2:
                create_sql = list(create_row.values())[1]
            if not create_sql:
                continue

            if_not_exists_sql = re.sub(
                r"^CREATE TABLE\s+",
                "CREATE TABLE IF NOT EXISTS ",
                create_sql.strip(),
                count=1,
                flags=re.IGNORECASE,
            )
            schema_lines.append(f"-- Table structure for `{tbl}`")
            schema_lines.append(if_not_exists_sql + ";")
            schema_lines.append("")

            full_lines.append(f"-- Table structure & data for `{tbl}`")
            full_lines.append(f"DROP TABLE IF EXISTS `{tbl}`;")
            full_lines.append(create_sql.strip() + ";")

            cur.execute(f"SELECT * FROM `{tbl}`")
            rows = cur.fetchall() or []
            table_counts[tbl] = len(rows)
            if rows:
                cols = list(rows[0].keys())
                cols_sql = ", ".join(f"`{c}`" for c in cols)
                batch_size = 100
                for start in range(0, len(rows), batch_size):
                    chunk = rows[start : start + batch_size]
                    value_tuples = []
                    for r in chunk:
                        escaped_vals = []
                        for c in cols:
                            val = r[c]
                            if isinstance(val, Decimal):
                                val = str(val)
                            escaped_vals.append(conn.escape(val))
                        value_tuples.append("(" + ", ".join(escaped_vals) + ")")
                    full_lines.append(
                        f"INSERT INTO `{tbl}` ({cols_sql}) VALUES\n  "
                        + ",\n  ".join(value_tuples)
                        + ";"
                    )
            full_lines.append("")

    schema_lines.append("SET FOREIGN_KEY_CHECKS = 1;")
    full_lines.append("SET FOREIGN_KEY_CHECKS = 1;")
    return "\n".join(schema_lines) + "\n", "\n".join(full_lines) + "\n", table_counts


def _build_team_detail_exports(conn, event_title, timestamp_str):
    """Builds CSV and JSON exports of teams, events, and participant registrations."""
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM teams ORDER BY COALESCE(lot_number, 999999) ASC, id ASC")
        teams = cur.fetchall() or []

        cur.execute(
            """
            SELECT er.*, e.name AS event_name, e.slug AS event_slug, e.display_order
            FROM event_registrations er
            JOIN events e ON e.id = er.event_id
            ORDER BY er.team_id ASC, e.display_order ASC, er.slot_index ASC
            """
        )
        all_regs = cur.fetchall() or []

        cur.execute("SELECT * FROM events ORDER BY display_order ASC, id ASC")
        events = cur.fetchall() or []
        cur.execute("SELECT * FROM colleges ORDER BY name ASC")
        colleges = cur.fetchall() or []
        cur.execute("SELECT * FROM departments ORDER BY college_id ASC, name ASC")
        departments = cur.fetchall() or []
        cur.execute("SELECT setting_key, setting_value FROM settings ORDER BY setting_key ASC")
        settings_rows = cur.fetchall() or []

    regs_by_team = {}
    for r in all_regs:
        regs_by_team.setdefault(r["team_id"], []).append(r)
    team_by_id = {t["id"]: t for t in teams}

    teams_csv_buf = io.StringIO()
    teams_writer = csv.writer(teams_csv_buf)
    teams_writer.writerow(
        [
            "Team ID",
            "Lot Number",
            "Verification Status",
            "Receipt Verified",
            "College Name",
            "Department Name",
            "Leader Email",
            "Unique Participant Count",
            "Total Amount (INR)",
            "Events & Participants",
            "Winner Ranks",
            "Payment Receipt File",
            "PPT File",
            "Created At",
            "Verified At",
            "Rejection Reason",
        ]
    )

    structured_teams = []
    for t in teams:
        tregs = regs_by_team.get(t["id"], [])
        by_event = {}
        winner_notes = []
        for reg in tregs:
            by_event.setdefault(reg["event_name"], []).append(reg["participant_name"])
            if reg.get("winner_rank") in (1, 2, 3):
                note = f"{reg['event_name']}: #{reg['winner_rank']} ({reg['participant_name']})"
                if note not in winner_notes:
                    winner_notes.append(note)

        events_summary = " | ".join(f"{ev}: {', '.join(names)}" for ev, names in by_event.items())
        winners_summary = " | ".join(winner_notes)

        teams_writer.writerow(
            [
                t["id"],
                t["lot_number"] if t["lot_number"] is not None else "",
                t["verification_status"],
                "Yes" if t.get("receipt_verified") else "No",
                t["college_name"],
                t["department_name"],
                t["leader_email"],
                t["unique_participant_count"],
                t["total_amount"],
                events_summary,
                winners_summary,
                t.get("payment_receipt_original_name") or "",
                t.get("ppt_original_name") or "",
                _json_default(t.get("created_at")) if t.get("created_at") else "",
                _json_default(t.get("verified_at")) if t.get("verified_at") else "",
                t.get("rejection_reason") or "",
            ]
        )

        team_dict = dict(t)
        team_dict["registrations"] = [dict(r) for r in tregs]
        structured_teams.append(team_dict)

    regs_csv_buf = io.StringIO()
    regs_writer = csv.writer(regs_csv_buf)
    regs_writer.writerow(
        [
            "Registration ID",
            "Team ID",
            "Lot Number",
            "Verification Status",
            "College Name",
            "Department Name",
            "Leader Email",
            "Event Name",
            "Participant Name",
            "Slot Index",
            "Winner Rank",
            "Created At",
        ]
    )
    for r in all_regs:
        t = team_by_id.get(r["team_id"], {})
        regs_writer.writerow(
            [
                r["id"],
                r["team_id"],
                t.get("lot_number") if t.get("lot_number") is not None else "",
                t.get("verification_status") or "",
                t.get("college_name") or "",
                t.get("department_name") or "",
                t.get("leader_email") or "",
                r["event_name"],
                r["participant_name"],
                r["slot_index"],
                r.get("winner_rank") or "",
                _json_default(r.get("created_at")) if r.get("created_at") else "",
            ]
        )

    json_payload = {
        "exported_at": timestamp_str,
        "event_title": event_title,
        "summary": {
            "total_teams": len(teams),
            "approved_teams": sum(1 for t in teams if t.get("verification_status") == "APPROVED"),
            "pending_teams": sum(1 for t in teams if t.get("verification_status") == "PENDING"),
            "rejected_teams": sum(1 for t in teams if t.get("verification_status") == "REJECTED"),
            "total_registrations": len(all_regs),
        },
        "teams": structured_teams,
        "events": [dict(e) for e in events],
        "colleges": [dict(c) for c in colleges],
        "departments": [dict(d) for d in departments],
        "settings": {r["setting_key"]: r["setting_value"] for r in settings_rows},
    }

    return (
        teams,
        teams_csv_buf.getvalue().encode("utf-8-sig"),
        regs_csv_buf.getvalue().encode("utf-8-sig"),
        json.dumps(json_payload, indent=2, default=_json_default).encode("utf-8"),
    )


def create_full_backup_zip(conn, config_cls, event_title, backup_type="manual"):
    """
    Creates a complete backup ZIP inside config_cls.BACKUP_FOLDER containing:
      - database/latest_schema.sql
      - database/full_database_backup.sql
      - team_details/teams_details.csv, event_registrations.csv, teams_details.json
      - receipt_uploads/...
      - ppt_uploads/...
      - other_uploads/... (QR & Winners music if present)
    """
    os.makedirs(config_cls.BACKUP_FOLDER, exist_ok=True)

    now = datetime.now()
    timestamp_str = now.strftime("%Y-%m-%d %H:%M:%S")
    readable_time = now.strftime("%d %b %Y, %I:%M %p")
    file_stamp = now.strftime("%Y%m%d_%H%M%S")
    ev_slug = _safe_part(event_title, fallback="EYIS")
    prefix_label = "Auto_Backup" if backup_type == "auto" else "Full_Backup"
    zip_filename = f"{ev_slug}_{prefix_label}_{file_stamp}.zip"
    zip_path = os.path.join(config_cls.BACKUP_FOLDER, zip_filename)
    dup_idx = 2
    while os.path.exists(zip_path):
        zip_filename = f"{ev_slug}_{prefix_label}_{file_stamp}_{dup_idx}.zip"
        zip_path = os.path.join(config_cls.BACKUP_FOLDER, zip_filename)
        dup_idx += 1

    state_hash = compute_state_signature(conn, config_cls)
    schema_sql, full_sql, table_counts = _build_sql_exports(
        conn, config_cls.MYSQL_DB, event_title, timestamp_str
    )
    teams, teams_csv, regs_csv, details_json = _build_team_detail_exports(
        conn, event_title, timestamp_str
    )

    used_arcnames = set()
    receipts_count = 0
    ppts_count = 0
    added_disk_paths = set()

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("database/latest_schema.sql", schema_sql.encode("utf-8"))
        zf.writestr("database/full_database_backup.sql", full_sql.encode("utf-8"))
        zf.writestr("team_details/teams_details.csv", teams_csv)
        zf.writestr("team_details/event_registrations.csv", regs_csv)
        zf.writestr("team_details/teams_details.json", details_json)

        for t in teams:
            status = (t.get("verification_status") or "PENDING").upper()
            status_folder = (
                "Approved" if status == "APPROVED" else ("Pending" if status == "PENDING" else "Rejected")
            )
            col_part = _safe_part(t.get("college_name"), "College")
            dept_part = _safe_part(t.get("department_name"), "Dept")
            prefix = (
                f"Lot_{t['lot_number']}"
                if status == "APPROVED" and t.get("lot_number") is not None
                else f"Team_{t['id']}"
            )

            rec_path = t.get("payment_receipt_path")
            if rec_path and os.path.isfile(rec_path):
                orig_rec = t.get("payment_receipt_original_name") or os.path.basename(rec_path)
                ext = orig_rec.rsplit(".", 1)[1].lower() if "." in orig_rec else "bin"
                arc = _unique_arcname(
                    f"receipt_uploads/{status_folder}/{prefix}_{col_part}_{dept_part}.{ext}",
                    used_arcnames,
                )
                zf.write(rec_path, arcname=arc)
                added_disk_paths.add(os.path.abspath(rec_path))
                receipts_count += 1

            ppt_path = t.get("ppt_path")
            if ppt_path and os.path.isfile(ppt_path):
                orig_ppt = t.get("ppt_original_name") or os.path.basename(ppt_path)
                ext = orig_ppt.rsplit(".", 1)[1].lower() if "." in orig_ppt else "pptx"
                arc = _unique_arcname(
                    f"ppt_uploads/{status_folder}/{prefix}_{col_part}_{dept_part}.{ext}",
                    used_arcnames,
                )
                zf.write(ppt_path, arcname=arc)
                added_disk_paths.add(os.path.abspath(ppt_path))
                ppts_count += 1

        # Include any unlinked files still present on disk inside receipts / ppts folders
        for folder_path, zip_subdir, is_receipt in (
            (config_cls.RECEIPT_UPLOAD_FOLDER, "receipt_uploads/unlinked", True),
            (config_cls.PPT_UPLOAD_FOLDER, "ppt_uploads/unlinked", False),
        ):
            if os.path.isdir(folder_path):
                for fname in sorted(os.listdir(folder_path)):
                    fpath = os.path.join(folder_path, fname)
                    if os.path.isfile(fpath) and os.path.abspath(fpath) not in added_disk_paths:
                        arc = _unique_arcname(f"{zip_subdir}/{fname}", used_arcnames)
                        zf.write(fpath, arcname=arc)
                        added_disk_paths.add(os.path.abspath(fpath))
                        if is_receipt:
                            receipts_count += 1
                        else:
                            ppts_count += 1

        # Include payment QR, winners background music, and uploaded signatures if present
        for extra_dir, zip_subdir in (
            (config_cls.QR_UPLOAD_FOLDER, "other_uploads/qr"),
            (config_cls.MUSIC_UPLOAD_FOLDER, "other_uploads/music"),
            (config_cls.SIGNATURE_UPLOAD_FOLDER, "other_uploads/signatures"),
        ):
            if os.path.isdir(extra_dir):
                for fname in sorted(os.listdir(extra_dir)):
                    fpath = os.path.join(extra_dir, fname)
                    if os.path.isfile(fpath):
                        arc = _unique_arcname(f"{zip_subdir}/{fname}", used_arcnames)
                        zf.write(fpath, arcname=arc)

        manifest = {
            "backup_file": zip_filename,
            "backup_type": backup_type,
            "created_at": timestamp_str,
            "event_title": event_title,
            "local_backup_folder": os.path.abspath(config_cls.BACKUP_FOLDER),
            "state_hash": state_hash,
            "counts": {
                "teams": len(teams),
                "receipt_files": receipts_count,
                "ppt_files": ppts_count,
                "tables": table_counts,
            },
        }
        zf.writestr("backup_manifest.json", json.dumps(manifest, indent=2).encode("utf-8"))

    now_epoch = time.time()
    removed_old = cleanup_old_backups(
        config_cls.BACKUP_FOLDER,
        retention_seconds=int(getattr(config_cls, "BACKUP_RETENTION_SECONDS", 86400) or 86400),
        keep_filenames={zip_filename},
    )
    prev_state = load_backup_state(config_cls.BACKUP_FOLDER)
    save_backup_state(
        config_cls.BACKUP_FOLDER,
        {
            "last_state_hash": state_hash,
            "last_backup_file": zip_filename,
            "last_backup_type": backup_type,
            "last_backup_at": readable_time,
            "last_check_ts": now_epoch,
            "last_check_at": readable_time,
            "auto_backup_enabled": prev_state.get("auto_backup_enabled", True),
        },
    )

    size_bytes = os.path.getsize(zip_path)
    return {
        "filename": zip_filename,
        "backup_type": backup_type,
        "path": zip_path,
        "size_bytes": size_bytes,
        "size_label": _format_size(size_bytes),
        "created_at": readable_time,
        "receipts_count": receipts_count,
        "ppts_count": ppts_count,
        "teams_count": len(teams),
        "removed_old_count": len(removed_old),
    }


def cleanup_old_backups(backup_folder, retention_seconds=86400, keep_filenames=None):
    """
    Removes existing backup ZIPs older than retention_seconds (default 1 day / 24h)
    to save storage, while never deleting backups within the 1-day window or the
    newest/explicitly kept backup.
    """
    if not os.path.isdir(backup_folder):
        return []
    keep_set = set(keep_filenames or ())
    now_epoch = time.time()
    entries = []
    for fname in os.listdir(backup_folder):
        if not fname.lower().endswith(".zip"):
            continue
        full_path = os.path.join(backup_folder, fname)
        if not os.path.isfile(full_path):
            continue
        entries.append((fname, full_path, os.path.getmtime(full_path)))

    entries.sort(key=lambda item: item[2], reverse=True)
    removed = []
    for idx, (fname, full_path, mtime) in enumerate(entries):
        # Always keep the newest backup, any explicitly kept file, and any backup within 1 day (24h)
        if idx == 0 or fname in keep_set or (now_epoch - mtime) <= retention_seconds:
            continue
        try:
            os.remove(full_path)
            removed.append(fname)
        except OSError:
            pass
    return removed


def run_scheduled_backup_if_changed(conn, config_cls, event_title):
    """
    Checks if database or upload files have changed since the last backup.
    If changed (or if no backup exists yet), creates an automatic backup ZIP
    and prunes backups older than 1 day (24h).
    """
    os.makedirs(config_cls.BACKUP_FOLDER, exist_ok=True)
    retention = int(getattr(config_cls, "BACKUP_RETENTION_SECONDS", 86400) or 86400)
    state = load_backup_state(config_cls.BACKUP_FOLDER)
    current_hash = compute_state_signature(conn, config_cls)
    existing_zips = list_local_backups(config_cls.BACKUP_FOLDER)

    if current_hash != state.get("last_state_hash") or not existing_zips:
        info = create_full_backup_zip(conn, config_cls, event_title, backup_type="auto")
        return True, info

    cleanup_old_backups(config_cls.BACKUP_FOLDER, retention_seconds=retention)
    now_epoch = time.time()
    readable_time = datetime.now().strftime("%d %b %Y, %I:%M %p")
    state["last_check_ts"] = now_epoch
    state["last_check_at"] = readable_time
    save_backup_state(config_cls.BACKUP_FOLDER, state)
    return False, state


def list_local_backups(backup_folder):
    """Returns metadata for saved backup ZIP files sorted newest-first."""
    if not os.path.isdir(backup_folder):
        return []
    items = []
    for fname in os.listdir(backup_folder):
        if not fname.lower().endswith(".zip"):
            continue
        full_path = os.path.join(backup_folder, fname)
        if not os.path.isfile(full_path):
            continue
        stat = os.stat(full_path)
        items.append(
            {
                "filename": fname,
                "backup_type": "Auto (12h)" if "_Auto_Backup_" in fname else "Manual",
                "size_bytes": stat.st_size,
                "size_label": _format_size(stat.st_size),
                "created_at": datetime.fromtimestamp(stat.st_mtime).strftime("%d %b %Y, %I:%M %p"),
                "mtime": stat.st_mtime,
            }
        )
    items.sort(key=lambda x: x["mtime"], reverse=True)
    return items
