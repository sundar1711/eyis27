import io
import json
import os
import re
from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.graphics.shapes import Drawing, Rect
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


def _bw_styles():
    styles = getSampleStyleSheet()
    return {
        "college": ParagraphStyle(
            "BWCollege",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=12,
            leading=15,
            alignment=TA_CENTER,
            textColor=colors.black,
        ),
        "dept": ParagraphStyle(
            "BWDept",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=13,
            alignment=TA_CENTER,
            textColor=colors.black,
        ),
        "sub": ParagraphStyle(
            "BWSub",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            alignment=TA_CENTER,
            textColor=colors.black,
        ),
        "cell": ParagraphStyle(
            "BWCell",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=11.5,
            alignment=TA_LEFT,
            textColor=colors.black,
        ),
        "cell_center": ParagraphStyle(
            "BWCellCenter",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=11.5,
            alignment=TA_CENTER,
            textColor=colors.black,
        ),
        "cell_bold_center": ParagraphStyle(
            "BWCellBoldCenter",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9.5,
            leading=12,
            alignment=TA_CENTER,
            textColor=colors.black,
        ),
        "meta": ParagraphStyle(
            "BWMeta",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            alignment=TA_LEFT,
            textColor=colors.black,
        ),
        "footer": ParagraphStyle(
            "BWFooter",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9,
            leading=12,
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


def generate_staff_event_report_pdf(events_with_rows, event_title="EYIS-2k'27"):
    """
    Generates a pure Black & White, print-aligned PDF report for staff coordinators.
    events_with_rows: list of dicts {event: {...}, rows: [{lot_number, participant_name, college_name, department_name}]}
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
        story.append(Paragraph(f"{_esc(ev_title)} — STATE LEVEL INTER-COLLEGIATE MEET | EVENT PARTICIPANTS &amp; SIGNATURE SHEET", st["sub"]))
        story.append(Spacer(1, 10))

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
        meta_table = Table(meta_data, colWidths=[261.6, 261.6])
        meta_table.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 0.9, colors.black),
                    ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.black),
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
        col_widths = [34, 48, 128, 135, 90, 88.2]
        row_heights = [24] + [30 for _ in range(len(table_data) - 1)]

        part_table = Table(
            table_data,
            colWidths=col_widths,
            rowHeights=row_heights,
            repeatRows=1,
        )
        part_table.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 1.0, colors.black),
                    ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.black),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.92, 0.92, 0.92)),
                    ("BACKGROUND", (0, 1), (-1, -1), colors.white),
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
            strokeWidth=1.1,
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
                    ("BOX", (0, 0), (-1, -1), 1.0, colors.black),
                    ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.black),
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

        ev_table = Table(rows, colWidths=[38, 150, 265.2, 70], repeatRows=1)
        ev_table.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 1.0, colors.black),
                    ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.black),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.92, 0.92, 0.92)),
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
                    ("BOX", (0, 0), (-1, -1), 0.8, colors.black),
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
        t = Table(table_data, colWidths=[62, 52, 148, 155, 106.2], repeatRows=1)
        t.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 1.0, colors.black),
                    ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.black),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.92, 0.92, 0.92)),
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
                        ("BOX", (0, 0), (-1, -1), 0.9, colors.black),
                        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.black),
                        ("BACKGROUND", (0, 0), (-1, -1), colors.Color(0.95, 0.95, 0.95)),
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

            t = Table(table_data, colWidths=[42, 200, 181.2, 100], repeatRows=1)
            t.setStyle(
                TableStyle(
                    [
                        ("BOX", (0, 0), (-1, -1), 0.9, colors.black),
                        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.black),
                        ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.92, 0.92, 0.92)),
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
                ("BOX", (0, 0), (-1, -1), 0.9, colors.black),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.black),
                ("BACKGROUND", (0, 0), (-1, -1), colors.Color(0.95, 0.95, 0.95)),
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

    gen_table = Table(gen_data, colWidths=[46, 145, 115, 48, 169.2], repeatRows=1)
    gen_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 1.0, colors.black),
                ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.black),
                ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.92, 0.92, 0.92)),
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

    fb_table = Table(table_data, colWidths=[44, 128, 104, 78, 44, 125.2], repeatRows=1)
    fb_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 1.0, colors.black),
                ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.black),
                ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.92, 0.92, 0.92)),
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

    miss_table = Table(miss_data, colWidths=[48, 175, 145, 155.2], repeatRows=1)
    miss_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 1.0, colors.black),
                ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.black),
                ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.92, 0.92, 0.92)),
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


def filter_certificate_registrations(registrations, winners_only=False):
    """
    Returns registration rows for certificate generation:
    - When winners_only=True, returns only registrations with winner_rank in (1, 2, 3).
    - Otherwise returns all registrations (Merit for winners, Participation for others).
    """
    if winners_only:
        return [r for r in registrations if r.get("winner_rank") in (1, 2, 3)]
    return list(registrations)


_CERT_IMAGE_CACHE = {}


def _get_cached_cert_image(path, max_dim=360):
    """
    Downscales and flattens certificate PNGs onto pure white RGB JPEG bytes (cached in-memory)
    so generated PDFs stay crisp (~300 DPI) while shrinking from ~4 MB to ~100 KB for fast SMTP delivery.
    """
    if not path or not os.path.exists(path):
        return None
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = 0
    key = (path, max_dim, mtime)
    cached_bytes = _CERT_IMAGE_CACHE.get(key)
    if cached_bytes is None:
        with PILImage.open(path) as im:
            im = im.convert("RGBA")
            w, h = im.size
            scale = min(1.0, float(max_dim) / float(max(w, h)))
            if scale < 1.0:
                im = im.resize((max(1, int(round(w * scale))), max(1, int(round(h * scale)))), PILImage.Resampling.LANCZOS)
            white_bg = PILImage.new("RGB", im.size, (255, 255, 255))
            white_bg.paste(im, mask=im.split()[3])
            out = io.BytesIO()
            white_bg.save(out, format="JPEG", quality=90, optimize=True)
            cached_bytes = out.getvalue()
            _CERT_IMAGE_CACHE[key] = cached_bytes
    return ImageReader(io.BytesIO(cached_bytes))


def _draw_centered_rich_body(
    c,
    cx,
    area_top,
    area_bottom,
    max_w,
    runs,
    font_size=17.5,
    leading=30.0,
    word_space_extra=0.7,
):
    """
    Tokenizes styled runs [(text, font_name, hex_color), ...], wraps cleanly into max_w,
    adds slightly wider word spacing (word_space_extra), and draws every line mathematically
    centered around cx and vertically centered between area_top and area_bottom.
    """
    base_space_w = c.stringWidth(" ", "Times-Italic", font_size) + word_space_extra

    # Build tokens keeping attached punctuation/bold pieces together where there is no ASCII space
    # Each token is a list of styled chunks: [(chunk_text, font_name, color_obj), ...]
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
                # Replace non-breaking space marker \u00a0 with visual slightly-wider space
                display_part = part.replace("\u00a0", " ")
                cur_token.append((display_part, font_name, col_obj, is_sup))
            if p_idx < len(parts) - 1:
                flush_token()
    flush_token()

    sup_size = font_size * 0.60
    sup_raise = font_size * 0.36

    def token_width(tok):
        total = 0.0
        for txt, fn, _, is_sup in tok:
            fs = sup_size if is_sup else font_size
            # Slightly widen internal nbsp inside a token too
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


def _draw_condensed_centered_text(c, cx, y, text, font_name, font_size, horiz_scale=88, fill_color=colors.black):
    """Draw horizontally condensed centered text using a PDFTextObject (OS-independent)."""
    text_width = c.stringWidth(text, font_name, font_size) * (horiz_scale / 100.0)
    tx = c.beginText(cx - text_width / 2.0, y)
    tx.setFont(font_name, font_size)
    tx.setHorizScale(horiz_scale)
    tx.setFillColor(fill_color)
    tx.textOut(text)
    c.drawText(tx)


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


_ALLOWED_CERT_FONTS = {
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


def _safe_hex_color(val, default="#162447"):
    s = (val or "").strip()
    if re.match(r"^#[0-9A-Fa-f]{6}$", s):
        return colors.HexColor(s)
    return colors.HexColor(default)


def _get_cached_full_template_image(path):
    """Caches high-resolution uploaded certificate template images (up to 2400px) as JPEG bytes."""
    if not path or not os.path.exists(path):
        return None, 841.89, 595.27
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = 0
    key = ("full_tpl", path, mtime)
    cached = _CERT_IMAGE_CACHE.get(key)
    if cached is None:
        with PILImage.open(path) as im:
            im = im.convert("RGBA")
            orig_w, orig_h = im.size
            max_dim = 2400
            scale = min(1.0, float(max_dim) / float(max(orig_w, orig_h)))
            if scale < 1.0:
                im = im.resize(
                    (max(1, int(round(orig_w * scale))), max(1, int(round(orig_h * scale)))),
                    PILImage.Resampling.LANCZOS,
                )
            white_bg = PILImage.new("RGB", im.size, (255, 255, 255))
            white_bg.paste(im, mask=im.split()[3])
            out = io.BytesIO()
            white_bg.save(out, format="JPEG", quality=93, optimize=True)
            cached = (out.getvalue(), orig_w, orig_h)
            _CERT_IMAGE_CACHE[key] = cached
    img_bytes, orig_w, orig_h = cached
    return ImageReader(io.BytesIO(img_bytes)), orig_w, orig_h


def _wrap_text_to_width(c, text, font_name, font_size, max_width):
    words = (text or "").split()
    if not words:
        return [""]
    lines = []
    cur = words[0]
    for w in words[1:]:
        test = f"{cur} {w}"
        if c.stringWidth(test, font_name, font_size) <= max_width:
            cur = test
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _draw_custom_template_fields(c, page_w, page_h, layout_dict, values_dict):
    """
    Renders enabled certificate fields onto a ReportLab canvas using percentage coordinates
    from top-left (matching the interactive web preview placer).
    """
    if not isinstance(layout_dict, dict):
        return
    ordered_keys = (
        "eyis_title",
        "participant_name",
        "college_and_dept",
        "college_name",
        "department_name",
        "event_name",
        "prize_label",
        "event_date",
    )
    for key in ordered_keys:
        cfg = layout_dict.get(key)
        if not isinstance(cfg, dict) or not cfg.get("enabled"):
            continue
        raw_val = (values_dict.get(key) or "").strip()
        if not raw_val:
            continue
        prefix = str(cfg.get("prefix") or "")
        suffix = str(cfg.get("suffix") or "")
        text = f"{prefix}{raw_val}{suffix}".strip()
        if not text:
            continue

        font_name = cfg.get("font_family") or "Times-Bold"
        if font_name not in _ALLOWED_CERT_FONTS:
            font_name = "Times-Bold"
        try:
            font_size = max(6.0, min(96.0, float(cfg.get("font_size") or 18)))
        except (TypeError, ValueError):
            font_size = 18.0
        try:
            x_pct = max(0.0, min(100.0, float(cfg.get("x_pct") if cfg.get("x_pct") is not None else 50.0)))
        except (TypeError, ValueError):
            x_pct = 50.0
        try:
            y_pct = max(0.0, min(100.0, float(cfg.get("y_pct") if cfg.get("y_pct") is not None else 50.0)))
        except (TypeError, ValueError):
            y_pct = 50.0
        try:
            max_w_pct = max(15.0, min(96.0, float(cfg.get("max_width_pct") or 75.0)))
        except (TypeError, ValueError):
            max_w_pct = 75.0

        align = (cfg.get("align") or "center").strip().lower()
        if align not in ("left", "center", "right"):
            align = "center"
        fill_col = _safe_hex_color(cfg.get("color"))

        max_w = page_w * (max_w_pct / 100.0)
        eff_size = font_size
        text_w = c.stringWidth(text, font_name, eff_size)
        min_size = max(7.0, font_size * 0.62)
        while text_w > max_w and eff_size > min_size:
            eff_size -= 0.5
            text_w = c.stringWidth(text, font_name, eff_size)

        lines = [text]
        if c.stringWidth(text, font_name, eff_size) > max_w:
            lines = _wrap_text_to_width(c, text, font_name, eff_size, max_w)

        x = page_w * (x_pct / 100.0)
        center_y = page_h - (page_h * (y_pct / 100.0))
        leading = eff_size * 1.25
        total_h = (len(lines) - 1) * leading
        first_baseline_y = center_y + (total_h / 2.0) - (eff_size * 0.35)

        c.setFillColor(fill_col)
        c.setFont(font_name, eff_size)
        for idx, line in enumerate(lines):
            line_y = first_baseline_y - (idx * leading)
            if align == "left":
                c.drawString(x, line_y, line)
            elif align == "right":
                c.drawRightString(x, line_y, line)
            else:
                c.drawCentredString(x, line_y, line)


def _generate_custom_template_certificate_pdf(
    template_record,
    values_dict,
    event_title,
    participant_name,
):
    tpl_type = (template_record.get("template_type") or "").strip().lower()
    file_path = template_record.get("file_path")
    if not file_path or not os.path.exists(file_path):
        return None

    try:
        layout_dict = json.loads(template_record.get("layout_json") or "{}")
    except (TypeError, ValueError):
        layout_dict = {}

    if tpl_type == "image":
        img_reader, orig_w, orig_h = _get_cached_full_template_image(file_path)
        if img_reader is None:
            return None
        # Normalize page size cleanly around A4 max dimension (841.89 pt) while preserving exact aspect ratio
        if orig_w >= orig_h:
            page_w = 841.89
            page_h = page_w * (float(orig_h) / float(max(1, orig_w)))
        else:
            page_h = 841.89
            page_w = page_h * (float(orig_w) / float(max(1, orig_h)))

        buffer = io.BytesIO()
        c = canvas.Canvas(buffer, pagesize=(page_w, page_h))
        c.setTitle(f"{event_title} Certificate - {participant_name}")
        c.drawImage(img_reader, 0, 0, width=page_w, height=page_h)
        _draw_custom_template_fields(c, page_w, page_h, layout_dict, values_dict)
        c.showPage()
        c.save()
        buffer.seek(0)
        return buffer

    if tpl_type == "pdf":
        reader = PdfReader(file_path)
        if not reader.pages:
            return None
        base_page = reader.pages[0]
        page_w = float(base_page.mediabox.width)
        page_h = float(base_page.mediabox.height)

        overlay_buf = io.BytesIO()
        c = canvas.Canvas(overlay_buf, pagesize=(page_w, page_h))
        c.setTitle(f"{event_title} Certificate - {participant_name}")
        _draw_custom_template_fields(c, page_w, page_h, layout_dict, values_dict)
        c.showPage()
        c.save()
        overlay_buf.seek(0)

        overlay_reader = PdfReader(overlay_buf)
        writer = PdfWriter()
        writer.add_page(base_page)
        writer.pages[0].merge_page(overlay_reader.pages[0])
        out_buf = io.BytesIO()
        writer.write(out_buf)
        out_buf.seek(0)
        return out_buf

    return None


def generate_certificate_pdf(
    participant_name,
    college_name,
    department_name,
    event_name,
    winner_rank=None,
    event_date="7th January, 2027",
    logo_path=None,
    event_title="EYIS-2k'27",
    template_record=None,
):
    """
    Generates a high-resolution certificate PDF.
    - When template_record specifies an uploaded 'image' or 'pdf' template, overlays the
      configured dynamic fields (participant name, latest EYIS title, college/dept, event, date)
      directly onto the uploaded template.
    - Otherwise uses the official built-in EYIS Landscape A4 design with the latest event_title.
    """
    ev_title = (event_title or "EYIS-2k'27").strip()
    rank_labels_custom = {1: "First Prize", 2: "Second Prize", 3: "Third Prize"}
    display_date = (event_date or "").strip() or "7th January, 2027"

    if template_record and template_record.get("template_type") in ("image", "pdf"):
        values_dict = {
            "eyis_title": ev_title,
            "participant_name": str(participant_name or "").strip(),
            "college_and_dept": f"{department_name}, {college_name}".strip(", "),
            "college_name": str(college_name or "").strip(),
            "department_name": str(department_name or "").strip(),
            "event_name": str(event_name or "").strip(),
            "prize_label": rank_labels_custom.get(winner_rank, "Participation"),
            "event_date": display_date,
        }
        custom_buf = _generate_custom_template_certificate_pdf(
            template_record=template_record,
            values_dict=values_dict,
            event_title=ev_title,
            participant_name=participant_name,
        )
        if custom_buf is not None:
            return custom_buf

    buffer = io.BytesIO()
    width, height = landscape(A4)  # 841.89 x 595.27 pt
    c = canvas.Canvas(buffer, pagesize=landscape(A4))
    c.setTitle(f"{ev_title} Certificate - {participant_name}")

    _draw_certificate_border(c, width, height)

    # Resolve image directory
    img_dir = os.path.dirname(logo_path) if logo_path else os.path.join(os.path.dirname(__file__), "static", "images")
    college_logo_file = logo_path if (logo_path and os.path.exists(logo_path)) else os.path.join(img_dir, "college_logo.png")
    it_logo_file = os.path.join(img_dir, "it_dept_logo.png")
    logo_80_file = os.path.join(img_dir, "cert_logo_80.png")
    if not os.path.exists(logo_80_file):
        logo_80_file = os.path.join(img_dir, "logo_80.png")
    wm_file = os.path.join(img_dir, "cert_eyis_watermark.png")

    # Top-Left College Logo + Estd: 1947 below it, Top-Right 80 Years Logo (1947-2027)
    college_img_reader = _get_cached_cert_image(college_logo_file, max_dim=280)
    if college_img_reader is not None:
        try:
            c.drawImage(
                college_img_reader,
                52,
                height - 130,
                width=82,
                height=82,
                preserveAspectRatio=True,
            )
            c.setFillColor(colors.HexColor("#162447"))
            c.setFont("Helvetica-Bold", 9.5)
            c.drawCentredString(93, height - 143, "Estd: 1947")
        except Exception:
            pass

    logo_80_reader = _get_cached_cert_image(logo_80_file, max_dim=320)
    if logo_80_reader is not None:
        try:
            c.drawImage(
                logo_80_reader,
                width - 144,
                height - 142,
                width=94,
                height=96,
                preserveAspectRatio=True,
            )
        except Exception:
            pass

    # Latest Webpage Header Details (centered cleanly between the two top corner logos)
    cx = width / 2.0
    styles = getSampleStyleSheet()

    _draw_condensed_centered_text(
        c,
        cx,
        height - 68,
        "Virudhunagar Hindu Nadars\u2019 Senthikumara Nadar College",
        "Helvetica-Bold",
        21.5,
        horiz_scale=87,
        fill_color=colors.HexColor("#0A69A8"),
    )

    c.setFillColor(colors.HexColor("#1F2937"))
    c.setFont("Times-Roman", 11.8)
    c.drawCentredString(
        cx,
        height - 87,
        "(A Govt. Aided Autonomous Institution, Affiliated to Madurai Kamaraj University)",
    )

    # Accredited line rendered with Platypus Paragraph for exact superscript spacing
    naac_style = ParagraphStyle(
        "CertNaacLine",
        parent=styles["Normal"],
        fontName="Times-Roman",
        fontSize=11.8,
        leading=14,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#1F2937"),
    )
    naac_para = Paragraph(
        "(Accredited with \u2018A+\u2019 Grade (5<sup>th</sup> Cycle) by NAAC)",
        naac_style,
    )
    _, naac_h = naac_para.wrap(500, 30)
    naac_para.drawOn(c, cx - 250, height - 105 - (naac_h - 11.8))

    c.setFillColor(colors.HexColor("#162447"))
    c.setFont("Times-Roman", 12.6)
    c.drawCentredString(cx, height - 123, "VIRUDHUNAGAR - 626 001, Tamil Nadu, India.")

    c.setFillColor(colors.HexColor("#C42026"))
    c.setFont("Helvetica-Bold", 20.0)
    c.drawCentredString(cx, height - 150, "Department of Information Technology")

    # Centered EYIS title pill with IT Department Globe Logo on the left-center side
    pill_title = ev_title.replace("'", "\u2019")
    pill_font_size = 26.5
    while pill_font_size > 15.0 and c.stringWidth(pill_title, "Times-BoldItalic", pill_font_size) > 200.0:
        pill_font_size -= 0.5
    pill_w = max(224.0, c.stringWidth(pill_title, "Times-BoldItalic", pill_font_size) + 56.0)
    pill_h = 38.0
    pill_x = cx - pill_w / 2.0
    pill_y = height - 210.0

    it_img_reader = _get_cached_cert_image(it_logo_file, max_dim=260)
    if it_img_reader is not None:
        try:
            c.drawImage(
                it_img_reader,
                pill_x - 118,
                pill_y - 22,
                width=76,
                height=72,
                preserveAspectRatio=True,
            )
        except Exception:
            pass

    # Crimson pill with crisp white EYIS title
    c.setFillColor(colors.HexColor("#DD1E45"))
    c.roundRect(pill_x, pill_y, pill_w, pill_h, 16, fill=1, stroke=0)

    c.setFillColor(colors.white)
    c.setFont("Times-BoldItalic", pill_font_size)
    c.drawCentredString(cx, pill_y + 9.5, pill_title)

    # Arched navy 'Certificate' heading below the pill
    _draw_arched_certificate_title(
        c,
        cx,
        pill_y - 29.0,
        "Certificate",
        "Times-Roman",
        27.5,
        radius=360.0,
        fill_color=colors.HexColor("#1E2B58"),
    )

    # Low-opacity EYIS ribbon watermark centered behind body text
    wm_reader = _get_cached_cert_image(wm_file, max_dim=680)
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

    # Certificate Body Paragraph (centered line-by-line around cx with increased word space)
    rank_labels = {1: "First", 2: "Second", 3: "Third"}
    is_winner = winner_rank in rank_labels
    display_date = (event_date or "").strip() or "7th January, 2027"
    display_date_nbsp = display_date.replace(" ", "\u00a0")

    navy_col = "#162447"
    blue_col = "#0B4C8C"
    crimson_col = "#B91C1C"

    runs = [
        ("This is to certify that Mr./Ms.\u00a0", "Times-Italic", navy_col),
        (str(participant_name), "Times-Bold", blue_col),
        (" of ", "Times-Italic", navy_col),
        (f"{department_name}, {college_name}", "Times-Bold", navy_col),
    ]
    if is_winner:
        prize_word = rank_labels[winner_rank]
        runs.extend(
            [
                (" has participated and won ", "Times-Italic", navy_col),
                (f"{prize_word}\u00a0prize", "Times-Bold", crimson_col),
                (" in ", "Times-Italic", navy_col),
                (str(event_name), "Times-Bold", blue_col),
            ]
        )
    else:
        runs.extend(
            [
                (" has participated in ", "Times-Italic", navy_col),
                (str(event_name), "Times-Bold", blue_col),
            ]
        )

    date_runs = []
    pos = 0
    for m in re.finditer(r"(\d+)(st|nd|rd|th)\b", display_date_nbsp, re.IGNORECASE):
        if m.start() > pos:
            date_runs.append((display_date_nbsp[pos:m.start()], "Times-Bold", navy_col))
        date_runs.append((m.group(1), "Times-Bold", navy_col))
        date_runs.append((m.group(2), "Times-Bold", navy_col, True))
        pos = m.end()
    if pos < len(display_date_nbsp):
        date_runs.append((display_date_nbsp[pos:], "Times-Bold", navy_col))

    runs.extend(
        [
            (
                " competition conducted by the Department of Information Technology, "
                "V.H.N Senthikumara Nadar College(Autonomous), Virudhunagar on ",
                "Times-Italic",
                navy_col,
            ),
            *date_runs,
            (".", "Times-Italic", navy_col),
        ]
    )

    body_area_top = pill_y - 44.0
    body_area_bottom = 116.0
    max_w = width - 2 * 92.0
    _draw_centered_rich_body(
        c,
        cx=cx,
        area_top=body_area_top,
        area_bottom=body_area_bottom,
        max_w=max_w,
        runs=runs,
        font_size=17.5,
        leading=31.0,
        word_space_extra=0.7,
    )

    # Two Signatures Only: Head of the Department (left) and Principal (right) — SF Coordinator removed
    sig_y = 66.0
    col_xs = [width * 0.27, width * 0.73]
    sig_entries = [
        ("Mr. Z. Ramya Sushil", "Head of the Department"),
        ("Dr. A. Sarathi", "Principal"),
    ]
    for x, (person_name, role_title) in zip(col_xs, sig_entries):
        c.setFillColor(colors.HexColor("#C2185B"))
        c.setFont("Helvetica-Bold", 13.0)
        c.drawCentredString(x, sig_y + 15.0, person_name)
        c.setFillColor(colors.HexColor("#162447"))
        c.setFont("Helvetica", 12.0)
        c.drawCentredString(x, sig_y - 2.0, role_title)

    c.showPage()
    c.save()
    buffer.seek(0)
    return buffer
