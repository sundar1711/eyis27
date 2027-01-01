import base64
import io
import os
import re
import threading
from reportlab.lib import colors
from reportlab.lib import rl_accel as _rl_accel
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, A5, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.graphics.shapes import Drawing, Rect
from reportlab.pdfbase import pdfdoc as _rl_pdfdoc
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import registerFontFamily
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from PIL import Image as PILImage
from PIL import ImageChops, ImageEnhance, ImageFilter, ImageOps


def _fast_ascii_base85_encode(data):
    """C-accelerated Adobe ASCII85 encoder matching ReportLab's asciiBase85Encode."""
    if isinstance(data, str):
        data = data.encode("latin1")
    return base64.a85encode(data, foldspaces=False, adobe=False).decode("ascii") + "~>"


# ReportLab 4.x uses a pure-Python asciiBase85Encode loop when _rl_accel C extension is absent.
if not getattr(_rl_accel, "_c_asciiBase85Encode", False):
    _rl_pdfdoc.asciiBase85Encode = _fast_ascii_base85_encode
    _rl_accel.asciiBase85Encode = _fast_ascii_base85_encode


def _bw_styles():
    styles = getSampleStyleSheet()
    return {
        "college": ParagraphStyle(
            "BWCollege",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=13.5,
            leading=17,
            alignment=TA_CENTER,
            textColor=colors.black,
        ),
        "dept": ParagraphStyle(
            "BWDept",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=11.5,
            leading=14.5,
            alignment=TA_CENTER,
            textColor=colors.black,
        ),
        "sub": ParagraphStyle(
            "BWSub",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=13,
            alignment=TA_CENTER,
            textColor=colors.black,
        ),
        "cell": ParagraphStyle(
            "BWCell",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=13,
            alignment=TA_LEFT,
            textColor=colors.black,
        ),
        "cell_center": ParagraphStyle(
            "BWCellCenter",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=13,
            alignment=TA_CENTER,
            textColor=colors.black,
        ),
        "cell_bold_center": ParagraphStyle(
            "BWCellBoldCenter",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=10.5,
            leading=13.5,
            alignment=TA_CENTER,
            textColor=colors.black,
        ),
        "meta": ParagraphStyle(
            "BWMeta",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=13,
            alignment=TA_LEFT,
            textColor=colors.black,
        ),
        "footer": ParagraphStyle(
            "BWFooter",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=13,
            alignment=TA_LEFT,
            textColor=colors.black,
        ),
    }


def _esc(val):
    if val is None:
        return ""
    return (
        str(val)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def generate_staff_event_report_pdf(
    events_with_rows,
    event_title="EYIS-2k'27",
    subtitle_tag=None,
    hide_coordinator=False,
):
    """
    Generates a pure Black & White, print-aligned PDF report for staff coordinators.
    events_with_rows: list of dicts {event: {...}, rows: [{lot_number, participant_name, college_name, department_name}]}
    subtitle_tag: optional suffix (e.g., for supplementary late-registered teams reports)
    hide_coordinator: when True, omits the Coordinator field from the event metadata box
    """
    ev_title = (event_title or "EYIS-2k'27").strip()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=32,
        bottomMargin=32,
        title=f"{ev_title} Event Attendance Report",
    )
    st = _bw_styles()
    story = []

    for idx, item in enumerate(events_with_rows):
        if idx > 0:
            story.append(PageBreak())

        ev = item["event"]
        rows = item["rows"]

        story.append(Paragraph("VIRUDHUNAGAR HINDU NADARS' SENTHIKUMARA NADAR COLLEGE", st["college"]))
        story.append(Paragraph("Department Of Information Technology", st["dept"]))
        sheet_label = (
            f"EVENT PARTICIPANTS &amp; SIGNATURE SHEET ({_esc(subtitle_tag)})"
            if subtitle_tag
            else "EVENT PARTICIPANTS &amp; SIGNATURE SHEET"
        )
        story.append(Paragraph(f"{_esc(ev_title)} — STATE LEVEL INTER-COLLEGIATE MEET | {sheet_label}", st["sub"]))
        story.append(Spacer(1, 10))

        timing_str = (ev.get("timing") or "").strip() or "______________________"
        venue_str = (ev.get("venue") or "").strip() or "______________________"
        if ev.get("has_prelims"):
            pre_str = (ev.get("prelims_timing") or "").strip() or "TBA"
            timing_label = f"Prelims: {pre_str} | Finals: {timing_str}"
            pre_venue = (ev.get("prelims_venue") or "").strip() or "TBA"
            venue_label = f"Prelims: {pre_venue} | Finals: {venue_str}"
        else:
            timing_label = timing_str
            venue_label = venue_str

        if hide_coordinator:
            meta_data = [
                [
                    Paragraph(f"<b>Event Name:</b> {_esc(ev.get('name'))}", st["meta"]),
                    Paragraph(f"<b>Venue:</b> {_esc(venue_label)}", st["meta"]),
                ],
                [
                    Paragraph(f"<b>Timing:</b> {_esc(timing_label)}", st["meta"]),
                    "",
                ],
            ]
            meta_style_cmds = [("SPAN", (0, 1), (1, 1))]
        else:
            coord_display = (ev.get("coordinator_name") or "").strip()
            coord_phone = (ev.get("coordinator_phone") or "").strip()
            if coord_display and coord_phone:
                coord_text = f"{coord_display} ({coord_phone})"
            elif coord_display:
                coord_text = coord_display
            elif coord_phone:
                coord_text = coord_phone
            else:
                coord_text = "___________________________"

            meta_data = [
                [
                    Paragraph(f"<b>Event Name:</b> {_esc(ev.get('name'))}", st["meta"]),
                    Paragraph(f"<b>Venue:</b> {_esc(venue_label)}", st["meta"]),
                ],
                [
                    Paragraph(f"<b>Timing:</b> {_esc(timing_label)}", st["meta"]),
                    Paragraph(f"<b>Coordinator:</b> {_esc(coord_text)}", st["meta"]),
                ],
            ]
            meta_style_cmds = []

        meta_table = Table(meta_data, colWidths=[261.6, 261.6])
        meta_table.setStyle(
            TableStyle(
                meta_style_cmds
                + [
                    ("BOX", (0, 0), (-1, -1), 1.2, colors.black),
                    ("INNERGRID", (0, 0), (-1, -1), 0.8, colors.black),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        story.append(meta_table)
        story.append(Spacer(1, 10))

        table_data = [
            [
                Paragraph("<b>S.No</b>", st["cell_bold_center"]),
                Paragraph("<b>Lot No.</b>", st["cell_bold_center"]),
                Paragraph("<b>Participant Name</b>", st["cell_bold_center"]),
                Paragraph("<b>College Name</b>", st["cell_bold_center"]),
                Paragraph("<b>Department</b>", st["cell_bold_center"]),
                Paragraph("<b>Signature</b>", st["cell_bold_center"]),
            ]
        ]

        if not rows:
            table_data.append(
                [
                    Paragraph("—", st["cell_center"]),
                    Paragraph("—", st["cell_center"]),
                    Paragraph("No participants registered for this event yet.", st["cell"]),
                    Paragraph("", st["cell"]),
                    Paragraph("", st["cell"]),
                    Paragraph("", st["cell"]),
                ]
            )
        else:
            for r_idx, row in enumerate(rows, start=1):
                table_data.append(
                    [
                        Paragraph(str(r_idx), st["cell_center"]),
                        Paragraph(str(row["lot_number"]), st["cell_bold_center"]),
                        Paragraph(_esc(row["participant_name"]), st["cell"]),
                        Paragraph(_esc(row["college_name"]), st["cell"]),
                        Paragraph(_esc(row["department_name"]), st["cell"]),
                        Paragraph("", st["cell"]),
                    ]
                )

        # Total available width: 523.2 pt
        col_widths = [38, 50, 125, 134, 88, 88.2]
        row_heights = []
        for r_i, row_cells in enumerate(table_data):
            min_h = 26 if r_i == 0 else 32
            needed_h = min_h
            for c_i, cell in enumerate(row_cells):
                if hasattr(cell, "wrap"):
                    _, ch = cell.wrap(col_widths[c_i] - 10, 1000)
                    needed_h = max(needed_h, ch + 10)
            row_heights.append(needed_h)

        part_table = Table(
            table_data,
            colWidths=col_widths,
            rowHeights=row_heights,
            repeatRows=1,
        )
        part_table.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 1.25, colors.black),
                    ("INNERGRID", (0, 0), (-1, -1), 0.8, colors.black),
                    ("LINEBELOW", (0, 0), (-1, 0), 1.25, colors.black),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(part_table)
        story.append(Spacer(1, 18))

        footer_table = Table(
            [
                [
                    Paragraph(f"Total Registered Participants: {len(rows)}", st["footer"]),
                    Paragraph(
                        "Event Coordinator / Staff Signature: ___________________________",
                        ParagraphStyle(
                            "BWFooterRight",
                            parent=st["footer"],
                            alignment=TA_RIGHT,
                        ),
                    ),
                ]
            ],
            colWidths=[200, 323.2],
        )
        footer_table.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        story.append(footer_table)

    doc.build(story)
    buffer.seek(0)
    return buffer


def _hollow_checkbox(size=13):
    d = Drawing(size, size)
    d.add(
        Rect(
            0,
            0,
            size,
            size,
            fillColor=colors.white,
            strokeColor=colors.black,
            strokeWidth=1.25,
        )
    )
    return d


def generate_team_verification_pdf(teams_data, event_title="EYIS-2k'27"):
    """
    Generates pure Black & White verification sheet(s) for team leaders
    containing Lot No., College, Department, Event Participants, and verification tick boxes.
    teams_data: list of team dicts, each containing 'events': [{event_name, participants: [str]}]
    """
    ev_title = (event_title or "EYIS-2k'27").strip()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=32,
        bottomMargin=32,
        title=f"{ev_title} Team Verification Sheet",
    )
    st = _bw_styles()
    story = []

    for idx, team in enumerate(teams_data):
        if idx > 0:
            story.append(PageBreak())

        story.append(Paragraph("VIRUDHUNAGAR HINDU NADARS' SENTHIKUMARA NADAR COLLEGE", st["college"]))
        story.append(Paragraph("Department Of Information Technology", st["dept"]))
        story.append(Paragraph(f"{_esc(ev_title)} — STATE LEVEL INTER-COLLEGIATE MEET | TEAM VERIFICATION SHEET", st["sub"]))
        story.append(Spacer(1, 10))

        info_rows = [
            [
                Paragraph(f"<b>Lot Number:</b> {team.get('lot_number') or 'PENDING'}", st["meta"]),
                Paragraph(f"<b>Coordinator / Leader Email:</b> {_esc(team['leader_email'])}", st["meta"]),
            ],
            [
                Paragraph(f"<b>College:</b> {_esc(team['college_name'])}", st["meta"]),
                Paragraph(f"<b>Department:</b> {_esc(team['department_name'])}", st["meta"]),
            ],
            [
                Paragraph(f"<b>Total Participants:</b> {team['unique_participant_count']}", st["meta"]),
                Paragraph(f"<b>Total Fee Paid (Incl. Taxes):</b> Rs. {team['total_amount']}/-", st["meta"]),
            ],
        ]
        info_table = Table(info_rows, colWidths=[261.6, 261.6])
        info_table.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 1.2, colors.black),
                    ("INNERGRID", (0, 0), (-1, -1), 0.8, colors.black),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        story.append(info_table)
        story.append(Spacer(1, 12))

        rows = [
            [
                Paragraph("<b>S.No</b>", st["cell_bold_center"]),
                Paragraph("<b>Event Name</b>", st["cell_bold_center"]),
                Paragraph("<b>Participant Name(s)</b>", st["cell_bold_center"]),
                Paragraph("<b>Verified</b>", st["cell_bold_center"]),
            ]
        ]

        ev_list = team.get("events", [])
        if not ev_list:
            rows.append(
                [
                    Paragraph("—", st["cell_center"]),
                    Paragraph("No events recorded", st["cell"]),
                    Paragraph("—", st["cell"]),
                    Paragraph("[   ]", st["cell_center"]),
                ]
            )
        else:
            for e_idx, ev in enumerate(ev_list, start=1):
                names_joined = "<br/>".join(_esc(n) for n in ev["participants"])
                rows.append(
                    [
                        Paragraph(str(e_idx), st["cell_center"]),
                        Paragraph(_esc(ev["event_name"]), st["cell"]),
                        Paragraph(names_joined, st["cell"]),
                        _hollow_checkbox(13),
                    ]
                )

        ev_table = Table(rows, colWidths=[40, 148, 265.2, 70], repeatRows=1)
        ev_table.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 1.25, colors.black),
                    ("INNERGRID", (0, 0), (-1, -1), 0.8, colors.black),
                    ("LINEBELOW", (0, 0), (-1, 0), 1.25, colors.black),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                    ("ALIGN", (3, 1), (3, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(ev_table)
        story.append(Spacer(1, 16))

        verify_box = Table(
            [
                [
                    _hollow_checkbox(14),
                    Paragraph(
                        "<b>Team Leader Confirmation:</b> I hereby verify that the college name, department, "
                        "participant names, and event entries listed above are correct for certificate generation.",
                        st["meta"],
                    ),
                ]
            ],
            colWidths=[24, 499.2],
        )
        verify_box.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 1.1, colors.black),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                    ("ALIGN", (0, 0), (0, 0), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        story.append(verify_box)
        story.append(Spacer(1, 28))

        sig_table = Table(
            [
                [
                    Paragraph("_____________________________<br/><b>Team Leader Signature</b>", st["cell_center"]),
                    Paragraph("_____________________________<br/><b>Verification Desk / Staff</b>", st["cell_center"]),
                ]
            ],
            colWidths=[261.6, 261.6],
        )
        story.append(sig_table)

    doc.build(story)
    buffer.seek(0)
    return buffer


def generate_winners_list_pdf(events_with_winners, event_title="EYIS-2k'27"):
    """
    Generates an event-wise Winners List PDF containing Place, Lot No., Participant Name(s),
    College Name, and Department Name.
    """
    ev_title = (event_title or "EYIS-2k'27").strip()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=32,
        bottomMargin=32,
        title=f"{ev_title} Event-Wise Winners List",
    )
    st = _bw_styles()
    story = []

    story.append(Paragraph("VIRUDHUNAGAR HINDU NADARS' SENTHIKUMARA NADAR COLLEGE", st["college"]))
    story.append(Paragraph("Department Of Information Technology", st["dept"]))
    story.append(Paragraph(f"{_esc(ev_title)} — STATE LEVEL INTER-COLLEGIATE MEET | EVENT-WISE WINNERS LIST", st["sub"]))
    story.append(Spacer(1, 12))

    rank_labels = {1: "1st Place", 2: "2nd Place", 3: "3rd Place"}

    for idx, item in enumerate(events_with_winners):
        ev = item["event"]
        winners = item["winners"]
        if idx > 0:
            story.append(Spacer(1, 12))

        story.append(Paragraph(f"<b>Event: {_esc(ev.get('name'))}</b>", st["meta"]))
        story.append(Spacer(1, 4))

        table_data = [
            [
                Paragraph("<b>Place</b>", st["cell_bold_center"]),
                Paragraph("<b>Lot No.</b>", st["cell_bold_center"]),
                Paragraph("<b>Participant Name(s)</b>", st["cell_bold_center"]),
                Paragraph("<b>College Name</b>", st["cell_bold_center"]),
                Paragraph("<b>Department</b>", st["cell_bold_center"]),
            ]
        ]

        if not winners:
            table_data.append(
                [
                    Paragraph("—", st["cell_center"]),
                    Paragraph("—", st["cell_center"]),
                    Paragraph("No winners selected for this event yet.", st["cell"]),
                    Paragraph("", st["cell"]),
                    Paragraph("", st["cell"]),
                ]
            )
        else:
            for w in winners:
                names_html = "<br/>".join(_esc(n) for n in w["participants"])
                table_data.append(
                    [
                        Paragraph(f"<b>{rank_labels.get(w['winner_rank'], str(w['winner_rank']))}</b>", st["cell_center"]),
                        Paragraph(str(w["lot_number"]), st["cell_bold_center"]),
                        Paragraph(names_html, st["cell"]),
                        Paragraph(_esc(w["college_name"]), st["cell"]),
                        Paragraph(_esc(w["department_name"]), st["cell"]),
                    ]
                )

        # Total available width: 523.2 pt
        t = Table(table_data, colWidths=[64, 54, 146, 153, 106.2], repeatRows=1)
        t.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 1.25, colors.black),
                    ("INNERGRID", (0, 0), (-1, -1), 0.8, colors.black),
                    ("LINEBELOW", (0, 0), (-1, 0), 1.25, colors.black),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(t)

    doc.build(story)
    buffer.seek(0)
    return buffer


def generate_team_participations_pdf(teams_with_participations, event_title="EYIS-2k'27"):
    """
    Generates a separate Team-Wise Participations List PDF (non-winning participants eligible for
    Participation Certificates), grouped by Team / Lot Number.
    """
    ev_title = (event_title or "EYIS-2k'27").strip()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=32,
        bottomMargin=32,
        title=f"{ev_title} Team-Wise Participations List",
    )
    st = _bw_styles()
    story = []

    story.append(Paragraph("VIRUDHUNAGAR HINDU NADARS' SENTHIKUMARA NADAR COLLEGE", st["college"]))
    story.append(Paragraph("Department Of Information Technology", st["dept"]))
    story.append(Paragraph(f"{_esc(ev_title)} — STATE LEVEL INTER-COLLEGIATE MEET | TEAM-WISE PARTICIPATIONS LIST", st["sub"]))
    story.append(Spacer(1, 12))

    if not teams_with_participations:
        story.append(Paragraph("No approved teams available.", st["meta"]))
    else:
        for idx, team in enumerate(teams_with_participations):
            if idx > 0:
                story.append(Spacer(1, 12))

            rows = team.get("participations", [])
            header_table = Table(
                [
                    [
                        Paragraph(f"<b>Lot No.:</b> {team.get('lot_number') or '—'}", st["meta"]),
                        Paragraph(f"<b>College:</b> {_esc(team.get('college_name'))}", st["meta"]),
                    ],
                    [
                        Paragraph(f"<b>Department:</b> {_esc(team.get('department_name'))}", st["meta"]),
                        Paragraph(f"<b>Participation Count:</b> {len(rows)}", st["meta"]),
                    ],
                ],
                colWidths=[210, 313.2],
            )
            header_table.setStyle(
                TableStyle(
                    [
                        ("BOX", (0, 0), (-1, -1), 1.2, colors.black),
                        ("INNERGRID", (0, 0), (-1, -1), 0.8, colors.black),
                        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                        ("LEFTPADDING", (0, 0), (-1, -1), 6),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ]
                )
            )
            story.append(header_table)

            table_data = [
                [
                    Paragraph("<b>S.No</b>", st["cell_bold_center"]),
                    Paragraph("<b>Participant Name</b>", st["cell_bold_center"]),
                    Paragraph("<b>Event Name</b>", st["cell_bold_center"]),
                    Paragraph("<b>Category</b>", st["cell_bold_center"]),
                ]
            ]

            if not rows:
                table_data.append(
                    [
                        Paragraph("—", st["cell_center"]),
                        Paragraph("All participants in this team are prize winners (listed in Winners List).", st["cell"]),
                        Paragraph("—", st["cell_center"]),
                        Paragraph("—", st["cell_center"]),
                    ]
                )
            else:
                for p_idx, r in enumerate(rows, start=1):
                    table_data.append(
                        [
                            Paragraph(str(p_idx), st["cell_center"]),
                            Paragraph(_esc(r["participant_name"]), st["cell"]),
                            Paragraph(_esc(r["event_name"]), st["cell"]),
                            Paragraph("Participation", st["cell_center"]),
                        ]
                    )

            t = Table(table_data, colWidths=[44, 198, 181.2, 100], repeatRows=1)
            t.setStyle(
                TableStyle(
                    [
                        ("BOX", (0, 0), (-1, -1), 1.2, colors.black),
                        ("INNERGRID", (0, 0), (-1, -1), 0.8, colors.black),
                        ("LINEBELOW", (0, 0), (-1, 0), 1.2, colors.black),
                        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                        ("LEFTPADDING", (0, 0), (-1, -1), 6),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ]
                )
            )
            story.append(t)

    doc.build(story)
    buffer.seek(0)
    return buffer


def generate_detailed_feedback_pdf(
    feedback_list,
    missing_feedback_teams=None,
    feedback_avg=None,
    general_feedback_list=None,
    general_avg=None,
    event_title="EYIS-2k'27",
):
    """
    Generates a single printable PDF report containing General Symposium Feedback,
    detailed Event-Wise Feedback submitted by teams, and a list of approved teams
    that have not yet submitted feedback.
    """
    ev_title = (event_title or "EYIS-2k'27").strip()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=32,
        bottomMargin=32,
        title=f"{ev_title} Detailed Team Feedback Report",
    )
    st = _bw_styles()
    story = []

    story.append(Paragraph("VIRUDHUNAGAR HINDU NADARS' SENTHIKUMARA NADAR COLLEGE", st["college"]))
    story.append(Paragraph("Department of Information Technology", st["dept"]))
    story.append(Paragraph(f"{_esc(ev_title)} — STATE LEVEL INTER-COLLEGIATE MEET | DETAILED TEAM FEEDBACK REPORT", st["sub"]))
    story.append(Spacer(1, 10))

    missing_list = missing_feedback_teams or []
    gen_list = general_feedback_list or []
    avg_text = f"{feedback_avg} / 5" if feedback_avg is not None else "N/A"
    gen_avg_text = f"{general_avg} / 5" if general_avg is not None else "N/A"
    summary_table = Table(
        [
            [
                Paragraph(f"<b>General Feedback:</b> {len(gen_list)} (Avg: {gen_avg_text})", st["meta"]),
                Paragraph(f"<b>Event Feedback:</b> {len(feedback_list)} (Avg: {avg_text})", st["meta"]),
                Paragraph(f"<b>Teams Pending:</b> {len(missing_list)}", st["meta"]),
            ]
        ],
        colWidths=[174.4, 174.4, 174.4],
    )
    summary_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 1.2, colors.black),
                ("INNERGRID", (0, 0), (-1, -1), 0.8, colors.black),
                ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(summary_table)
    story.append(Spacer(1, 12))

    # Section 1: General Symposium Feedback
    story.append(Paragraph("<b>1. General Symposium Feedback</b>", st["meta"]))
    story.append(Spacer(1, 4))

    gen_data = [
        [
            Paragraph("<b>Lot No.</b>", st["cell_bold_center"]),
            Paragraph("<b>College Name</b>", st["cell_bold_center"]),
            Paragraph("<b>Department Name</b>", st["cell_bold_center"]),
            Paragraph("<b>Rating</b>", st["cell_bold_center"]),
            Paragraph("<b>General Feedback</b>", st["cell_bold_center"]),
        ]
    ]
    if not gen_list:
        gen_data.append(
            [
                Paragraph("—", st["cell_center"]),
                Paragraph("No general feedback submitted by teams yet.", st["cell"]),
                Paragraph("", st["cell"]),
                Paragraph("", st["cell"]),
                Paragraph("", st["cell"]),
            ]
        )
    else:
        for gfb in gen_list:
            fb_text = (gfb.get("feedback_text") or "").strip() or "No written comment"
            gen_data.append(
                [
                    Paragraph(str(gfb.get("lot_number") or "—"), st["cell_bold_center"]),
                    Paragraph(_esc(gfb.get("college_name")), st["cell"]),
                    Paragraph(_esc(gfb.get("department_name")), st["cell"]),
                    Paragraph(f"{gfb.get('rating', 0)} / 5", st["cell_center"]),
                    Paragraph(_esc(fb_text), st["cell"]),
                ]
            )

    gen_table = Table(gen_data, colWidths=[50, 142, 113, 50, 168.2], repeatRows=1)
    gen_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 1.25, colors.black),
                ("INNERGRID", (0, 0), (-1, -1), 0.8, colors.black),
                ("LINEBELOW", (0, 0), (-1, 0), 1.25, colors.black),
                ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(gen_table)
    story.append(Spacer(1, 14))

    # Section 2: Event-Wise Feedback Details
    story.append(Paragraph("<b>2. Event-Wise Team Feedback Details</b>", st["meta"]))
    story.append(Spacer(1, 4))

    table_data = [
        [
            Paragraph("<b>Lot No.</b>", st["cell_bold_center"]),
            Paragraph("<b>College Name</b>", st["cell_bold_center"]),
            Paragraph("<b>Department Name</b>", st["cell_bold_center"]),
            Paragraph("<b>Event</b>", st["cell_bold_center"]),
            Paragraph("<b>Rating</b>", st["cell_bold_center"]),
            Paragraph("<b>Feedback</b>", st["cell_bold_center"]),
        ]
    ]

    if not feedback_list:
        table_data.append(
            [
                Paragraph("—", st["cell_center"]),
                Paragraph("No event feedback submitted by teams yet.", st["cell"]),
                Paragraph("", st["cell"]),
                Paragraph("", st["cell"]),
                Paragraph("", st["cell"]),
                Paragraph("", st["cell"]),
            ]
        )
    else:
        for fb in feedback_list:
            fb_text = (fb.get("feedback_text") or "").strip() or "No written comment"
            table_data.append(
                [
                    Paragraph(str(fb.get("lot_number") or "—"), st["cell_bold_center"]),
                    Paragraph(_esc(fb.get("college_name")), st["cell"]),
                    Paragraph(_esc(fb.get("department_name")), st["cell"]),
                    Paragraph(_esc(fb.get("event_name")), st["cell"]),
                    Paragraph(f"{fb.get('rating', 0)} / 5", st["cell_center"]),
                    Paragraph(_esc(fb_text), st["cell"]),
                ]
            )

    fb_table = Table(table_data, colWidths=[50, 124, 100, 76, 50, 123.2], repeatRows=1)
    fb_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 1.25, colors.black),
                ("INNERGRID", (0, 0), (-1, -1), 0.8, colors.black),
                ("LINEBELOW", (0, 0), (-1, 0), 1.25, colors.black),
                ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(fb_table)
    story.append(Spacer(1, 16))

    story.append(Paragraph("<b>3. Teams Yet to Submit Feedback</b>", st["meta"]))
    story.append(Spacer(1, 4))

    miss_data = [
        [
            Paragraph("<b>Lot No.</b>", st["cell_bold_center"]),
            Paragraph("<b>College Name</b>", st["cell_bold_center"]),
            Paragraph("<b>Department Name</b>", st["cell_bold_center"]),
            Paragraph("<b>Coordinator / Leader Email</b>", st["cell_bold_center"]),
        ]
    ]
    if not missing_list:
        miss_data.append(
            [
                Paragraph("—", st["cell_center"]),
                Paragraph("All approved teams have submitted feedback.", st["cell"]),
                Paragraph("", st["cell"]),
                Paragraph("", st["cell"]),
            ]
        )
    else:
        for t in missing_list:
            miss_data.append(
                [
                    Paragraph(str(t.get("lot_number") or "—"), st["cell_bold_center"]),
                    Paragraph(_esc(t.get("college_name")), st["cell"]),
                    Paragraph(_esc(t.get("department_name")), st["cell"]),
                    Paragraph(_esc(t.get("leader_email")), st["cell"]),
                ]
            )

    miss_table = Table(miss_data, colWidths=[50, 174, 144, 155.2], repeatRows=1)
    miss_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 1.25, colors.black),
                ("INNERGRID", (0, 0), (-1, -1), 0.8, colors.black),
                ("LINEBELOW", (0, 0), (-1, 0), 1.25, colors.black),
                ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(miss_table)

    doc.build(story)
    buffer.seek(0)
    return buffer


def generate_team_leader_summary_pdf(teams_summary, event_title="EYIS-2k'27"):
    """
    Generates a Landscape A4 Black & White PDF containing Team Leader Email, Lot No.,
    College, Department, Total Participants, Non-Merit Participations count,
    Payment Amount, and Date of Payment for all approved teams.
    """
    ev_title = (event_title or "EYIS-2k'27").strip()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=36,
        rightMargin=36,
        topMargin=32,
        bottomMargin=32,
        title=f"{ev_title} Team Leader & Payment Details",
    )
    st = _bw_styles()
    story = []

    story.append(Paragraph("VIRUDHUNAGAR HINDU NADARS' SENTHIKUMARA NADAR COLLEGE", st["college"]))
    story.append(Paragraph("Department Of Information Technology", st["dept"]))
    story.append(
        Paragraph(
            f"{_esc(ev_title)} — STATE LEVEL INTER-COLLEGIATE MEET | TEAM LEADER, PARTICIPATION &amp; PAYMENT DETAILS",
            st["sub"],
        )
    )
    story.append(Spacer(1, 10))

    rows = teams_summary or []
    total_teams = len(rows)
    total_pax = sum(int(t.get("total_participants") or 0) for t in rows)
    total_non_merit = sum(int(t.get("non_merit_participations") or 0) for t in rows)
    total_paid = sum(int(t.get("total_amount") or 0) for t in rows)

    summary_table = Table(
        [
            [
                Paragraph(f"<b>Total Approved Teams:</b> {total_teams}", st["meta"]),
                Paragraph(f"<b>Total Participants:</b> {total_pax}", st["meta"]),
                Paragraph(f"<b>Non-Merit Participations:</b> {total_non_merit}", st["meta"]),
                Paragraph(f"<b>Total Amount:</b> Rs. {total_paid}/-", st["meta"]),
            ]
        ],
        colWidths=[192.45, 192.45, 192.45, 192.45],
    )
    summary_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 1.2, colors.black),
                ("INNERGRID", (0, 0), (-1, -1), 0.8, colors.black),
                ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(summary_table)
    story.append(Spacer(1, 10))

    table_data = [
        [
            Paragraph("<b>Lot No.</b>", st["cell_bold_center"]),
            Paragraph("<b>Team Leader Email</b>", st["cell_bold_center"]),
            Paragraph("<b>College Name</b>", st["cell_bold_center"]),
            Paragraph("<b>Department</b>", st["cell_bold_center"]),
            Paragraph("<b>Total<br/>Participants</b>", st["cell_bold_center"]),
            Paragraph("<b>Participations<br/>(Non-Merit)</b>", st["cell_bold_center"]),
            Paragraph("<b>Payment<br/>Amount</b>", st["cell_bold_center"]),
            Paragraph("<b>Date of<br/>Payment</b>", st["cell_bold_center"]),
        ]
    ]

    if not rows:
        table_data.append(
            [
                Paragraph("—", st["cell_center"]),
                Paragraph("No approved teams registered yet.", st["cell"]),
                Paragraph("", st["cell"]),
                Paragraph("", st["cell"]),
                Paragraph("", st["cell_center"]),
                Paragraph("", st["cell_center"]),
                Paragraph("", st["cell_center"]),
                Paragraph("", st["cell_center"]),
            ]
        )
    else:
        for t in rows:
            lot_display = str(t.get("lot_number")) if t.get("lot_number") is not None else "—"
            pax_count = int(t.get("total_participants") or 0)
            non_merit_count = int(t.get("non_merit_participations") or 0)
            amt_val = int(t.get("total_amount") or 0)
            pay_date = (t.get("payment_date_display") or "").strip() or "—"
            table_data.append(
                [
                    Paragraph(lot_display, st["cell_bold_center"]),
                    Paragraph(_esc(t.get("leader_email")), st["cell"]),
                    Paragraph(_esc(t.get("college_name")), st["cell"]),
                    Paragraph(_esc(t.get("department_name")), st["cell"]),
                    Paragraph(str(pax_count), st["cell_center"]),
                    Paragraph(str(non_merit_count), st["cell_center"]),
                    Paragraph(f"Rs. {amt_val}/-", st["cell_center"]),
                    Paragraph(_esc(pay_date), st["cell_center"]),
                ]
            )
        table_data.append(
            [
                Paragraph("<b>Total</b>", st["cell_bold_center"]),
                Paragraph(f"<b>{total_teams} Team(s)</b>", st["cell"]),
                Paragraph("", st["cell"]),
                Paragraph("", st["cell"]),
                Paragraph(f"<b>{total_pax}</b>", st["cell_bold_center"]),
                Paragraph(f"<b>{total_non_merit}</b>", st["cell_bold_center"]),
                Paragraph(f"<b>Rs. {total_paid}/-</b>", st["cell_bold_center"]),
                Paragraph("—", st["cell_center"]),
            ]
        )

    # Landscape A4 available width: 841.89 - 72 = 769.89 pt
    col_widths = [48, 156, 170, 114, 68, 80, 66, 67.8]
    t_table = Table(table_data, colWidths=col_widths, repeatRows=1)
    t_styles = [
        ("BOX", (0, 0), (-1, -1), 1.25, colors.black),
        ("INNERGRID", (0, 0), (-1, -1), 0.8, colors.black),
        ("LINEBELOW", (0, 0), (-1, 0), 1.25, colors.black),
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]
    if rows:
        t_styles.append(("LINEABOVE", (0, -1), (-1, -1), 1.25, colors.black))
    t_table.setStyle(TableStyle(t_styles))
    story.append(t_table)

    doc.build(story)
    buffer.seek(0)
    return buffer


def filter_certificate_registrations(registrations, winners_only=False, participation_only=False):
    """
    Returns registration rows for certificate generation:
    - When winners_only=True, returns only registrations with winner_rank in (1, 2, 3).
    - When participation_only=True, returns only non-winning registrations (winner_rank not in (1, 2, 3)).
    - Otherwise returns all registrations (Merit for winners, Participation for others).
    """
    if winners_only:
        return [r for r in registrations if r.get("winner_rank") in (1, 2, 3)]
    if participation_only:
        return [r for r in registrations if r.get("winner_rank") not in (1, 2, 3)]
    return list(registrations)


_CERT_IMAGE_CACHE = {}
_CERT_IMAGE_CACHE_LOCK = threading.Lock()
_FONT_INIT_LOCK = threading.Lock()
_CUSTOM_FONTS_INITIALIZED = False
_FONT_SET_CACHE = None


def _get_certificate_font_set():
    """Registers bundled Caladea & Carlito TTF fonts once for crisp OS-independent PDFs."""
    global _CUSTOM_FONTS_INITIALIZED, _FONT_SET_CACHE
    if _CUSTOM_FONTS_INITIALIZED and _FONT_SET_CACHE is not None:
        return _FONT_SET_CACHE

    with _FONT_INIT_LOCK:
        if _CUSTOM_FONTS_INITIALIZED and _FONT_SET_CACHE is not None:
            return _FONT_SET_CACHE
        return _init_certificate_font_set_unlocked()


def _init_certificate_font_set_unlocked():
    global _CUSTOM_FONTS_INITIALIZED, _FONT_SET_CACHE

    fonts_dir = os.path.join(os.path.dirname(__file__), "static", "fonts")
    font_files = {
        "Caladea": "Caladea-Regular.ttf",
        "Caladea-Bold": "Caladea-Bold.ttf",
        "Caladea-Italic": "Caladea-Italic.ttf",
        "Caladea-BoldItalic": "Caladea-BoldItalic.ttf",
        "Carlito": "Carlito-Regular.ttf",
        "Carlito-Bold": "Carlito-Bold.ttf",
    }
    loaded = {}
    for fname, ttf_name in font_files.items():
        ttf_path = os.path.join(fonts_dir, ttf_name)
        if os.path.exists(ttf_path):
            try:
                pdfmetrics.registerFont(TTFont(fname, ttf_path))
                loaded[fname] = True
            except Exception:
                loaded[fname] = False
        else:
            loaded[fname] = False

    if all(loaded.get(k) for k in ("Caladea", "Caladea-Bold", "Caladea-Italic", "Caladea-BoldItalic")):
        try:
            registerFontFamily(
                "Caladea",
                normal="Caladea",
                bold="Caladea-Bold",
                italic="Caladea-Italic",
                boldItalic="Caladea-BoldItalic",
            )
        except Exception:
            pass
        serif_set = {
            "serif": "Caladea",
            "serif_bold": "Caladea-Bold",
            "serif_italic": "Caladea-Italic",
            "serif_bolditalic": "Caladea-BoldItalic",
        }
    else:
        serif_set = {
            "serif": "Times-Roman",
            "serif_bold": "Times-Bold",
            "serif_italic": "Times-Italic",
            "serif_bolditalic": "Times-BoldItalic",
        }

    if loaded.get("Carlito") and loaded.get("Carlito-Bold"):
        sans_set = {
            "sans": "Carlito",
            "sans_bold": "Carlito-Bold",
        }
    else:
        sans_set = {
            "sans": "Helvetica",
            "sans_bold": "Helvetica-Bold",
        }

    _FONT_SET_CACHE = {**serif_set, **sans_set}
    _CUSTOM_FONTS_INITIALIZED = True
    return _FONT_SET_CACHE


def _get_cached_cert_image(path, max_dim=360, preserve_alpha=False, bg_color=(255, 255, 255), jpeg_quality=88):
    """
    Downscales certificate/receipt PNGs (cached thread-safely in-memory).
    When preserve_alpha=True, keeps RGBA PNG bytes.
    Otherwise composites onto bg_color and saves compact RGB JPEG bytes so ReportLab
    embeds DCTDecode directly without slow per-PDF RGBA/SMask zlib re-encoding.
    """
    if not path or not os.path.exists(path):
        return None
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = 0
    bg_tuple = tuple(int(c) for c in bg_color[:3]) if bg_color else (255, 255, 255)
    key = (path, max_dim, mtime, bool(preserve_alpha), None if preserve_alpha else bg_tuple, int(jpeg_quality))
    with _CERT_IMAGE_CACHE_LOCK:
        cached_bytes = _CERT_IMAGE_CACHE.get(key)
    if cached_bytes is None:
        with PILImage.open(path) as im:
            im = im.convert("RGBA")
            w, h = im.size
            scale = min(1.0, float(max_dim) / float(max(w, h)))
            if scale < 1.0:
                im = im.resize((max(1, int(round(w * scale))), max(1, int(round(h * scale)))), PILImage.Resampling.LANCZOS)
            out = io.BytesIO()
            if preserve_alpha:
                im.save(out, format="PNG", optimize=True)
            else:
                bg = PILImage.new("RGB", im.size, bg_tuple)
                bg.paste(im, mask=im.split()[3])
                bg.save(out, format="JPEG", quality=int(jpeg_quality), optimize=True)
            cached_bytes = out.getvalue()
        with _CERT_IMAGE_CACHE_LOCK:
            _CERT_IMAGE_CACHE[key] = cached_bytes
    return ImageReader(io.BytesIO(cached_bytes))


def _resolve_college_logo_path(logo_path):
    """Returns the uploaded 80-years college emblem asset when present, falling back to logo_path."""
    img_dir = os.path.dirname(logo_path) if logo_path else os.path.join(os.path.dirname(__file__), "static", "images")
    cert_80_file = os.path.join(img_dir, "cert_logo_80.png")
    if os.path.exists(cert_80_file):
        return cert_80_file
    if logo_path and os.path.exists(logo_path):
        return logo_path
    return os.path.join(img_dir, "college_logo.png")


def _wrap_rich_runs(c, runs, max_w, font_size=19.5, word_space_extra=-0.40, base_font="Caladea-Italic"):
    """Tokenizes styled runs [(text, font_name, hex_color[, is_sup]), ...] and wraps them into max_w."""
    base_space_w = max(1.8, c.stringWidth(" ", base_font, font_size) + word_space_extra)

    tokens = []
    cur_token = []

    def flush_token():
        nonlocal cur_token
        if cur_token:
            tokens.append(cur_token)
            cur_token = []

    for run in runs:
        text, font_name, hex_col = run[0], run[1], run[2]
        is_sup = bool(run[3]) if len(run) > 3 else False
        col_obj = colors.HexColor(hex_col)
        parts = text.split(" ")
        for p_idx, part in enumerate(parts):
            if part:
                display_part = part.replace("\u00a0", " ")
                cur_token.append((display_part, font_name, col_obj, is_sup))
            if p_idx < len(parts) - 1:
                flush_token()
    flush_token()

    sup_size = font_size * 0.60

    def token_width(tok):
        total = 0.0
        for txt, fn, _, is_sup in tok:
            fs = sup_size if is_sup else font_size
            nbsp_cnt = txt.count(" ")
            total += c.stringWidth(txt, fn, fs) + nbsp_cnt * (word_space_extra * 0.75)
        return total

    lines = []
    cur_line = []
    cur_w = 0.0
    for tok in tokens:
        tw = token_width(tok)
        added = tw if not cur_line else (base_space_w + tw)
        if cur_line and cur_w + added > max_w:
            lines.append((cur_line, cur_w))
            cur_line = [tok]
            cur_w = tw
        else:
            cur_line.append(tok)
            cur_w += added
    if cur_line:
        lines.append((cur_line, cur_w))
    return lines, base_space_w


def _draw_rich_lines(
    c,
    cx,
    area_top,
    area_bottom,
    lines,
    base_space_w,
    font_size=19.5,
    leading=30.5,
    word_space_extra=-0.40,
):
    """Draws wrapped rich-text lines centered around cx and vertically centered in [area_bottom, area_top]."""
    sup_size = font_size * 0.60
    sup_raise = font_size * 0.36
    num_lines = len(lines)
    total_h = font_size + max(0, num_lines - 1) * leading
    avail_h = area_top - area_bottom
    first_baseline_y = area_bottom + (avail_h + total_h) / 2.0 - font_size * 0.85

    for line_idx, (line_tokens, line_w) in enumerate(lines):
        baseline_y = first_baseline_y - line_idx * leading
        x = cx - line_w / 2.0
        for t_idx, tok in enumerate(line_tokens):
            if t_idx > 0:
                x += base_space_w
            for txt, fn, col_obj, is_sup in tok:
                fs = sup_size if is_sup else font_size
                y_pos = baseline_y + (sup_raise if is_sup else 0.0)
                c.setFillColor(col_obj)
                c.setFont(fn, fs)
                if " " in txt:
                    sub_words = txt.split(" ")
                    sub_gap = c.stringWidth(" ", fn, fs) + word_space_extra * 0.75
                    for sw_idx, sw in enumerate(sub_words):
                        if sw_idx > 0:
                            x += sub_gap
                        if sw:
                            c.drawString(x, y_pos, sw)
                            x += c.stringWidth(sw, fn, fs)
                else:
                    c.drawString(x, y_pos, txt)
                    x += c.stringWidth(txt, fn, fs)


def _draw_centered_rich_body(
    c,
    cx,
    area_top,
    area_bottom,
    max_w,
    runs,
    font_size=19.5,
    leading=30.5,
    word_space_extra=-0.40,
    base_font="Caladea-Italic",
):
    """Wraps styled runs into max_w and draws them centered around cx."""
    lines, base_space_w = _wrap_rich_runs(
        c, runs, max_w, font_size=font_size, word_space_extra=word_space_extra, base_font=base_font
    )
    _draw_rich_lines(
        c,
        cx,
        area_top,
        area_bottom,
        lines,
        base_space_w,
        font_size=font_size,
        leading=leading,
        word_space_extra=word_space_extra,
    )


def _draw_condensed_centered_text(c, cx, y, text, font_name, font_size, horiz_scale=88, fill_color=colors.black):
    """Draw horizontally condensed centered text using a PDFTextObject (OS-independent)."""
    c.saveState()
    text_width = c.stringWidth(text, font_name, font_size) * (horiz_scale / 100.0)
    tx = c.beginText(cx - text_width / 2.0, y)
    tx.setFont(font_name, font_size)
    tx.setHorizScale(horiz_scale)
    tx.setFillColor(fill_color)
    tx.textOut(text)
    c.drawText(tx)
    c.restoreState()


def _draw_arched_certificate_title(c, cx, cy, text, font_name, font_size, radius=360.0, fill_color=colors.HexColor("#1E2B58")):
    """Draw a gently concave-upward arched 'Certificate' title matching the template."""
    import math

    char_widths = [c.stringWidth(ch, font_name, font_size) for ch in text]
    extra_gap = 0.0
    total_arc_len = sum(char_widths) + extra_gap * max(0, len(text) - 1)
    total_angle = total_arc_len / radius

    c.saveState()
    c.setFillColor(fill_color)
    c.setFont(font_name, font_size)

    # Center of the arc sits above (cx, cy) so ends curve slightly upward
    arc_center_y = cy + radius
    angle_cursor = -total_angle / 2.0

    for idx, ch in enumerate(text):
        cw = char_widths[idx]
        step_len = cw + (extra_gap if idx < len(text) - 1 else 0.0)
        mid_angle = angle_cursor + (cw / 2.0) / radius

        px = cx + radius * math.sin(mid_angle)
        py = arc_center_y - radius * math.cos(mid_angle)

        c.saveState()
        c.translate(px, py)
        c.rotate(math.degrees(mid_angle))
        c.drawCentredString(0, 0, ch)
        c.restoreState()

        angle_cursor += step_len / radius

    c.restoreState()


def _draw_certificate_border(c, width, height):
    """Draw the red, cobalt-blue, and light-grey geometric certificate border with double inner frame."""
    band = 20.0
    corner_span = 72.0
    side_red_outer = 96.0
    side_red_inner = 128.0

    blue_col = colors.HexColor("#10558E")
    red_col = colors.HexColor("#E02424")
    grey_col = colors.HexColor("#CACCCF")
    inner_red = colors.HexColor("#B9252B")

    # Top and bottom center blue bands
    c.setFillColor(blue_col)
    c.rect(corner_span, height - band, width - 2 * corner_span, band, fill=1, stroke=0)
    c.rect(corner_span, 0, width - 2 * corner_span, band, fill=1, stroke=0)

    # Left and right middle grey bands (underneath angled red corner caps)
    c.setFillColor(grey_col)
    c.rect(0, band, band, height - 2 * band, fill=1, stroke=0)
    c.rect(width - band, band, band, height - 2 * band, fill=1, stroke=0)

    # Four red corner brackets with diagonal bevel into the grey side strips
    c.setFillColor(red_col)
    corners = [
        # Top-left
        [(0, height), (corner_span, height), (corner_span, height - band), (band, height - band), (band, height - side_red_inner), (0, height - side_red_outer)],
        # Top-right
        [(width, height), (width - corner_span, height), (width - corner_span, height - band), (width - band, height - band), (width - band, height - side_red_inner), (width, height - side_red_outer)],
        # Bottom-left
        [(0, 0), (corner_span, 0), (corner_span, band), (band, band), (band, side_red_inner), (0, side_red_outer)],
        # Bottom-right
        [(width, 0), (width - corner_span, 0), (width - corner_span, band), (width - band, band), (width - band, side_red_inner), (width, side_red_outer)],
    ]
    for pts in corners:
        p = c.beginPath()
        p.moveTo(pts[0][0], pts[0][1])
        for px, py in pts[1:]:
            p.lineTo(px, py)
        p.close()
        c.drawPath(p, fill=1, stroke=0)

    # White inner surface
    c.setFillColor(colors.white)
    c.rect(band, band, width - 2 * band, height - 2 * band, fill=1, stroke=0)

    # Outer thin red line + inner thick cobalt-blue frame
    c.setStrokeColor(inner_red)
    c.setLineWidth(1.2)
    c.rect(band + 1.5, band + 1.5, width - 2 * (band + 1.5), height - 2 * (band + 1.5), fill=0, stroke=1)

    c.setStrokeColor(blue_col)
    c.setLineWidth(2.6)
    c.rect(band + 8.5, band + 8.5, width - 2 * (band + 8.5), height - 2 * (band + 8.5), fill=0, stroke=1)


def _format_certificate_name(name):
    """Formats participant name in certificate Title Case (first letter of each word/initial capitalized)."""
    cleaned = " ".join(str(name or "").split())
    if not cleaned:
        return ""
    return re.sub(r"[A-Za-z]+", lambda m: m.group(0)[0].upper() + m.group(0)[1:].lower(), cleaned)


def enhance_signature_image(raw_bytes, target_width=1100):
    """
    Converts an uploaded signature photo/scan into a crisp, high-resolution,
    transparent-background RGBA PNG without altering any signature strokes.
    Returns (BytesIO, width, height).
    """
    im = ImageOps.exif_transpose(PILImage.open(io.BytesIO(raw_bytes))).convert("RGBA")
    w, h = im.size
    if w < 10 or h < 10:
        raise ValueError("Uploaded signature image is too small.")

    r_ch, g_ch, b_ch, a_ch = im.split()
    a_min, a_max = a_ch.getextrema()
    # Check if uploaded PNG already has transparent background
    has_existing_alpha = a_min < 200 and a_max > 180

    if has_existing_alpha:
        bbox = a_ch.point(lambda p: 255 if p > 20 else 0).getbbox()
        if bbox:
            im = im.crop(bbox)
        cw, ch = im.size
        if cw < target_width:
            scale = min(4.0, float(target_width) / float(cw))
            im = im.resize(
                (max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))),
                PILImage.Resampling.LANCZOS,
            )
        r_ch, g_ch, b_ch, a_ch = im.split()
        a_ch = a_ch.filter(ImageFilter.UnsharpMask(radius=0.9, percent=65, threshold=2))
        rgb = PILImage.merge("RGB", (r_ch, g_ch, b_ch))
        rgb = ImageEnhance.Contrast(rgb).enhance(1.12)
        im = PILImage.merge("RGBA", (*rgb.split(), a_ch))
    else:
        # Upscale low-resolution scans/photos first with Lanczos so edges remain smooth
        if w < target_width:
            scale = min(4.0, float(target_width) / float(w))
            im = im.resize(
                (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
                PILImage.Resampling.LANCZOS,
            )
        rgb = im.convert("RGB")
        gray = rgb.convert("L")
        uw, uh = gray.size

        # Local paper illumination estimate handles uneven lighting/shadows without cutting strokes
        blur_radius = max(28, min(uw, uh) // 4)
        local_bg = gray.filter(ImageFilter.BoxBlur(blur_radius))
        diff = ImageChops.subtract(local_bg, gray)

        # Smooth anti-aliased alpha ramp: remove paper grain/JPEG noise while keeping thin strokes intact
        low_cut, high_cut = 14, 44
        span = float(high_cut - low_cut)
        lut = [
            0 if v <= low_cut else (255 if v >= high_cut else int(round(255.0 * (v - low_cut) / span)))
            for v in range(256)
        ]
        alpha = diff.point(lut)

        # Crop tight around detected ink
        bbox = alpha.point(lambda p: 255 if p > 18 else 0).getbbox()
        if not bbox:
            raise ValueError("Could not detect signature ink in the uploaded image. Please upload a clearer signature.")
        rgb = rgb.crop(bbox)
        alpha = alpha.crop(bbox)

        # Gently deepen faint ink and sharpen edges without altering ink color or geometry
        rgb = ImageEnhance.Contrast(rgb).enhance(1.22)
        rgb = ImageEnhance.Brightness(rgb).enhance(0.92)
        alpha = alpha.filter(ImageFilter.UnsharpMask(radius=0.9, percent=70, threshold=2))
        im = PILImage.merge("RGBA", (*rgb.split(), alpha))

    # Add comfortable transparent margin around the signature
    pad = 16
    fw, fh = im.size
    padded = PILImage.new("RGBA", (fw + 2 * pad, fh + 2 * pad), (0, 0, 0, 0))
    padded.paste(im, (pad, pad), im)

    out = io.BytesIO()
    padded.save(out, format="PNG", optimize=True)
    out.seek(0)
    return out, padded.width, padded.height


def _draw_signature_image(c, sig_path, center_x, bottom_y, max_w=136.0, max_h=40.0):
    """Draws an uploaded signature centered above a signature label/line on a pure-white background."""
    if not sig_path or not os.path.exists(sig_path):
        return False
    reader = _get_cached_cert_image(sig_path, max_dim=400, preserve_alpha=False, bg_color=(255, 255, 255), jpeg_quality=88)
    if reader is None:
        return False
    try:
        iw, ih = reader.getSize()
        if iw <= 0 or ih <= 0:
            return False
        scale = min(max_w / float(iw), max_h / float(ih))
        dw = float(iw) * scale
        dh = float(ih) * scale
        c.drawImage(
            reader,
            center_x - dw / 2.0,
            bottom_y,
            width=dw,
            height=dh,
            preserveAspectRatio=True,
        )
        return True
    except Exception:
        return False


def generate_certificate_pdf(
    participant_name,
    college_name,
    department_name,
    event_name,
    winner_rank=None,
    event_date="7th January, 2027",
    logo_path=None,
    event_title="EYIS-2k'27",
    hod_sig_path=None,
    principal_sig_path=None,
):
    """
    Generates a high-resolution Landscape A4 certificate PDF with colored royal-navy header,
    top-left college logo + Estd: 1947, top-right department logo medallion, enlarged EYIS title,
    upgraded serif/sans fonts, crimson participant name, tighter word spacing, and non-breaking college name.
    """
    ev_title = (event_title or "EYIS-2k'27").strip()
    display_participant_name = _format_certificate_name(participant_name)
    fonts = _get_certificate_font_set()
    f_serif = fonts["serif"]
    f_serif_b = fonts["serif_bold"]
    f_serif_i = fonts["serif_italic"]
    f_serif_bi = fonts["serif_bolditalic"]
    f_sans = fonts["sans"]
    f_sans_b = fonts["sans_bold"]

    buffer = io.BytesIO()
    width, height = landscape(A4)  # 841.89 x 595.27 pt
    c = canvas.Canvas(buffer, pagesize=landscape(A4))
    c.setTitle(f"{ev_title} Certificate - {display_participant_name}")

    _draw_certificate_border(c, width, height)

    # Resolve image directory (uploaded 80-years emblem at top-left; dept logo at top-right corner)
    img_dir = os.path.dirname(logo_path) if logo_path else os.path.join(os.path.dirname(__file__), "static", "images")
    college_logo_file = _resolve_college_logo_path(logo_path)
    it_logo_file = os.path.join(img_dir, "it_dept_logo.png")
    wm_file = os.path.join(img_dir, "cert_eyis_watermark.png")

    # Inner frame bounds inside _draw_certificate_border
    inner_left = 29.8
    inner_right = width - 29.8
    inner_top = height - 29.8
    inner_w = inner_right - inner_left
    cx = width / 2.0

    # Colored Header Portion (Royal Navy banner with gold bottom accent bar)
    header_bottom = height - 156.0
    header_h = inner_top - header_bottom
    c.saveState()
    c.setFillColor(colors.HexColor("#0E3B6E"))
    c.rect(inner_left, header_bottom, inner_w, header_h, fill=1, stroke=0)
    # Subtle top accent bar & crisp gold bottom divider
    c.setFillColor(colors.HexColor("#144D8C"))
    c.rect(inner_left, inner_top - 6.0, inner_w, 6.0, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#D4A017"))
    c.rect(inner_left, header_bottom - 2.6, inner_w, 2.6, fill=1, stroke=0)
    c.restoreState()

    # Uploaded 80-Years College Logo placed directly at top-left on #0E3B6E header + close Estd: 1947
    col_cx = inner_left + 58.0
    college_img_reader = _get_cached_cert_image(
        college_logo_file, max_dim=260, preserve_alpha=False, bg_color=(14, 59, 110), jpeg_quality=88
    )
    if college_img_reader is not None:
        try:
            iw, ih = college_img_reader.getSize()
            scale = min(88.0 / float(iw), 84.0 / float(ih)) if iw > 0 and ih > 0 else 1.0
            dw = float(iw) * scale
            dh = float(ih) * scale
            logo_bottom_y = header_bottom + 23.0
            c.drawImage(
                college_img_reader,
                col_cx - dw / 2.0,
                logo_bottom_y,
                width=dw,
                height=dh,
                preserveAspectRatio=True,
            )
            c.setFillColor(colors.HexColor("#FDE68A"))
            c.setFont(f_sans_b, 9.5)
            c.drawCentredString(col_cx, logo_bottom_y - 10.0, "Estd: 1947")
        except Exception:
            pass

    # Department Logo placed cleanly inside a white+gold circular medallion at top-right corner
    dept_cx = inner_right - 56.0
    dept_cy = header_bottom + header_h / 2.0
    dept_r = 41.0
    c.saveState()
    c.setFillColor(colors.white)
    c.circle(dept_cx, dept_cy, dept_r, fill=1, stroke=0)
    it_img_reader = _get_cached_cert_image(
        it_logo_file, max_dim=220, preserve_alpha=False, bg_color=(255, 255, 255), jpeg_quality=88
    )
    if it_img_reader is not None:
        try:
            clip_p = c.beginPath()
            clip_p.circle(dept_cx, dept_cy, dept_r - 1.2)
            c.clipPath(clip_p, stroke=0, fill=0)
            logo_box = 74.0
            c.drawImage(
                it_img_reader,
                dept_cx - logo_box / 2.0,
                dept_cy - logo_box / 2.0,
                width=logo_box,
                height=logo_box,
                preserveAspectRatio=True,
            )
        except Exception:
            pass
    c.restoreState()

    c.saveState()
    c.setStrokeColor(colors.HexColor("#D4A017"))
    c.setLineWidth(2.0)
    c.circle(dept_cx, dept_cy, dept_r, fill=0, stroke=1)
    c.restoreState()

    # Latest Header Details (centered cleanly between top-left & top-right logos; college name kept on a single line)
    styles = getSampleStyleSheet()
    college_hdr_text = "Virudhunagar Hindu Nadars\u2019 Senthikumara Nadar College"
    hdr_font_size = 21.5
    max_hdr_w = 560.0
    raw_hdr_w = c.stringWidth(college_hdr_text, f_sans_b, hdr_font_size)
    hdr_hscale = min(92.0, (max_hdr_w / raw_hdr_w) * 100.0) if raw_hdr_w > max_hdr_w else 92.0
    _draw_condensed_centered_text(
        c,
        cx,
        height - 62.0,
        college_hdr_text,
        f_sans_b,
        hdr_font_size,
        horiz_scale=hdr_hscale,
        fill_color=colors.white,
    )

    c.setFillColor(colors.HexColor("#E2EEFA"))
    c.setFont(f_serif, 11.8)
    c.drawCentredString(
        cx,
        height - 81.0,
        "(A Govt. Aided Autonomous Institution, Affiliated to Madurai Kamaraj University)",
    )

    naac_style = ParagraphStyle(
        "CertNaacLine",
        parent=styles["Normal"],
        fontName=f_serif,
        fontSize=11.8,
        leading=14,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#E2EEFA"),
    )
    naac_para = Paragraph(
        "(Accredited with \u2018A+\u2019 Grade (5<sup>th</sup> Cycle) by NAAC)",
        naac_style,
    )
    _, naac_h = naac_para.wrap(520, 30)
    naac_para.drawOn(c, cx - 260, height - 99.0 - (naac_h - 11.8))

    c.setFillColor(colors.HexColor("#FDE68A"))
    c.setFont(f_serif_b, 12.2)
    c.drawCentredString(cx, height - 117.0, "VIRUDHUNAGAR - 626 001, Tamil Nadu, India.")

    c.setFillColor(colors.white)
    c.setFont(f_sans_b, 19.5)
    c.drawCentredString(cx, height - 144.0, "Department of Information Technology")

    # Enlarged Centered EYIS Title Pill (Department logo removed from left side)
    pill_title = ev_title.replace("'", "\u2019")
    pill_font_size = 35.0
    while pill_font_size > 17.0 and c.stringWidth(pill_title, f_serif_bi, pill_font_size) > 310.0:
        pill_font_size -= 0.5
    pill_w = max(288.0, c.stringWidth(pill_title, f_serif_bi, pill_font_size) + 78.0)
    pill_h = 48.0
    pill_x = cx - pill_w / 2.0
    pill_y = height - 218.0

    # Crimson pill with gold rim & crisp large white EYIS title
    c.saveState()
    c.setFillColor(colors.HexColor("#D91B42"))
    c.setStrokeColor(colors.HexColor("#D4A017"))
    c.setLineWidth(1.2)
    c.roundRect(pill_x, pill_y, pill_w, pill_h, 21, fill=1, stroke=1)
    c.restoreState()

    c.setFillColor(colors.white)
    c.setFont(f_serif_bi, pill_font_size)
    c.drawCentredString(cx, pill_y + (pill_h - pill_font_size * 0.68) / 2.0, pill_title)

    # Arched navy 'Certificate' heading below the pill in upgraded serif font
    _draw_arched_certificate_title(
        c,
        cx,
        pill_y - 31.0,
        "Certificate",
        f_serif_bi,
        30.0,
        radius=380.0,
        fill_color=colors.HexColor("#1E2B58"),
    )

    # Low-opacity EYIS ribbon watermark centered behind body text
    wm_reader = _get_cached_cert_image(wm_file, max_dim=440, preserve_alpha=False, bg_color=(255, 255, 255), jpeg_quality=84)
    if wm_reader is not None:
        try:
            wm_w = 300.0
            wm_h = 164.0
            c.drawImage(
                wm_reader,
                cx - wm_w / 2.0,
                148,
                width=wm_w,
                height=wm_h,
                preserveAspectRatio=True,
            )
        except Exception:
            pass

    # Certificate Body Paragraph (larger font, tighter word spacing, crimson red name, non-breaking college name)
    rank_labels = {1: "First", 2: "Second", 3: "Third"}
    is_winner = winner_rank in rank_labels
    display_date = (event_date or "").strip() or "7th January, 2027"
    display_date_nbsp = display_date.replace(" ", "\u00a0")

    navy_col = "#162447"
    blue_col = "#0B4C8C"
    crimson_name_col = "#C41E24"

    max_w = width - 2 * 52.0
    word_space_extra = -0.40

    college_display = " ".join(str(college_name or "").split())
    dept_display = " ".join(str(department_name or "").split())
    event_display = " ".join(str(event_name or "").split())
    host_college_nbsp = "V.H.N\u00a0Senthikumara\u00a0Nadar\u00a0College(Autonomous),"

    body_runs = [
        ("This is to certify that Mr./Ms.\u00a0", f_serif_i, navy_col),
        (display_participant_name, f_serif_b, crimson_name_col),
        (" of ", f_serif_i, navy_col),
        (f"{dept_display}, ", f_serif_b, navy_col),
        (college_display, f_serif_b, navy_col),
    ]
    if is_winner:
        prize_word = rank_labels[winner_rank]
        body_runs.extend(
            [
                (" has participated and won ", f_serif_i, navy_col),
                (f"{prize_word}\u00a0prize", f_serif_b, crimson_name_col),
                (" in ", f_serif_i, navy_col),
                (event_display, f_serif_b, blue_col),
            ]
        )
    else:
        body_runs.extend(
            [
                (" has participated in ", f_serif_i, navy_col),
                (event_display, f_serif_b, blue_col),
            ]
        )

    body_runs.append(
        (
            f" competition conducted by the Department of Information Technology, {host_college_nbsp} Virudhunagar",
            f_serif_i,
            navy_col,
        )
    )

    date_parts = []
    pos = 0
    for m in re.finditer(r"(\d+)(st|nd|rd|th)\b", display_date_nbsp, re.IGNORECASE):
        if m.start() > pos:
            date_parts.append((display_date_nbsp[pos:m.start()], f_serif_b, navy_col))
        date_parts.append((m.group(1), f_serif_b, navy_col))
        date_parts.append((m.group(2), f_serif_b, navy_col, True))
        pos = m.end()
    if pos < len(display_date_nbsp):
        date_parts.append((display_date_nbsp[pos:], f_serif_b, navy_col))

    date_line_runs = [
        ("on ", f_serif_i, navy_col),
        *date_parts,
        (".", f_serif_i, navy_col),
    ]

    # Fit the main statement cleanly into at most 3 wide lines spanning the page, with the date centered on the 4th line
    body_font_size = 12.5
    body_lines = []
    base_space_w = 0.0
    fs = 18.5
    while fs >= 12.5:
        wrapped_lines, sw = _wrap_rich_runs(
            c, body_runs, max_w, font_size=fs, word_space_extra=word_space_extra, base_font=f_serif_i
        )
        body_font_size = fs
        body_lines = wrapped_lines
        base_space_w = sw
        if len(wrapped_lines) <= 3:
            break
        fs -= 0.25

    date_lines, _ = _wrap_rich_runs(
        c, date_line_runs, max_w, font_size=body_font_size, word_space_extra=word_space_extra, base_font=f_serif_i
    )
    all_lines = body_lines + date_lines
    body_leading = max(24.0, body_font_size * 1.68)

    body_area_top = pill_y - 46.0
    body_area_bottom = 122.0
    _draw_rich_lines(
        c,
        cx=cx,
        area_top=body_area_top,
        area_bottom=body_area_bottom,
        lines=all_lines,
        base_space_w=base_space_w,
        font_size=body_font_size,
        leading=body_leading,
        word_space_extra=word_space_extra,
    )

    # Two Signatures Only: Head of the Department (left) and Principal (right)
    sig_y = 54.0
    col_xs = [width * 0.27, width * 0.73]
    sig_entries = [
        ("Mr. Z. Ramya Sushil", "Head of the Department", hod_sig_path),
        ("Dr. A. Sarathi", "Principal", principal_sig_path),
    ]
    for x, (person_name, role_title, sig_img_path) in zip(col_xs, sig_entries):
        _draw_signature_image(c, sig_img_path, x, sig_y + 28.0, max_w=138.0, max_h=40.0)
        c.setFillColor(colors.HexColor("#C2185B"))
        c.setFont(f_sans_b, 13.0)
        c.drawCentredString(x, sig_y + 15.0, person_name)
        c.setFillColor(colors.HexColor("#162447"))
        c.setFont(f_sans, 12.0)
        c.drawCentredString(x, sig_y - 2.0, role_title)

    c.showPage()
    c.save()
    buffer.seek(0)
    return buffer


def _number_to_words_indian(n):
    """Converts a non-negative integer into English words (Indian numbering system)."""
    try:
        num = int(n)
    except (TypeError, ValueError):
        return "Zero"
    if num <= 0:
        return "Zero"

    ones = [
        "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
        "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
        "Seventeen", "Eighteen", "Nineteen",
    ]
    tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]

    def two_digits(x):
        if x < 20:
            return ones[x]
        return (tens[x // 10] + (" " + ones[x % 10] if x % 10 else "")).strip()

    def three_digits(x):
        parts = []
        if x >= 100:
            parts.append(f"{ones[x // 100]} Hundred")
            x %= 100
        if x > 0:
            parts.append(two_digits(x))
        return " ".join(parts)

    parts = []
    crore = num // 10000000
    num %= 10000000
    lakh = num // 100000
    num %= 100000
    thousand = num // 1000
    num %= 1000

    if crore:
        parts.append(f"{three_digits(crore)} Crore")
    if lakh:
        parts.append(f"{two_digits(lakh)} Lakh")
    if thousand:
        parts.append(f"{two_digits(thousand)} Thousand")
    if num:
        parts.append(three_digits(num))
    return " ".join(parts).strip()


def generate_payment_receipt_pdf(
    team,
    receipt_date="07.01.2027",
    event_title="EYIS-2k'27",
    logo_path=None,
    hod_sig_path=None,
):
    """
    Generates a modern, colorized, pure-white-background Official Payment Receipt PDF (Landscape A5)
    for the team's registration fee using the latest VHNSN College & IT Department header,
    editable receipt date (default 07.01.2027), received amount, and blank signature line.
    """
    ev_title = (event_title or "EYIS-2k'27").strip()
    date_display = (receipt_date or "").strip() or "07.01.2027"
    fonts = _get_certificate_font_set()
    f_serif = fonts["serif"]
    f_serif_b = fonts["serif_bold"]
    f_sans = fonts["sans"]
    f_sans_b = fonts["sans_bold"]

    lot_no = team.get("lot_number")
    team_id = team.get("id")
    receipt_no = f"EYIS27-{lot_no}" if lot_no is not None else f"EYIS27-T{team_id or '00'}"
    college_name = " ".join(str(team.get("college_name") or "").split()) or "—"
    department_name = " ".join(str(team.get("department_name") or "").split()) or "—"
    try:
        amount_val = int(round(float(team.get("total_amount") or 0)))
    except (TypeError, ValueError):
        amount_val = 0
    amount_words = _number_to_words_indian(amount_val)

    buffer = io.BytesIO()
    width, height = landscape(A5)  # 595.28 x 419.53 pt
    c = canvas.Canvas(buffer, pagesize=landscape(A5))
    c.setTitle(f"{ev_title} Payment Receipt - {receipt_no}")

    # Pure white background
    c.setFillColor(colors.white)
    c.rect(0, 0, width, height, fill=1, stroke=0)

    # Outer modern colorized double border
    margin = 16.0
    c.setStrokeColor(colors.HexColor("#0F4C81"))
    c.setLineWidth(2.2)
    c.roundRect(margin, margin, width - 2 * margin, height - 2 * margin, 10, fill=0, stroke=1)

    c.setStrokeColor(colors.HexColor("#C42026"))
    c.setLineWidth(0.9)
    c.roundRect(margin + 4.5, margin + 4.5, width - 2 * (margin + 4.5), height - 2 * (margin + 4.5), 8, fill=0, stroke=1)

    # Top subtle tinted header strip inside pure white card
    inner_l = margin + 5.5
    inner_r = width - (margin + 5.5)
    inner_t = height - (margin + 5.5)
    inner_w = inner_r - inner_l
    header_b = height - 134.0
    c.saveState()
    c.setFillColor(colors.HexColor("#F2F7FD"))
    c.roundRect(inner_l, header_b, inner_w, inner_t - header_b, 6, fill=1, stroke=0)
    c.rect(inner_l, header_b, inner_w, 10, fill=1, stroke=0)
    c.restoreState()

    # Dual-color divider under header
    c.setFillColor(colors.HexColor("#0F4C81"))
    c.rect(inner_l, header_b - 2.0, inner_w * 0.65, 2.2, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#D91B42"))
    c.rect(inner_l + inner_w * 0.65, header_b - 2.0, inner_w * 0.35, 2.2, fill=1, stroke=0)

    # Logos: Left uploaded 80-Years College Logo + close Estd: 1947, Right IT Dept Logo
    img_dir = os.path.dirname(logo_path) if logo_path else os.path.join(os.path.dirname(__file__), "static", "images")
    college_logo_file = _resolve_college_logo_path(logo_path)
    it_logo_file = os.path.join(img_dir, "it_dept_logo.png")

    college_img_reader = _get_cached_cert_image(
        college_logo_file, max_dim=220, preserve_alpha=False, bg_color=(242, 247, 253), jpeg_quality=88
    )
    if college_img_reader is not None:
        try:
            iw, ih = college_img_reader.getSize()
            scale = min(66.0 / float(iw), 64.0 / float(ih)) if iw > 0 and ih > 0 else 1.0
            dw = float(iw) * scale
            dh = float(ih) * scale
            col_cx = inner_l + 44.0
            logo_bottom_y = header_b + 22.0
            c.drawImage(
                college_img_reader,
                col_cx - dw / 2.0,
                logo_bottom_y,
                width=dw,
                height=dh,
                preserveAspectRatio=True,
            )
            c.setFillColor(colors.HexColor("#0F4C81"))
            c.setFont(f_sans_b, 7.8)
            c.drawCentredString(col_cx, logo_bottom_y - 9.5, "Estd: 1947")
        except Exception:
            pass

    it_img_reader = _get_cached_cert_image(
        it_logo_file, max_dim=220, preserve_alpha=False, bg_color=(242, 247, 253), jpeg_quality=88
    )
    if it_img_reader is not None:
        try:
            c.drawImage(it_img_reader, inner_r - 74, header_b + 20, width=62, height=62, preserveAspectRatio=True)
        except Exception:
            pass

    # Latest College & Department Header (centered between logos)
    cx = width / 2.0
    styles = getSampleStyleSheet()
    hdr_title = "Virudhunagar Hindu Nadars\u2019 Senthikumara Nadar College"
    hdr_size = 14.5
    raw_w = c.stringWidth(hdr_title, f_sans_b, hdr_size)
    max_hdr = inner_w - 166.0
    hscale = min(96.0, (max_hdr / raw_w) * 100.0) if raw_w > max_hdr else 96.0
    _draw_condensed_centered_text(
        c, cx, height - 42.0, hdr_title, f_sans_b, hdr_size, horiz_scale=hscale, fill_color=colors.HexColor("#0A4D8C")
    )

    c.setFillColor(colors.HexColor("#1E293B"))
    c.setFont(f_serif, 8.6)
    c.drawCentredString(cx, height - 56.5, "(A Govt. Aided Autonomous Institution, Affiliated to Madurai Kamaraj University)")

    naac_style = ParagraphStyle(
        "ReceiptNaacLine",
        parent=styles["Normal"],
        fontName=f_serif,
        fontSize=8.6,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#1E293B"),
    )
    naac_para = Paragraph("(Accredited with \u2018A+\u2019 Grade (5<sup>th</sup> Cycle) by NAAC)", naac_style)
    _, naac_h = naac_para.wrap(380, 20)
    naac_para.drawOn(c, cx - 190, height - 69.0 - (naac_h - 8.6))

    c.setFillColor(colors.HexColor("#162447"))
    c.setFont(f_serif_b, 9.0)
    c.drawCentredString(cx, height - 83.0, "VIRUDHUNAGAR - 626 001, Tamil Nadu, India.")

    # Crimson Department Pill
    dept_label = "Department of Information Technology"
    dept_pill_w = max(238.0, c.stringWidth(dept_label, f_sans_b, 12.0) + 34.0)
    dept_pill_h = 22.0
    dept_pill_x = cx - dept_pill_w / 2.0
    dept_pill_y = height - 114.0
    c.setFillColor(colors.HexColor("#C42026"))
    c.roundRect(dept_pill_x, dept_pill_y, dept_pill_w, dept_pill_h, 6, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont(f_sans_b, 12.0)
    c.drawCentredString(cx, dept_pill_y + 7.0, dept_label)

    # Sub-header Row: PAYMENT RECEIPT - EYIS-2k'27 Pill (center) | Date (right)
    sub_y = header_b - 28.0
    badge_label = f"PAYMENT RECEIPT - {ev_title}"
    badge_font_size = 10.8
    badge_w = max(218.0, c.stringWidth(badge_label, f_sans_b, badge_font_size) + 34.0)
    badge_h = 24.0
    badge_x = cx - badge_w / 2.0
    c.setFillColor(colors.HexColor("#0F3A6E"))
    c.roundRect(badge_x, sub_y - 1.0, badge_w, badge_h, 12, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont(f_sans_b, badge_font_size)
    c.drawCentredString(cx, sub_y + 7.2, badge_label)

    date_lbl = f"Date : {date_display}"
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont(f_sans_b, 10.5)
    c.drawRightString(inner_r - 14, sub_y + 5, date_lbl)

    # Modern Body Details Card (pure white card with soft slate border & royal-blue left bar)
    card_l = inner_l + 12
    card_r = inner_r - 12
    card_w = card_r - card_l
    card_t = sub_y - 16.0
    card_b = 122.0
    card_h = card_t - card_b

    c.setFillColor(colors.white)
    c.setStrokeColor(colors.HexColor("#CBD5E1"))
    c.setLineWidth(1.0)
    c.roundRect(card_l, card_b, card_w, card_h, 8, fill=1, stroke=1)

    c.setFillColor(colors.HexColor("#0F4C81"))
    c.roundRect(card_l, card_b, 5.0, card_h, 2, fill=1, stroke=0)

    # Received From (Department + College)
    rf_style = ParagraphStyle(
        "ReceiptReceivedFrom",
        parent=styles["Normal"],
        fontName=f_serif_b,
        fontSize=12.0,
        leading=16.0,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#0F172A"),
    )
    lot_tag = f"  [Lot\u00a0#{lot_no}]" if lot_no is not None else ""
    rf_text = f"<font name='{f_sans}' size='10.6' color='#475569'>Received from :  </font>{_esc(department_name)}, {_esc(college_name)}<font name='{f_sans_b}' size='10.0' color='#0F4C81'>{_esc(lot_tag)}</font>"
    rf_para = Paragraph(rf_text, rf_style)
    _, rf_h = rf_para.wrap(card_w - 30, 56)
    rf_top = card_t - 20.0
    rf_para.drawOn(c, card_l + 16, rf_top - rf_h)

    mid_div_y = rf_top - rf_h - 14.0
    c.setStrokeColor(colors.HexColor("#E2E8F0"))
    c.setLineWidth(0.8)
    c.line(card_l + 14, mid_div_y, card_r - 14, mid_div_y)

    # Sum of Rupees (in words)
    words_style = ParagraphStyle(
        "ReceiptAmountWords",
        parent=styles["Normal"],
        fontName=f_serif_b,
        fontSize=11.8,
        leading=15.5,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#0F4C81"),
    )
    words_text = f"<font name='{f_sans}' size='10.6' color='#475569'>Sum of Rupees :  </font>{_esc(amount_words)} Rupees Only"
    words_para = Paragraph(words_text, words_style)
    _, words_h = words_para.wrap(card_w - 30, 44)
    words_y = max(card_b + 14.0, mid_div_y - 16.0 - words_h)
    words_para.drawOn(c, card_l + 16, words_y)

    # Bottom Row: Compact Colorized Rs. Box (left) & Blank Signature (right)
    amt_str = f"{amount_val:,}/-"
    amt_font_size = 16.5
    rs_box_w = 48.0
    amt_text_w = c.stringWidth(amt_str, f_sans_b, amt_font_size)
    amt_x = inner_l + 12
    amt_y = 36.0
    amt_w = max(112.0, rs_box_w + amt_text_w + 26.0)
    amt_h = 40.0
    c.setFillColor(colors.HexColor("#F0F7FF"))
    c.setStrokeColor(colors.HexColor("#0F4C81"))
    c.setLineWidth(1.6)
    c.roundRect(amt_x, amt_y, amt_w, amt_h, 7, fill=1, stroke=1)

    c.setFillColor(colors.HexColor("#0F4C81"))
    c.roundRect(amt_x, amt_y, rs_box_w, amt_h, 7, fill=1, stroke=0)
    c.rect(amt_x + rs_box_w - 10.0, amt_y, 10.0, amt_h, fill=1, stroke=0)

    c.setFillColor(colors.white)
    c.setFont(f_sans_b, 14.5)
    c.drawCentredString(amt_x + rs_box_w / 2.0, amt_y + 14.0, "Rs.")

    c.setFillColor(colors.HexColor("#0A4D8C"))
    c.setFont(f_sans_b, amt_font_size)
    c.drawCentredString(amt_x + rs_box_w + (amt_w - rs_box_w) / 2.0, amt_y + 13.5, amt_str)

    # HOD Signature above the line + HOD Name & Title below at bottom right
    sig_line_r = inner_r - 18
    sig_line_l = sig_line_r - 156.0
    sig_line_y = 56.0
    sig_cx = (sig_line_l + sig_line_r) / 2.0
    _draw_signature_image(c, hod_sig_path, sig_cx, sig_line_y + 4.0, max_w=134.0, max_h=44.0)
    c.setStrokeColor(colors.HexColor("#64748B"))
    c.setLineWidth(0.9)
    c.line(sig_line_l, sig_line_y, sig_line_r, sig_line_y)
    c.setFillColor(colors.HexColor("#C2185B"))
    c.setFont(f_sans_b, 10.5)
    c.drawCentredString(sig_cx, sig_line_y - 13.0, "Mr. Z. Ramya Sushil")
    c.setFillColor(colors.HexColor("#1E293B"))
    c.setFont(f_sans, 9.2)
    c.drawCentredString(sig_cx, sig_line_y - 25.0, "Head of the Department")

    c.showPage()
    c.save()
    buffer.seek(0)
    return buffer
