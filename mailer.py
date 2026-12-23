import base64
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
                "filename": f"{ev_slug}_Lot{lot_no}_Payment_Receipt.pdf",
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


def _send_via_https_transport(transport, smtp_cfg, recipient, subject, body, attachments):
    if transport == "brevo":
        payload = {
            "sender": {"name": smtp_cfg["from_name"], "email": smtp_cfg["username"]},
            "to": [{"email": recipient}],
            "subject": subject,
            "textContent": body,
            "attachment": [
                {
                    "name": att["filename"],
                    "content": base64.b64encode(att["data"]).decode("ascii"),
                }
                for att in attachments
            ],
        }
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
            "to": [recipient],
            "subject": subject,
            "text": body,
            "attachments": [
                {
                    "filename": att["filename"],
                    "content": base64.b64encode(att["data"]).decode("ascii"),
                }
                for att in attachments
            ],
        }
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
            "to": recipient,
            "from_name": smtp_cfg["from_name"],
            "subject": subject,
            "body": body,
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

    return (subject, active_server) if not own_server else subject
