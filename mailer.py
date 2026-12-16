import mimetypes
import os
import re
import smtplib
import ssl
from email.message import EmailMessage

from config import Config
from pdf_generator import filter_certificate_registrations, generate_certificate_pdf

_APP_PW_GROUPED_RE = re.compile(r"^[A-Za-z0-9]{4}(?: [A-Za-z0-9]{4}){3}$")


def _resolve_smtp_config(settings):
    host = (settings.get("smtp_host") or Config.SMTP_HOST or "").strip()
    port_raw = (settings.get("smtp_port") or str(Config.SMTP_PORT) or "587").strip()
    try:
        port = int(port_raw)
    except ValueError:
        port = 587
    username = (settings.get("smtp_username") or Config.SMTP_USERNAME or "").strip()
    password = (settings.get("smtp_password") or Config.SMTP_PASSWORD or "").strip()
    if _APP_PW_GROUPED_RE.match(password):
        password = password.replace(" ", "")

    from_name = (
        settings.get("smtp_from_name")
        or Config.SMTP_FROM_NAME
        or "EYIS-2k'27 - Department Of Information Technology, Virudhunagar Hindu Nadars' Senthikumara Nadar College"
    ).strip()

    security = (settings.get("smtp_security") or "").strip().lower()
    if security not in ("auto", "ssl", "starttls", "none"):
        use_tls_val = (
            settings.get("smtp_use_tls")
            or ("true" if Config.SMTP_USE_TLS else "false")
        ).strip().lower()
        if port == 465:
            security = "ssl"
        elif use_tls_val in ("true", "1", "yes"):
            security = "starttls"
        else:
            security = "auto"

    # Port 465 is strictly implicit SSL/TLS; port 587 is strictly STARTTLS
    if port == 465:
        effective_mode = "ssl"
    elif port == 587:
        effective_mode = "starttls"
    elif security == "auto":
        effective_mode = "none" if port == 25 else "starttls"
    else:
        effective_mode = security

    return {
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "from_name": from_name,
        "security": effective_mode,
    }


def open_smtp_connection(smtp_cfg):
    """Opens and authenticates an SMTP/SMTPS connection based on port & security mode."""
    if not smtp_cfg["host"] or not smtp_cfg["username"] or not smtp_cfg["password"]:
        raise RuntimeError(
            "SMTP credentials are not configured. Please update SMTP settings in the Admin Panel or .env file."
        )

    ssl_ctx = ssl.create_default_context()
    mode = smtp_cfg["security"]
    host = smtp_cfg["host"]
    port = smtp_cfg["port"]

    try:
        if mode == "ssl":
            server = smtplib.SMTP_SSL(host, port, timeout=60, context=ssl_ctx)
            server.ehlo()
        else:
            server = smtplib.SMTP(host, port, timeout=60)
            server.ehlo()
            if mode == "starttls":
                server.starttls(context=ssl_ctx)
                server.ehlo()

        server.login(smtp_cfg["username"], smtp_cfg["password"])
        return server
    except smtplib.SMTPAuthenticationError as exc:
        raise RuntimeError(
            f"SMTP authentication failed for {smtp_cfg['username']}. "
            "For Gmail, ensure 2-Step Verification is enabled and use a 16-character App Password. "
            f"({exc})"
        ) from exc
    except smtplib.SMTPServerDisconnected as exc:
        raise RuntimeError(
            f"SMTP server disconnected unexpectedly ({host}:{port}, mode={mode}). "
            "Check that port 587 uses STARTTLS or port 465 uses SSL/TLS, and verify firewall/network allows outbound SMTP."
        ) from exc


def test_smtp_connection(settings):
    """Tests SMTP connectivity and login, raising a clear RuntimeError on failure."""
    smtp_cfg = _resolve_smtp_config(settings)
    server = open_smtp_connection(smtp_cfg)
    try:
        server.noop()
    finally:
        try:
            server.quit()
        except Exception:
            pass
    return smtp_cfg


def _safe_filename(text):
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(text))
    return "_".join(filter(None, cleaned.split("_"))) or "file"


def build_team_certificates_message(team, registrations, settings, logo_path, smtp_cfg):
    event_date = settings.get("event_date", "7th January, 2027")
    lot_no = team["lot_number"]
    college_name = team["college_name"]
    department_name = team["department_name"]
    recipient = team["leader_email"]

    subject = f"EYIS-2k'27 Certificates & Payment Receipt | Lot #{lot_no} – {college_name}"

    cert_regs = filter_certificate_registrations(registrations)

    rank_map = {1: "First Place", 2: "Second Place", 3: "Third Place"}
    summary_lines = []
    for reg in cert_regs:
        r_label = rank_map.get(reg.get("winner_rank"), "Participation")
        summary_lines.append(f"  - {reg['participant_name']} ({reg['event_name']}) : {r_label}")

    body = (
        f"Dear Coordinator / Team Leader ({college_name} – {department_name}),\n\n"
        f"Greetings from the Department Of Information Technology, Virudhunagar Hindu Nadars' Senthikumara Nadar College (Autonomous), Virudhunagar!\n\n"
        f"Thank you for participating in EYIS-2k'27 — State Level Inter-Collegiate Meet (Lot Number: {lot_no}).\n"
        f"Please find attached the digital certificates for your team along with your submitted payment receipt:\n\n"
        + "\n".join(summary_lines)
        + "\n\nAttached Files:\n"
        "  1. Merit Certificate(s) (1st / 2nd / 3rd Place) & Participation Certificate(s) (non-winning participants) (PDF)\n"
        "  2. Submitted Registration Payment Receipt\n\n"
        "Warm regards,\n"
        "Organizing Committee — EYIS-2k'27\n"
        "Department Of Information Technology\n"
        "Virudhunagar Hindu Nadars' Senthikumara Nadar College (Autonomous), Virudhunagar – 626001\n"
    )

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{smtp_cfg['from_name']} <{smtp_cfg['username']}>"
    msg["To"] = recipient
    msg.set_content(body)

    for reg in cert_regs:
        pdf_buf = generate_certificate_pdf(
            participant_name=reg["participant_name"],
            college_name=college_name,
            department_name=department_name,
            event_name=reg["event_name"],
            winner_rank=reg.get("winner_rank"),
            event_date=event_date,
            logo_path=logo_path,
        )
        rank_tag = f"Winner_{reg['winner_rank']}" if reg.get("winner_rank") in (1, 2, 3) else "Participation"
        cert_name = (
            f"EYIS-2k27_Lot{lot_no}_{_safe_filename(reg['event_name'])}_{_safe_filename(reg['participant_name'])}_{rank_tag}.pdf"
        )
        msg.add_attachment(
            pdf_buf.read(),
            maintype="application",
            subtype="pdf",
            filename=cert_name,
        )

    receipt_path = team.get("payment_receipt_path")
    if receipt_path and os.path.exists(receipt_path):
        mime_type, _ = mimetypes.guess_type(receipt_path)
        if mime_type and "/" in mime_type:
            maintype, subtype = mime_type.split("/", 1)
        else:
            maintype, subtype = "application", "octet-stream"
        orig_name = team.get("payment_receipt_original_name") or os.path.basename(receipt_path)
        attach_name = f"Payment_Receipt_Lot{lot_no}_{orig_name}"
        with open(receipt_path, "rb") as rf:
            msg.add_attachment(
                rf.read(),
                maintype=maintype,
                subtype=subtype,
                filename=attach_name,
            )

    return msg, subject


def send_team_certificates_email(team, registrations, settings, logo_path, server=None):
    """
    Generates all winner/participation certificates for the team,
    attaches them alongside the team's uploaded payment receipt,
    and emails them to team['leader_email'].
    Returns (subject, active_server) when server is managed by caller, or subject if standalone.
    """
    smtp_cfg = _resolve_smtp_config(settings)
    msg, subject = build_team_certificates_message(team, registrations, settings, logo_path, smtp_cfg)

    own_server = server is None
    active_server = server if server is not None else open_smtp_connection(smtp_cfg)
    try:
        try:
            active_server.send_message(msg)
        except (smtplib.SMTPServerDisconnected, OSError):
            # Reconnect once if the server closed an idle/throttled connection
            try:
                active_server.close()
            except Exception:
                pass
            active_server = open_smtp_connection(smtp_cfg)
            active_server.send_message(msg)
    finally:
        if own_server:
            try:
                active_server.quit()
            except Exception:
                pass

    return (subject, active_server) if not own_server else subject
