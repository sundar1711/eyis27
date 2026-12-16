import io
import os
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
from reportlab.pdfgen import canvas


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


def generate_staff_event_report_pdf(events_with_rows):
    """
    Generates a pure Black & White, print-aligned PDF report for staff coordinators.
    events_with_rows: list of dicts {event: {...}, rows: [{lot_number, participant_name, college_name, department_name}]}
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=32,
        bottomMargin=32,
        title="EYIS-2k'27 Event Attendance Report",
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
        story.append(Paragraph("EYIS-2k'27 — STATE LEVEL INTER-COLLEGIATE MEET | EVENT PARTICIPANTS &amp; SIGNATURE SHEET", st["sub"]))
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

        meta_data = [
            [
                Paragraph(f"<b>Event Name:</b> {_esc(ev.get('name'))}", st["meta"]),
                Paragraph(f"<b>Venue:</b> {_esc(ev.get('venue') or '______________________')}", st["meta"]),
            ],
            [
                Paragraph(f"<b>Timing:</b> {_esc(ev.get('timing') or '______________________')}", st["meta"]),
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


def generate_team_verification_pdf(teams_data):
    """
    Generates pure Black & White verification sheet(s) for team leaders
    containing Lot No., College, Department, Event Participants, and verification tick boxes.
    teams_data: list of team dicts, each containing 'events': [{event_name, participants: [str]}]
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=32,
        bottomMargin=32,
        title="EYIS-2k'27 Team Verification Sheet",
    )
    st = _bw_styles()
    story = []

    for idx, team in enumerate(teams_data):
        if idx > 0:
            story.append(PageBreak())

        story.append(Paragraph("VIRUDHUNAGAR HINDU NADARS' SENTHIKUMARA NADAR COLLEGE", st["college"]))
        story.append(Paragraph("Department Of Information Technology", st["dept"]))
        story.append(Paragraph("EYIS-2k'27 — STATE LEVEL INTER-COLLEGIATE MEET | TEAM VERIFICATION SHEET", st["sub"]))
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


def generate_winners_list_pdf(events_with_winners):
    """
    Generates an event-wise Winners List PDF containing Place, Lot No., Participant Name(s),
    College Name, and Department Name.
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=32,
        bottomMargin=32,
        title="EYIS-2k'27 Event-Wise Winners List",
    )
    st = _bw_styles()
    story = []

    story.append(Paragraph("VIRUDHUNAGAR HINDU NADARS' SENTHIKUMARA NADAR COLLEGE", st["college"]))
    story.append(Paragraph("Department Of Information Technology", st["dept"]))
    story.append(Paragraph("EYIS-2k'27 — STATE LEVEL INTER-COLLEGIATE MEET | EVENT-WISE WINNERS LIST", st["sub"]))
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


def generate_team_participations_pdf(teams_with_participations):
    """
    Generates a separate Team-Wise Participations List PDF (non-winning participants eligible for
    Participation Certificates), grouped by Team / Lot Number.
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=32,
        bottomMargin=32,
        title="EYIS-2k'27 Team-Wise Participations List",
    )
    st = _bw_styles()
    story = []

    story.append(Paragraph("VIRUDHUNAGAR HINDU NADARS' SENTHIKUMARA NADAR COLLEGE", st["college"]))
    story.append(Paragraph("Department Of Information Technology", st["dept"]))
    story.append(Paragraph("EYIS-2k'27 — STATE LEVEL INTER-COLLEGIATE MEET | TEAM-WISE PARTICIPATIONS LIST", st["sub"]))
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


def generate_detailed_feedback_pdf(feedback_list, missing_feedback_teams=None, feedback_avg=None):
    """
    Generates a single printable PDF report containing detailed feedback submitted by teams
    (Lot Number, College Name, Department Name, Event, Rating, Feedback) plus a list of
    approved teams that have not yet submitted feedback.
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=32,
        bottomMargin=32,
        title="EYIS-2k'27 Detailed Team Feedback Report",
    )
    st = _bw_styles()
    story = []

    story.append(Paragraph("VIRUDHUNAGAR HINDU NADARS' SENTHIKUMARA NADAR COLLEGE", st["college"]))
    story.append(Paragraph("Department Of Information Technology", st["dept"]))
    story.append(Paragraph("EYIS-2k'27 — STATE LEVEL INTER-COLLEGIATE MEET | DETAILED TEAM FEEDBACK REPORT", st["sub"]))
    story.append(Spacer(1, 10))

    missing_list = missing_feedback_teams or []
    avg_text = f"{feedback_avg} / 5" if feedback_avg is not None else "N/A"
    summary_table = Table(
        [
            [
                Paragraph(f"<b>Total Feedback Entries:</b> {len(feedback_list)}", st["meta"]),
                Paragraph(f"<b>Overall Average Rating:</b> {avg_text}", st["meta"]),
                Paragraph(f"<b>Teams Pending Feedback:</b> {len(missing_list)}", st["meta"]),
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

    story.append(Paragraph("<b>1. Team Feedback Details</b>", st["meta"]))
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
                Paragraph("No feedback submitted by teams yet.", st["cell"]),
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

    story.append(Paragraph("<b>2. Teams Yet to Submit Feedback</b>", st["meta"]))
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


def filter_certificate_registrations(registrations):
    """
    Returns registration rows for certificate generation:
    - Registrations with winner_rank 1/2/3 receive Merit certificates.
    - Other registrations receive Participation certificates.
    """
    return list(registrations)


def generate_certificate_pdf(
    participant_name,
    college_name,
    department_name,
    event_name,
    winner_rank=None,
    event_date="2027",
    logo_path=None,
):
    """
    Generates a clean, professional, college-themed certificate PDF (Landscape A4)
    with IT Department watermark in the center, EYIS logo on the right, and
    signature lines for HOD and Principal.
    """
    buffer = io.BytesIO()
    width, height = landscape(A4)  # 841.89 x 595.27 pt
    c = canvas.Canvas(buffer, pagesize=landscape(A4))
    c.setTitle(f"EYIS-2k'27 Certificate - {participant_name}")

    # Clean off-white / ivory card surface
    c.setFillColor(colors.HexColor("#FCFDFF"))
    c.rect(0, 0, width, height, fill=1, stroke=0)

    # Outer Midnight Black border & inner Electric Cobalt Blue + Gold accent frame
    c.setStrokeColor(colors.HexColor("#030407"))
    c.setLineWidth(4.5)
    c.rect(20, 20, width - 40, height - 40, fill=0, stroke=1)

    c.setStrokeColor(colors.HexColor("#1558C9"))
    c.setLineWidth(2.0)
    c.rect(28, 28, width - 56, height - 56, fill=0, stroke=1)

    c.setStrokeColor(colors.HexColor("#C8A24A"))
    c.setLineWidth(0.9)
    c.rect(34, 34, width - 68, height - 68, fill=0, stroke=1)

    # Low-opacity IT Department logo watermark at the center of the certificate body
    if logo_path:
        img_dir = os.path.dirname(logo_path)
        wm_path = os.path.join(img_dir, "it_dept_watermark.png")
        if os.path.exists(wm_path):
            try:
                wm_size = 240
                c.drawImage(
                    wm_path,
                    (width - wm_size) / 2,
                    148,
                    width=wm_size,
                    height=wm_size,
                    preserveAspectRatio=True,
                    mask="auto",
                )
            except Exception:
                pass

    # Subtle top cobalt accent band
    c.setFillColor(colors.HexColor("#0A1633"))
    c.rect(34, height - 138, width - 68, 104, fill=1, stroke=0)

    # College Logo inside top band left (+ Estd: 1947 below it) + EYIS logo on right
    if logo_path and os.path.exists(logo_path):
        img_dir = os.path.dirname(logo_path)
        try:
            c.drawImage(
                logo_path,
                56,
                height - 114,
                width=66,
                height=66,
                preserveAspectRatio=True,
                mask="auto",
            )
            c.setFillColor(colors.HexColor("#C9DDFF"))
            c.setFont("Helvetica-Bold", 8.5)
            c.drawCentredString(89, height - 127, "Estd: 1947")
        except Exception:
            pass

        eyis_logo_path = os.path.join(img_dir, "eyis_logo.png")
        if os.path.exists(eyis_logo_path):
            try:
                # Subtle white pill backdrop so ribbons and dark EYIS icon pop clearly
                c.setFillColor(colors.HexColor("#FCFDFF"))
                c.setStrokeColor(colors.HexColor("#8DB8FF"))
                c.setLineWidth(0.8)
                c.roundRect(width - 144, height - 122, 92, 68, 10, fill=1, stroke=1)
                c.drawImage(
                    eyis_logo_path,
                    width - 140,
                    height - 118,
                    width=84,
                    height=60,
                    preserveAspectRatio=True,
                    mask="auto",
                )
            except Exception:
                pass

    # Institution Header in top band
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 13.5)
    c.drawCentredString(width / 2, height - 56, "VIRUDHUNAGAR HINDU NADARS\u2019 SENTHIKUMARA NADAR COLLEGE")
    c.setFont("Helvetica", 8.8)
    c.setFillColor(colors.HexColor("#DCE8FF"))
    c.drawCentredString(
        width / 2,
        height - 72,
        "A Govt. Aided Autonomous Institution, Affiliated to Madurai Kamaraj University",
    )
    c.drawCentredString(
        width / 2,
        height - 85,
        "Accredited with \u2018A+\u2019 Grade (5th Cycle) by NAAC",
    )
    c.drawCentredString(width / 2, height - 98, "VIRUDHUNAGAR - 626 001, Tamil Nadu, India.")
    c.setFont("Helvetica-Bold", 11.5)
    c.setFillColor(colors.HexColor("#8DB8FF"))
    c.drawCentredString(width / 2, height - 120, "Department Of Information Technology")

    # Symposium Title
    c.setFillColor(colors.HexColor("#1558C9"))
    c.setFont("Helvetica-Bold", 15)
    c.drawCentredString(width / 2, height - 166, "EYIS-2k'27 \u2014 STATE LEVEL INTER-COLLEGIATE MEET")

    # Certificate Title
    rank_labels = {1: "First Place", 2: "Second Place", 3: "Third Place"}
    is_winner = winner_rank in rank_labels
    cert_heading = "CERTIFICATE OF MERIT" if is_winner else "CERTIFICATE OF PARTICIPATION"

    c.setFillColor(colors.HexColor("#030407"))
    c.setFont("Times-Bold", 27)
    c.drawCentredString(width / 2, height - 205, cert_heading)

    # Thin gold divider
    c.setStrokeColor(colors.HexColor("#C8A24A"))
    c.setLineWidth(1.5)
    c.line(width / 2 - 140, height - 216, width / 2 + 140, height - 216)

    # Body paragraph using Platypus Paragraph for crisp centered wrapping
    styles = getSampleStyleSheet()
    body_style = ParagraphStyle(
        "CertBody",
        parent=styles["Normal"],
        fontName="Times-Roman",
        fontSize=15.5,
        leading=25,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#141923"),
    )

    date_clause = f" held during <b>{_esc(event_date)}</b>" if (event_date or "").strip() else ""
    if is_winner:
        rank_text = rank_labels[winner_rank]
        body_html = (
            f"This is to certify that <b><font color='#1558C9'>{_esc(participant_name)}</font></b> "
            f"of <b>{_esc(department_name)}</b>, <b>{_esc(college_name)}</b> "
            f"has secured <b><font color='#0A1633'>{rank_text}</font></b> in "
            f"<b>{_esc(event_name)}</b> at <b>EYIS-2k'27 \u2014 State Level Inter-Collegiate Meet</b>, "
            f"organized by the Department Of Information Technology{date_clause}."
        )
    else:
        body_html = (
            f"This is to certify that <b><font color='#1558C9'>{_esc(participant_name)}</font></b> "
            f"of <b>{_esc(department_name)}</b>, <b>{_esc(college_name)}</b> "
            f"has actively participated in <b>{_esc(event_name)}</b> at "
            f"<b>EYIS-2k'27 \u2014 State Level Inter-Collegiate Meet</b>, "
            f"organized by the Department Of Information Technology{date_clause}."
        )

    para = Paragraph(body_html, body_style)
    max_w = width - 150
    _, p_height = para.wrap(max_w, 200)
    para.drawOn(c, 75, height - 246 - p_height)

    # Two blank signature lines at bottom: HOD and Principal (President signature removed)
    sig_y = 82
    col_xs = [width * 0.28, width * 0.72]
    sig_titles = [
        ("Head of the Department", "Department Of Information Technology"),
        ("Principal", "Virudhunagar Hindu Nadars\u2019 Senthikumara Nadar College"),
    ]
    c.setStrokeColor(colors.HexColor("#1F2937"))
    c.setLineWidth(1.0)
    for x, (role, sub_role) in zip(col_xs, sig_titles):
        c.line(x - 105, sig_y + 24, x + 105, sig_y + 24)
        c.setFillColor(colors.HexColor("#030407"))
        c.setFont("Helvetica-Bold", 10.5)
        c.drawCentredString(x, sig_y + 8, role)
        c.setFillColor(colors.HexColor("#4B5563"))
        c.setFont("Helvetica", 8.2)
        c.drawCentredString(x, sig_y - 6, sub_role)

    c.showPage()
    c.save()
    buffer.seek(0)
    return buffer
