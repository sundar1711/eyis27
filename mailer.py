import base64
import html
import json
import mimetypes
import os
import re
import smtplib
import socket
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage

from config import Config
from pdf_generator import (
    filter_certificate_registrations,
    generate_certificate_pdf,
    generate_payment_receipt_pdf,
)

_APP_PW_GROUPED_RE = re.compile(r"^[A-Za-z0-9]{4}(?: [A-Za-z0-9]{4}){3}$")


def _ipv4_create_connection(host, port, timeout=15, source_address=None):
    """Connects using IPv4 first to avoid Docker/Railway IPv6 egress hangs, falling back to any family."""
    last_err = None
    for family in (socket.AF_INET, socket.AF_UNSPEC):
        try:
            infos = socket.getaddrinfo(host, port, family, socket.SOCK_STREAM)
        except OSError as exc:
            last_err = exc
            continue
        for af, socktype, proto, _, sa in infos:
            sock = None
            try:
                sock = socket.socket(af, socktype, proto)
                sock.settimeout(timeout)
                if source_address:
                    sock.bind(source_address)
                sock.connect(sa)
                return sock
            except OSError as exc:
                last_err = exc
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
    if last_err is not None:
        raise last_err
    raise OSError(f"Could not resolve {host}:{port}")


class _IPv4SMTP(smtplib.SMTP):
    def _get_socket(self, host, port, timeout):
        return _ipv4_create_connection(host, port, timeout, self.source_address)


class _IPv4SMTP_SSL(smtplib.SMTP_SSL):
    def _get_socket(self, host, port, timeout):
        sock = _ipv4_create_connection(host, port, timeout, self.source_address)
        return self.context.wrap_socket(sock, server_hostname=self._host)


def _resolve_smtp_config(settings):
    transport = (settings.get("mail_transport") or Config.MAIL_TRANSPORT or "smtp").strip().lower()
    if transport not in ("smtp", "brevo", "resend", "webhook"):
        transport = "smtp"

    ev_title = (settings.get("event_title") or "EYIS-2k'27").strip()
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
        or f"{ev_title} - Department of Information Technology, Virudhunagar Hindu Nadars' Senthikumara Nadar College"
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
        "transport": transport,
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "from_name": from_name,
        "security": effective_mode,
        "raw_security": security,
        "api_key": (settings.get("mail_api_key") or Config.MAIL_API_KEY or "").strip(),
        "webhook_url": (settings.get("mail_webhook_url") or Config.MAIL_WEBHOOK_URL or "").strip(),
        "webhook_secret": (settings.get("mail_webhook_secret") or Config.MAIL_WEBHOOK_SECRET or "").strip(),
    }


def _try_smtp_connect(host, port, mode, username, password, timeout=18):
    ssl_ctx = ssl.create_default_context()
    if mode == "ssl":
        server = _IPv4SMTP_SSL(host, port, timeout=timeout, context=ssl_ctx)
        server.ehlo()
    else:
        server = _IPv4SMTP(host, port, timeout=timeout)
        server.ehlo()
        if mode == "starttls":
            server.starttls(context=ssl_ctx)
            server.ehlo()
    server.login(username, password)
    return server


def open_smtp_connection(smtp_cfg):
    """
    Opens an authenticated SMTP/SMTPS connection (IPv4-first with automatic 587<->465 fallback),
    or returns a sentinel transport descriptor for HTTPS mail transports (Brevo/Resend/Webhook).
    """
    transport = smtp_cfg.get("transport", "smtp")
    if transport in ("brevo", "resend"):
        if not smtp_cfg.get("api_key"):
            raise RuntimeError(f"Please enter your {transport.title()} API Key in Email Configuration.")
        if not smtp_cfg.get("username"):
            raise RuntimeError("Please enter your Sender Email address (verified in your mail provider).")
        return {"_https_transport": transport, "cfg": smtp_cfg}
    if transport == "webhook":
        if not smtp_cfg.get("webhook_url"):
            raise RuntimeError("Please enter your Google Apps Script / HTTPS Mail Webhook URL.")
        return {"_https_transport": "webhook", "cfg": smtp_cfg}

    if not smtp_cfg["host"] or not smtp_cfg["username"] or not smtp_cfg["password"]:
        raise RuntimeError(
            "SMTP credentials are not configured. Please update Mail settings in the Admin Panel or .env file."
        )

    host = smtp_cfg["host"]
    port = smtp_cfg["port"]
    mode = smtp_cfg["security"]
    username = smtp_cfg["username"]
    password = smtp_cfg["password"]

    attempts = [(port, mode)]
    if port == 587:
        attempts.append((465, "ssl"))
    elif port == 465:
        attempts.append((587, "starttls"))

    last_exc = None
    for idx, (try_port, try_mode) in enumerate(attempts):
        try:
            return _try_smtp_connect(host, try_port, try_mode, username, password, timeout=18)
        except smtplib.SMTPAuthenticationError as exc:
            raise RuntimeError(
                f"SMTP authentication failed for {username}. "
                "For Gmail, ensure 2-Step Verification is enabled and use a 16-character App Password (without spaces). "
                f"({exc})"
            ) from exc
        except (smtplib.SMTPServerDisconnected, TimeoutError, socket.timeout, OSError) as exc:
            last_exc = exc
            if idx < len(attempts) - 1:
                continue
            raise RuntimeError(
                f"SMTP connection failed ({host}:{port} & fallback): {exc}. "
                "Note: Railway Trial/Free plans often block outbound SMTP ports 465/587. "
                "If hosted on Railway, switch Email Transport to 'Brevo HTTPS API (Port 443)', "
                "'Resend HTTPS API (Port 443)', or 'Google Apps Script Webhook (Port 443)'."
            ) from exc

    raise RuntimeError(f"SMTP connection failed: {last_exc}")


def _https_json_request(url, method="GET", payload=None, headers=None, timeout=30):
    req_headers = {"Accept": "application/json", "User-Agent": "EYIS-2k27-Mailer/1.0"}
    if headers:
        req_headers.update(headers)
    data_bytes = None
    if payload is not None:
        data_bytes = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data_bytes, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, raw
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from mail API: {err_body[:300]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"HTTPS mail request failed: {exc.reason}") from exc


def test_smtp_connection(settings):
    """Tests configured email transport (SMTP or HTTPS Port 443 API), raising RuntimeError on failure."""
    smtp_cfg = _resolve_smtp_config(settings)
    transport = smtp_cfg["transport"]

    if transport == "brevo":
        if not smtp_cfg["api_key"] or not smtp_cfg["username"]:
            raise RuntimeError("Brevo requires both Sender Email and Brevo API Key.")
        _, raw = _https_json_request(
            "https://api.brevo.com/v3/account",
            method="GET",
            headers={"api-key": smtp_cfg["api_key"]},
            timeout=20,
        )
        info = json.loads(raw) if raw else {}
        acct_email = info.get("email") or smtp_cfg["username"]
        smtp_cfg["display_summary"] = f"Brevo HTTPS API connected (Account: {acct_email}, Port 443)"
        return smtp_cfg

    if transport == "resend":
        if not smtp_cfg["api_key"] or not smtp_cfg["username"]:
            raise RuntimeError("Resend requires both Sender Email and Resend API Key.")
        _https_json_request(
            "https://api.resend.com/domains",
            method="GET",
            headers={"Authorization": f"Bearer {smtp_cfg['api_key']}"},
            timeout=20,
        )
        smtp_cfg["display_summary"] = f"Resend HTTPS API connected (Sender: {smtp_cfg['username']}, Port 443)"
        return smtp_cfg

    if transport == "webhook":
        if not smtp_cfg["webhook_url"]:
            raise RuntimeError("Please provide the Google Apps Script / HTTPS Webhook URL.")
        _, raw = _https_json_request(
            smtp_cfg["webhook_url"],
            method="POST",
            payload={"action": "ping", "secret": smtp_cfg["webhook_secret"]},
            timeout=20,
        )
        smtp_cfg["display_summary"] = f"HTTPS Mail Webhook reachable ({raw[:80]})"
        return smtp_cfg

    server = open_smtp_connection(smtp_cfg)
    try:
        server.noop()
        actual_port = getattr(server, "port", smtp_cfg["port"])
        actual_mode = "SSL" if isinstance(server, smtplib.SMTP_SSL) else smtp_cfg["security"].upper()
        smtp_cfg["display_summary"] = (
            f"SMTP connection & login succeeded ({smtp_cfg['host']}:{actual_port} via {actual_mode})."
        )
    finally:
        try:
            server.quit()
        except Exception:
            pass
    return smtp_cfg


def _safe_filename(text):
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(text))
    return "_".join(filter(None, cleaned.split("_"))) or "file"


def _render_email_template(raw_text, variables):
    rendered = raw_text
    for key, val in variables.items():
        rendered = rendered.replace("{" + key + "}", str(val))
    return rendered


def _prepare_team_email_data(
    team,
    registrations,
    settings,
    logo_path,
    participation_only=False,
    receipt_only=False,
    include_generated_receipt=True,
    include_uploaded_ss=False,
    receipt_date=None,
    extra_attachment=None,
    team_extra_attachment=None,
    custom_subject=None,
    custom_body=None,
):
    ev_title = (settings.get("event_title") or "EYIS-2k'27").strip()
    ev_slug = _safe_filename(ev_title)
    event_date = settings.get("event_date", "7th January, 2027")
    eff_receipt_date = (receipt_date or settings.get("receipt_date") or "07.01.2027").strip() or "07.01.2027"
    lot_no = team["lot_number"]
    college_name = team["college_name"]
    department_name = team["department_name"]
    recipient = team["leader_email"]

    has_extra = bool(extra_attachment and extra_attachment.get("data") and extra_attachment.get("filename"))
    has_team_extra = bool(
        team_extra_attachment and team_extra_attachment.get("data") and team_extra_attachment.get("filename")
    )

    if receipt_only:
        default_subject = f"{ev_title} Official Payment Receipt | Lot #{lot_no} – {college_name}"
        cert_regs = []
    else:
        cert_label = "Participation Certificates" if participation_only else "Certificates"
        subject_suffix = " & Payment Receipt" if (include_generated_receipt or include_uploaded_ss) else ""
        default_subject = f"{ev_title} {cert_label}{subject_suffix} | Lot #{lot_no} – {college_name}"
        cert_regs = filter_certificate_registrations(registrations, participation_only=participation_only)

    # Include full team roster (both Merit winners and Participation participants) in {participant_summary}
    rank_map = (
        {1: "First Place (Merit)", 2: "Second Place (Merit)", 3: "Third Place (Merit)"}
        if participation_only
        else {1: "First Place", 2: "Second Place", 3: "Third Place"}
    )
    summary_lines = []
    for reg in registrations:
        r_label = rank_map.get(reg.get("winner_rank"), "Participation")
        summary_lines.append(f"  - {reg['participant_name']} ({reg['event_name']}) : {r_label}")

    attached_lines = []
    if not receipt_only and cert_regs:
        cert_attachment_line = (
            "  1. Participation Certificate(s) (non-winning participants) (PDF)"
            if participation_only
            else "  1. Merit Certificate(s) (1st / 2nd / 3rd Place) & Participation Certificate(s) (non-winning participants) (PDF)"
        )
        attached_lines.append(cert_attachment_line)
    if include_generated_receipt:
        attached_lines.append(f"  {len(attached_lines) + 1}. Official Payment Receipt (Generated PDF)")
    if include_uploaded_ss:
        attached_lines.append(f"  {len(attached_lines) + 1}. Uploaded Payment Screenshot (Payment SS)")
    if has_team_extra:
        attached_lines.append(f"  {len(attached_lines) + 1}. {team_extra_attachment['filename']}")
    if has_extra:
        attached_lines.append(f"  {len(attached_lines) + 1}. {extra_attachment['filename']}")

    extra_phrases = []
    if include_generated_receipt:
        extra_phrases.append("official payment receipt (PDF)")
    if include_uploaded_ss:
        extra_phrases.append("uploaded payment screenshot (Payment SS)")
    if has_team_extra:
        extra_phrases.append(team_extra_attachment["filename"])
    if has_extra:
        extra_phrases.append(extra_attachment["filename"])

    if receipt_only:
        what_phrase = " and ".join(extra_phrases) if extra_phrases else "official payment receipt (PDF)"
        intro_block = (
            f"Please find attached your team's {what_phrase} for {ev_title} "
            f"(Amount: Rs. {team.get('total_amount', 0)}/-, Date: {eff_receipt_date}).\n"
        )
    elif not cert_regs and extra_phrases:
        what_phrase = " and ".join(extra_phrases)
        intro_block = (
            f"Please find attached your team's {what_phrase} for {ev_title}:\n\n"
            + "\n".join(summary_lines)
        )
    else:
        cert_noun = "digital participation certificates" if participation_only else "digital certificates"
        along_phrase = (" along with your " + " and ".join(extra_phrases)) if extra_phrases else ""
        intro_block = f"Please find attached the {cert_noun} for your team{along_phrase}:\n\n" + "\n".join(summary_lines)

    default_body = (
        f"Dear Coordinator / Team Leader ({college_name} – {department_name}),\n\n"
        f"Greetings from the Department of Information Technology, Virudhunagar Hindu Nadars' Senthikumara Nadar College (Autonomous), Virudhunagar!\n\n"
        f"Thank you for participating in {ev_title} — State Level Inter-Collegiate Meet (Lot Number: {lot_no}).\n"
        + intro_block
        + "\n\nAttached Files:\n"
        + "\n".join(attached_lines)
        + "\n\nWarm regards,\n"
        f"Organizing Committee — {ev_title}\n"
        "Department of Information Technology\n"
        "Virudhunagar Hindu Nadars' Senthikumara Nadar College (Autonomous), Virudhunagar – 626001\n"
    )

    template_vars = {
        "event_title": ev_title,
        "lot_number": str(lot_no),
        "college_name": college_name,
        "department_name": department_name,
        "leader_email": recipient,
        "participant_summary": "\n".join(summary_lines),
        "attachments_list": "\n".join(attached_lines),
    }

    if custom_subject and str(custom_subject).strip():
        rendered_subj = _render_email_template(str(custom_subject).strip(), template_vars)
        subject = " ".join(rendered_subj.splitlines()).strip() or default_subject
    else:
        subject = default_subject

    if custom_body and str(custom_body).strip():
        body = _render_email_template(str(custom_body), template_vars)
    else:
        body = default_body

    attachments = []
    hod_sig_path = Config.HOD_SIGNATURE_PATH if os.path.exists(Config.HOD_SIGNATURE_PATH) else None
    principal_sig_path = Config.PRINCIPAL_SIGNATURE_PATH if os.path.exists(Config.PRINCIPAL_SIGNATURE_PATH) else None

    for reg in cert_regs:
        pdf_buf = generate_certificate_pdf(
            participant_name=reg["participant_name"],
            college_name=college_name,
            department_name=department_name,
            event_name=reg["event_name"],
            winner_rank=reg.get("winner_rank"),
            event_date=event_date,
            logo_path=logo_path,
            event_title=ev_title,
            hod_sig_path=hod_sig_path,
            principal_sig_path=principal_sig_path,
        )
        rank_tag = f"Winner_{reg['winner_rank']}" if reg.get("winner_rank") in (1, 2, 3) else "Participation"
        cert_name = (
            f"{ev_slug}_Lot{lot_no}_{_safe_filename(reg['event_name'])}_{_safe_filename(reg['participant_name'])}_{rank_tag}.pdf"
        )
        attachments.append(
            {
                "filename": cert_name,
                "maintype": "application",
                "subtype": "pdf",
                "content_type": "application/pdf",
                "data": pdf_buf.read(),
            }
        )

    if include_generated_receipt:
        receipt_pdf_buf = generate_payment_receipt_pdf(
            team=team,
            receipt_date=eff_receipt_date,
            event_title=ev_title,
            logo_path=logo_path,
            hod_sig_path=hod_sig_path,
        )
        attachments.append(
            {
                "filename": f"Lot_{lot_no}_Payment_Receipt.pdf",
                "maintype": "application",
                "subtype": "pdf",
                "content_type": "application/pdf",
                "data": receipt_pdf_buf.read(),
            }
        )

    if include_uploaded_ss:
        receipt_path = team.get("payment_receipt_path")
        if receipt_path and os.path.exists(receipt_path):
            mime_type, _ = mimetypes.guess_type(receipt_path)
            if mime_type and "/" in mime_type:
                maintype, subtype = mime_type.split("/", 1)
            else:
                maintype, subtype = "application", "octet-stream"
            orig_name = team.get("payment_receipt_original_name") or os.path.basename(receipt_path)
            attach_name = f"Payment_SS_Lot{lot_no}_{orig_name}"
            with open(receipt_path, "rb") as rf:
                attachments.append(
                    {
                        "filename": attach_name,
                        "maintype": maintype,
                        "subtype": subtype,
                        "content_type": f"{maintype}/{subtype}",
                        "data": rf.read(),
                    }
                )

    if has_team_extra:
        attachments.append(
            {
                "filename": team_extra_attachment["filename"],
                "maintype": team_extra_attachment.get("maintype") or "application",
                "subtype": team_extra_attachment.get("subtype") or "octet-stream",
                "content_type": team_extra_attachment.get("content_type") or "application/octet-stream",
                "data": team_extra_attachment["data"],
            }
        )

    if has_extra:
        attachments.append(
            {
                "filename": extra_attachment["filename"],
                "maintype": extra_attachment.get("maintype") or "application",
                "subtype": extra_attachment.get("subtype") or "octet-stream",
                "content_type": extra_attachment.get("content_type") or "application/octet-stream",
                "data": extra_attachment["data"],
            }
        )

    return recipient, subject, body, attachments


def build_team_certificates_message(
    team,
    registrations,
    settings,
    logo_path,
    smtp_cfg,
    participation_only=False,
    receipt_only=False,
    include_generated_receipt=True,
    include_uploaded_ss=False,
    receipt_date=None,
    extra_attachment=None,
    team_extra_attachment=None,
    custom_subject=None,
    custom_body=None,
):
    recipient, subject, body, attachments = _prepare_team_email_data(
        team,
        registrations,
        settings,
        logo_path,
        participation_only=participation_only,
        receipt_only=receipt_only,
        include_generated_receipt=include_generated_receipt,
        include_uploaded_ss=include_uploaded_ss,
        receipt_date=receipt_date,
        extra_attachment=extra_attachment,
        team_extra_attachment=team_extra_attachment,
        custom_subject=custom_subject,
        custom_body=custom_body,
    )
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{smtp_cfg['from_name']} <{smtp_cfg['username']}>"
    msg["To"] = recipient
    msg.set_content(body)

    for att in attachments:
        msg.add_attachment(
            att["data"],
            maintype=att["maintype"],
            subtype=att["subtype"],
            filename=att["filename"],
        )

    return msg, subject


def _parse_recipient_emails(recipient_or_list):
    """Normalizes a single email, comma/semicolon-separated string, or iterable into a deduplicated list."""
    raw_items = (
        [recipient_or_list]
        if isinstance(recipient_or_list, str)
        else list(recipient_or_list or [])
    )
    cleaned = []
    seen = set()
    for item in raw_items:
        for part in str(item or "").replace(";", ",").split(","):
            addr = part.strip()
            if addr and addr.lower() not in seen:
                seen.add(addr.lower())
                cleaned.append(addr)
    return cleaned


def _send_via_https_transport(transport, smtp_cfg, recipient, subject, body, attachments=None, html_body=None):
    attachments = attachments or []
    recipients = _parse_recipient_emails(recipient)
    if not recipients:
        raise RuntimeError("No recipient email address provided.")

    if transport == "brevo":
        payload = {
            "sender": {"name": smtp_cfg["from_name"], "email": smtp_cfg["username"]},
            "to": [{"email": addr} for addr in recipients],
            "subject": subject,
            "textContent": body,
        }
        if html_body:
            payload["htmlContent"] = html_body
        if attachments:
            payload["attachment"] = [
                {
                    "name": att["filename"],
                    "content": base64.b64encode(att["data"]).decode("ascii"),
                }
                for att in attachments
            ]
        _https_json_request(
            "https://api.brevo.com/v3/smtp/email",
            method="POST",
            payload=payload,
            headers={"api-key": smtp_cfg["api_key"]},
            timeout=60,
        )
        return

    if transport == "resend":
        from_header = f"{smtp_cfg['from_name']} <{smtp_cfg['username']}>"
        payload = {
            "from": from_header,
            "to": recipients,
            "subject": subject,
            "text": body,
        }
        if html_body:
            payload["html"] = html_body
        if attachments:
            payload["attachments"] = [
                {
                    "filename": att["filename"],
                    "content": base64.b64encode(att["data"]).decode("ascii"),
                }
                for att in attachments
            ]
        _https_json_request(
            "https://api.resend.com/emails",
            method="POST",
            payload=payload,
            headers={"Authorization": f"Bearer {smtp_cfg['api_key']}"},
            timeout=60,
        )
        return

    if transport == "webhook":
        payload = {
            "action": "send",
            "secret": smtp_cfg["webhook_secret"],
            "to": ", ".join(recipients),
            "from_name": smtp_cfg["from_name"],
            "subject": subject,
            "body": body,
            "html_body": html_body or "",
            "attachments": [
                {
                    "filename": att["filename"],
                    "content_type": att["content_type"],
                    "content_base64": base64.b64encode(att["data"]).decode("ascii"),
                }
                for att in attachments
            ],
        }
        _, raw = _https_json_request(smtp_cfg["webhook_url"], method="POST", payload=payload, timeout=60)
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and parsed.get("success") is False:
                    raise RuntimeError(parsed.get("error") or "Webhook returned failure.")
            except json.JSONDecodeError:
                pass
        return


def _send_smtp_message(smtp_cfg, msg, server=None):
    """Sends an EmailMessage over SMTP with reconnect-once handling; returns active_server if caller supplied one."""
    own_server = server is None
    active_server = server if server is not None else open_smtp_connection(smtp_cfg)
    try:
        try:
            active_server.send_message(msg)
        except (smtplib.SMTPServerDisconnected, OSError):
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
    return active_server


def _format_participants_summary(participants):
    """Formats participant list into plain-text lines and HTML table rows."""
    participant_lines = []
    participant_rows_html = []
    for idx, p in enumerate(participants or [], start=1):
        p_name = str(p.get("participant_name") or "").strip()
        e_name = str(p.get("event_name") or "").strip()
        label = f"{p_name} ({e_name})" if e_name else p_name
        participant_lines.append(f"  {idx}. {label}")
        participant_rows_html.append(
            "<tr>"
            f"<td style=\"padding:7px 10px;border-bottom:1px solid #e2e8f0;color:#475569;font-size:13px;\">{idx}</td>"
            f"<td style=\"padding:7px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-size:13px;font-weight:600;\">{html.escape(p_name)}</td>"
            f"<td style=\"padding:7px 10px;border-bottom:1px solid #e2e8f0;color:#334155;font-size:13px;\">{html.escape(e_name or '—')}</td>"
            "</tr>"
        )

    if not participant_rows_html:
        participant_lines.append("  (No participants listed)")
        participant_rows_html.append(
            "<tr><td colspan=\"3\" style=\"padding:8px 10px;color:#64748b;font-size:13px;\">No participants listed</td></tr>"
        )

    return "\n".join(participant_lines), "".join(participant_rows_html)


def _send_html_notification_email(
    recipient_email, settings, subject, text_body, html_body, attachments=None
):
    """Dispatches an HTML + plain-text notification email to one or more recipients across any configured transport."""
    recipients = _parse_recipient_emails(recipient_email)
    if not recipients:
        raise RuntimeError("Admin notification email address is not configured.")

    attachments = list(attachments or [])
    smtp_cfg = _resolve_smtp_config(settings)
    transport = smtp_cfg["transport"]

    if transport in ("brevo", "resend", "webhook"):
        _send_via_https_transport(
            transport,
            smtp_cfg,
            recipients,
            subject,
            text_body,
            attachments=attachments,
            html_body=html_body,
        )
        return subject

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{smtp_cfg['from_name']} <{smtp_cfg['username']}>"
    msg["To"] = ", ".join(recipients)
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    for att in attachments:
        msg.add_attachment(
            att["data"],
            maintype=att["maintype"],
            subtype=att["subtype"],
            filename=att["filename"],
        )
    _send_smtp_message(smtp_cfg, msg, server=None)
    return subject


def build_admin_verification_request_email(
    ev_title,
    college_name,
    department_name,
    participants,
    submitted_at_str,
    admin_verify_url,
    payment_ss_filename="",
):
    """Builds subject, plain-text fallback, and concise HTML body for an admin verification alert."""
    subject = f"Verification Request: {college_name} ({department_name}) — {ev_title}"
    participant_text, rows_html = _format_participants_summary(participants)

    ss_line_text = f"Payment Screenshot: Attached ({payment_ss_filename})\n" if payment_ss_filename else ""
    text_body = (
        f"New Team Verification Request — {ev_title}\n\n"
        f"College: {college_name}\n"
        f"Department: {department_name}\n"
        f"Date & Time: {submitted_at_str}\n"
        + ss_line_text
        + "\nParticipants:\n"
        + participant_text
        + "\n\n"
        f"Approve / Open Verification Desk:\n{admin_verify_url}\n"
    )

    safe_title = html.escape(ev_title)
    safe_college = html.escape(college_name)
    safe_dept = html.escape(department_name)
    safe_dt = html.escape(submitted_at_str)
    safe_url = html.escape(admin_verify_url, quote=True)
    ss_row_html = ""
    if payment_ss_filename:
        ss_row_html = (
            "<tr>"
            '<td style="padding:6px 0;width:130px;color:#475569;font-size:13px;font-weight:700;vertical-align:top;">Payment SS</td>'
            f'<td style="padding:6px 0;color:#0f172a;font-size:13px;">Attached ({html.escape(payment_ss_filename)})</td>'
            "</tr>"
        )

    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8" /></head>
<body style="margin:0;padding:18px;background:#f1f5f9;font-family:Arial,Helvetica,sans-serif;color:#0f172a;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:600px;margin:0 auto;background:#ffffff;border:1px solid #cbd5e1;border-radius:10px;overflow:hidden;">
    <tr>
      <td style="padding:16px 20px;background:#1e3a8a;color:#ffffff;">
        <div style="font-size:12px;letter-spacing:0.6px;text-transform:uppercase;opacity:0.9;">{safe_title}</div>
        <div style="font-size:18px;font-weight:700;margin-top:4px;">Team Verification Request</div>
      </td>
    </tr>
    <tr>
      <td style="padding:18px 20px;">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;margin-bottom:14px;">
          <tr>
            <td style="padding:6px 0;width:130px;color:#475569;font-size:13px;font-weight:700;vertical-align:top;">College</td>
            <td style="padding:6px 0;color:#0f172a;font-size:14px;font-weight:600;">{safe_college}</td>
          </tr>
          <tr>
            <td style="padding:6px 0;width:130px;color:#475569;font-size:13px;font-weight:700;vertical-align:top;">Department</td>
            <td style="padding:6px 0;color:#0f172a;font-size:14px;">{safe_dept}</td>
          </tr>
          <tr>
            <td style="padding:6px 0;width:130px;color:#475569;font-size:13px;font-weight:700;vertical-align:top;">Date &amp; Time</td>
            <td style="padding:6px 0;color:#0f172a;font-size:13px;">{safe_dt}</td>
          </tr>
          {ss_row_html}
        </table>

        <div style="font-size:13px;font-weight:700;color:#334155;margin:12px 0 6px;">Participants</div>
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="border:1px solid #e2e8f0;border-collapse:collapse;border-radius:6px;">
          <thead>
            <tr style="background:#f8fafc;">
              <th align="left" style="padding:7px 10px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;width:36px;">#</th>
              <th align="left" style="padding:7px 10px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;">Participant Name</th>
              <th align="left" style="padding:7px 10px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;">Event</th>
            </tr>
          </thead>
          <tbody>
            {rows_html}
          </tbody>
        </table>

        <div style="margin-top:20px;text-align:center;">
          <a href="{safe_url}" target="_blank" rel="noopener noreferrer"
             style="display:inline-block;padding:11px 22px;background:#16a34a;color:#ffffff;text-decoration:none;font-weight:700;font-size:14px;border-radius:8px;">
            Approve in Admin Panel
          </a>
        </div>
        <div style="margin-top:10px;text-align:center;font-size:11px;color:#64748b;word-break:break-all;">
          Direct link: <a href="{safe_url}" style="color:#1d4ed8;">{safe_url}</a>
        </div>
      </td>
    </tr>
  </table>
</body>
</html>"""
    return subject, text_body, html_body


def send_admin_verification_request_email(
    recipient_email,
    settings,
    college_name,
    department_name,
    participants,
    submitted_at_str,
    admin_verify_url,
    receipt_path=None,
    receipt_original_name=None,
):
    """Sends an HTML verification-request alert email (with payment receipt attached when available) to admin recipients."""
    ev_title = (settings.get("event_title") or "EYIS-2k'27").strip()
    attachments = []
    attach_name = ""
    if receipt_path and os.path.exists(receipt_path):
        mime_type, _ = mimetypes.guess_type(receipt_path)
        if mime_type and "/" in mime_type:
            maintype, subtype = mime_type.split("/", 1)
        else:
            maintype, subtype = "application", "octet-stream"
        orig_name = os.path.basename(receipt_original_name or "") or os.path.basename(receipt_path)
        attach_name = f"Payment_SS_{_safe_filename(college_name)[:40]}_{orig_name}"
        with open(receipt_path, "rb") as rf:
            attachments.append(
                {
                    "filename": attach_name,
                    "maintype": maintype,
                    "subtype": subtype,
                    "content_type": f"{maintype}/{subtype}",
                    "data": rf.read(),
                }
            )

    subject, text_body, html_body = build_admin_verification_request_email(
        ev_title=ev_title,
        college_name=college_name,
        department_name=department_name,
        participants=participants,
        submitted_at_str=submitted_at_str,
        admin_verify_url=admin_verify_url,
        payment_ss_filename=attach_name,
    )
    return _send_html_notification_email(
        recipient_email,
        settings,
        subject,
        text_body,
        html_body,
        attachments=attachments,
    )


def build_admin_approval_notification_email(
    ev_title,
    approved_teams,
    approved_at_str,
    admin_panel_url,
    approved_by="Admin",
):
    """Builds subject, plain-text fallback, and concise HTML body after admin approves one or more teams."""
    teams = list(approved_teams or [])
    admin_label = (approved_by or "Admin").strip() or "Admin"
    if len(teams) == 1:
        t0 = teams[0]
        subject = (
            f"Team Approved (Lot #{t0['lot_number']} by {admin_label}): "
            f"{t0['college_name']} ({t0['department_name']}) — {ev_title}"
        )
        header_title = f"Team Approved — Lot #{t0['lot_number']}"
    else:
        lot_labels = ", ".join(f"#{t['lot_number']}" for t in teams)
        subject = f"Approved {len(teams)} Teams (Lots {lot_labels} by {admin_label}) — {ev_title}"
        header_title = f"{len(teams)} Teams Approved"

    approved_by_label = "Approved By (Admin ID)" if admin_label.upper().startswith("ADM-") else "Approved By"
    text_blocks = [
        f"{header_title} — {ev_title}",
        f"{approved_by_label}: {admin_label}",
        f"Approved Date & Time: {approved_at_str}",
        "",
    ]
    team_sections_html = []

    for t in teams:
        lot_no = t["lot_number"]
        college_name = t["college_name"]
        department_name = t["department_name"]
        participants = t.get("participants") or []
        participant_text, rows_html = _format_participants_summary(participants)

        text_blocks.append(f"Lot #{lot_no} — {college_name} ({department_name})")
        text_blocks.append("Participants:")
        text_blocks.append(participant_text)
        text_blocks.append("")

        team_sections_html.append(
            f"""
            <div style="border:1px solid #e2e8f0;border-radius:8px;padding:12px 14px;margin-top:12px;">
              <div style="font-size:14px;font-weight:700;color:#15803d;margin-bottom:6px;">Lot #{html.escape(str(lot_no))}</div>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;margin-bottom:10px;">
                <tr>
                  <td style="padding:3px 0;width:110px;color:#475569;font-size:13px;font-weight:700;">College</td>
                  <td style="padding:3px 0;color:#0f172a;font-size:13px;font-weight:600;">{html.escape(college_name)}</td>
                </tr>
                <tr>
                  <td style="padding:3px 0;width:110px;color:#475569;font-size:13px;font-weight:700;">Department</td>
                  <td style="padding:3px 0;color:#0f172a;font-size:13px;">{html.escape(department_name)}</td>
                </tr>
              </table>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="border:1px solid #e2e8f0;border-collapse:collapse;">
                <thead>
                  <tr style="background:#f8fafc;">
                    <th align="left" style="padding:6px 10px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;width:36px;">#</th>
                    <th align="left" style="padding:6px 10px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;">Participant Name</th>
                    <th align="left" style="padding:6px 10px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;">Event</th>
                  </tr>
                </thead>
                <tbody>
                  {rows_html}
                </tbody>
              </table>
            </div>
            """
        )

    text_blocks.append(f"Open Admin Panel:\n{admin_panel_url}\n")
    text_body = "\n".join(text_blocks)

    safe_title = html.escape(ev_title)
    safe_header = html.escape(header_title)
    safe_admin = html.escape(admin_label)
    safe_dt = html.escape(approved_at_str)
    safe_url = html.escape(admin_panel_url, quote=True)

    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8" /></head>
<body style="margin:0;padding:18px;background:#f1f5f9;font-family:Arial,Helvetica,sans-serif;color:#0f172a;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:600px;margin:0 auto;background:#ffffff;border:1px solid #cbd5e1;border-radius:10px;overflow:hidden;">
    <tr>
      <td style="padding:16px 20px;background:#15803d;color:#ffffff;">
        <div style="font-size:12px;letter-spacing:0.6px;text-transform:uppercase;opacity:0.9;">{safe_title}</div>
        <div style="font-size:18px;font-weight:700;margin-top:4px;">{safe_header}</div>
      </td>
    </tr>
    <tr>
      <td style="padding:18px 20px;">
        <div style="font-size:13px;color:#334155;margin-bottom:4px;">
          <strong>{html.escape(approved_by_label)}:</strong> {safe_admin}
        </div>
        <div style="font-size:13px;color:#334155;margin-bottom:6px;">
          <strong>Approved Date &amp; Time:</strong> {safe_dt}
        </div>
        {"".join(team_sections_html)}
        <div style="margin-top:18px;text-align:center;">
          <a href="{safe_url}" target="_blank" rel="noopener noreferrer"
             style="display:inline-block;padding:10px 20px;background:#1e3a8a;color:#ffffff;text-decoration:none;font-weight:700;font-size:13px;border-radius:8px;">
            Open Approved Teams in Admin Panel
          </a>
        </div>
      </td>
    </tr>
  </table>
</body>
</html>"""
    return subject, text_body, html_body


def send_admin_approval_notification_email(
    recipient_email,
    settings,
    approved_teams,
    approved_at_str,
    admin_panel_url,
    approved_by="Admin",
):
    """Sends an HTML approval confirmation email to the configured admin recipient addresses."""
    ev_title = (settings.get("event_title") or "EYIS-2k'27").strip()
    subject, text_body, html_body = build_admin_approval_notification_email(
        ev_title=ev_title,
        approved_teams=approved_teams,
        approved_at_str=approved_at_str,
        admin_panel_url=admin_panel_url,
        approved_by=approved_by,
    )
    return _send_html_notification_email(recipient_email, settings, subject, text_body, html_body)


def build_admin_team_action_email(
    ev_title,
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
    """Builds subject, plain-text fallback, and concise HTML body for team reject, delete, or modification alerts."""
    admin_label = (action_by or "Admin").strip() or "Admin"
    subject = f"{subject_title} (by {admin_label}) — {ev_title}"

    action_by_label = "Action By (Admin ID)" if admin_label.upper().startswith("ADM-") else "Action By"
    rows = [
        (action_by_label, admin_label),
        ("Date & Time", action_at_str),
    ]
    for label, value in (detail_rows or []):
        if value is not None and str(value).strip() != "":
            rows.append((str(label), str(value)))

    text_lines = [f"{header_title} — {ev_title}", ""]
    detail_rows_html = []
    for label, value in rows:
        text_lines.append(f"{label}: {value}")
        detail_rows_html.append(
            "<tr>"
            f"<td style=\"padding:6px 0;width:155px;color:#475569;font-size:13px;font-weight:700;vertical-align:top;\">{html.escape(label)}</td>"
            f"<td style=\"padding:6px 0;color:#0f172a;font-size:13px;\">{html.escape(value)}</td>"
            "</tr>"
        )

    participants_block_html = ""
    if participants:
        participant_text, p_rows_html = _format_participants_summary(participants)
        text_lines.extend(["", "Participants:", participant_text])
        participants_block_html = f"""
        <div style="font-size:13px;font-weight:700;color:#334155;margin:14px 0 6px;">Participants</div>
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="border:1px solid #e2e8f0;border-collapse:collapse;">
          <thead>
            <tr style="background:#f8fafc;">
              <th align="left" style="padding:6px 10px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;width:36px;">#</th>
              <th align="left" style="padding:6px 10px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;">Participant Name</th>
              <th align="left" style="padding:6px 10px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;">Event</th>
            </tr>
          </thead>
          <tbody>
            {p_rows_html}
          </tbody>
        </table>"""

    teams_block_html = ""
    if teams_summary:
        text_lines.extend(["", "Affected Teams:"])
        t_rows = []
        for idx, t in enumerate(teams_summary, start=1):
            lot_label = f"Lot #{t['lot_number']}" if t.get("lot_number") is not None else (t.get("verification_status") or "PENDING")
            c_name = str(t.get("college_name") or "")
            d_name = str(t.get("department_name") or "")
            text_lines.append(f"  {idx}. [{lot_label}] {c_name} ({d_name})")
            t_rows.append(
                "<tr>"
                f"<td style=\"padding:6px 10px;border-bottom:1px solid #e2e8f0;color:#475569;font-size:12px;\">{idx}</td>"
                f"<td style=\"padding:6px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-size:12px;font-weight:700;\">{html.escape(lot_label)}</td>"
                f"<td style=\"padding:6px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-size:12px;\">{html.escape(c_name)} ({html.escape(d_name)})</td>"
                "</tr>"
            )
        teams_block_html = f"""
        <div style="font-size:13px;font-weight:700;color:#334155;margin:14px 0 6px;">Affected Teams</div>
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="border:1px solid #e2e8f0;border-collapse:collapse;">
          <thead>
            <tr style="background:#f8fafc;">
              <th align="left" style="padding:6px 10px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;width:36px;">#</th>
              <th align="left" style="padding:6px 10px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;">Lot / Status</th>
              <th align="left" style="padding:6px 10px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;">College &amp; Department</th>
            </tr>
          </thead>
          <tbody>
            {"".join(t_rows)}
          </tbody>
        </table>"""

    button_block_html = ""
    if admin_panel_url:
        text_lines.extend(["", f"{button_label}:", admin_panel_url])
        safe_url = html.escape(admin_panel_url, quote=True)
        button_block_html = f"""
        <div style="margin-top:18px;text-align:center;">
          <a href="{safe_url}" target="_blank" rel="noopener noreferrer"
             style="display:inline-block;padding:10px 20px;background:#1e3a8a;color:#ffffff;text-decoration:none;font-weight:700;font-size:13px;border-radius:8px;">
            {html.escape(button_label)}
          </a>
        </div>"""

    text_body = "\n".join(text_lines) + "\n"
    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8" /></head>
<body style="margin:0;padding:18px;background:#f1f5f9;font-family:Arial,Helvetica,sans-serif;color:#0f172a;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:600px;margin:0 auto;background:#ffffff;border:1px solid #cbd5e1;border-radius:10px;overflow:hidden;">
    <tr>
      <td style="padding:16px 20px;background:{html.escape(header_color)};color:#ffffff;">
        <div style="font-size:12px;letter-spacing:0.6px;text-transform:uppercase;opacity:0.9;">{html.escape(ev_title)}</div>
        <div style="font-size:18px;font-weight:700;margin-top:4px;">{html.escape(header_title)}</div>
      </td>
    </tr>
    <tr>
      <td style="padding:18px 20px;">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;">
          {"".join(detail_rows_html)}
        </table>
        {participants_block_html}
        {teams_block_html}
        {button_block_html}
      </td>
    </tr>
  </table>
</body>
</html>"""
    return subject, text_body, html_body


def send_admin_team_action_email(
    recipient_email,
    settings,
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
    """Sends an HTML team action alert email (reject, delete, modification) to configured admin addresses."""
    ev_title = (settings.get("event_title") or "EYIS-2k'27").strip()
    subject, text_body, html_body = build_admin_team_action_email(
        ev_title=ev_title,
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
    return _send_html_notification_email(recipient_email, settings, subject, text_body, html_body)


def send_team_certificates_email(
    team,
    registrations,
    settings,
    logo_path,
    server=None,
    participation_only=False,
    receipt_only=False,
    include_generated_receipt=True,
    include_uploaded_ss=False,
    receipt_date=None,
    extra_attachment=None,
    team_extra_attachment=None,
    custom_subject=None,
    custom_body=None,
):
    """
    Generates winner/participation certificates (or skips certificates when receipt_only=True)
    for the team, optionally attaches the generated official Payment Receipt PDF, the team's
    uploaded Payment SS, a per-team uploaded file (e.g. Attendance Certificate), and/or a shared
    extra file, and emails them to team['leader_email'].
    """
    smtp_cfg = _resolve_smtp_config(settings)
    transport = smtp_cfg["transport"]

    if transport in ("brevo", "resend", "webhook"):
        recipient, subject, body, attachments = _prepare_team_email_data(
            team,
            registrations,
            settings,
            logo_path,
            participation_only=participation_only,
            receipt_only=receipt_only,
            include_generated_receipt=include_generated_receipt,
            include_uploaded_ss=include_uploaded_ss,
            receipt_date=receipt_date,
            extra_attachment=extra_attachment,
            team_extra_attachment=team_extra_attachment,
            custom_subject=custom_subject,
            custom_body=custom_body,
        )
        _send_via_https_transport(transport, smtp_cfg, recipient, subject, body, attachments)
        active = server if server is not None else {"_https_transport": transport, "cfg": smtp_cfg}
        return (subject, active) if server is not None else subject

    msg, subject = build_team_certificates_message(
        team,
        registrations,
        settings,
        logo_path,
        smtp_cfg,
        participation_only=participation_only,
        receipt_only=receipt_only,
        include_generated_receipt=include_generated_receipt,
        include_uploaded_ss=include_uploaded_ss,
        receipt_date=receipt_date,
        extra_attachment=extra_attachment,
        team_extra_attachment=team_extra_attachment,
        custom_subject=custom_subject,
        custom_body=custom_body,
    )

    own_server = server is None
    active_server = _send_smtp_message(smtp_cfg, msg, server=server)
    return (subject, active_server) if not own_server else subject
