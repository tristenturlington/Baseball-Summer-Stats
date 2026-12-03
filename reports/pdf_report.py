"""
Generates a weekly PDF report you can open and check yourself, then
forward to coaches manually -- no automated email sending involved.

Run with:
    py reports/pdf_report.py

Requires:
    pip install reportlab
(plus psycopg2-binary and whatever DB connection you've set up --
see db/connection.py)
"""

import os
from datetime import date

from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image

from reports.weekly_aggregator import build_weekly_report

# Drop your own logo file at this path (e.g. save the official Oregon "O"
# from your athletics department's brand assets here) and it'll appear
# automatically at the top of the report. Not included in this project --
# it's a trademarked logo, so it needs to come from your own legitimate
# access to it, not be sourced/embedded by this code.
LOGO_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "logo.png")


def _hitting_table_data(report: dict) -> list:
    header = ["Player", "Team", "This Week", "Season"]
    rows = [header]

    for name, entry in sorted(report.items()):
        if not entry.get("hitting"):
            continue
        tw, season = entry["hitting"]["this_week"], entry["hitting"]["season"]
        team = entry.get("team") or ""

        tw_avg = f".{round((tw['AVG'] or 0) * 1000):03d}" if tw.get("AVG") is not None else "no ABs"
        this_week_str = f"{tw['AB']}-{tw['H']}, {tw['HR']} HR, {tw['RBI']} RBI, {tw['BB']} BB, {tw['SO']} K ({tw_avg})"

        if season:
            season_avg = f"{season['AVG']:.3f}" if season.get("AVG") is not None else "--"
            season_str = f"{season_avg} AVG, {season['HR']} HR, {season['RBI']} RBI ({season['AB']} AB)"
        else:
            season_str = "no season data"

        rows.append([Paragraph(name), Paragraph(team), Paragraph(this_week_str), Paragraph(season_str)])

    return rows


def _pitching_table_data(report: dict) -> list:
    header = ["Player", "Team", "This Week", "Season"]
    rows = [header]

    for name, entry in sorted(report.items()):
        if not entry.get("pitching"):
            continue
        tw, season = entry["pitching"]["this_week"], entry["pitching"]["season"]
        team = entry.get("team") or ""

        tw_era = f"{tw['ERA']:.2f}" if tw.get("ERA") is not None else "--"
        tw_whip = f"{tw['WHIP']:.3f}" if tw.get("WHIP") is not None else "--"
        this_week_str = f"{tw['IP']} IP, {tw['ER']} ER, {tw['BB']} BB, {tw['SO']} K, ERA {tw_era}, WHIP {tw_whip}"

        if season:
            season_era = f"{season['ERA']:.2f}" if season.get("ERA") is not None else "--"
            season_whip = f"{season['WHIP']:.3f}" if season.get("WHIP") is not None else "--"
            season_str = f"{season_era} ERA, {season_whip} WHIP, {season['IP']} IP"
        else:
            season_str = "no season data"

        rows.append([Paragraph(name), Paragraph(team), Paragraph(this_week_str), Paragraph(season_str)])

    return rows


def _styled_table(data: list) -> Table:
    col_widths = [1.3 * inch, 1.5 * inch, 2.6 * inch, 2.1 * inch]
    table = Table(data, colWidths=col_widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#154734")),  # Oregon green header row
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f2f2")]),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return table


def generate_pdf_report(conn, output_path: str, week_end=None):
    week_end = week_end or date.today()
    report = build_weekly_report(conn, week_end=week_end)

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("ReportTitle", parent=styles["Title"], fontSize=18, spaceAfter=4)
    subtitle_style = ParagraphStyle("Subtitle", parent=styles["Normal"], fontSize=10, textColor=colors.grey)
    section_style = ParagraphStyle("Section", parent=styles["Heading2"], spaceBefore=16, spaceAfter=8)

    doc = SimpleDocTemplate(output_path, pagesize=letter,
                             topMargin=0.6 * inch, bottomMargin=0.6 * inch,
                             leftMargin=0.5 * inch, rightMargin=0.5 * inch)
    story = []

    if os.path.exists(LOGO_PATH):
        try:
            logo = Image(LOGO_PATH, width=0.9 * inch, height=0.9 * inch)
            logo.hAlign = "LEFT"
            story.append(logo)
            story.append(Spacer(1, 6))
        except Exception as e:
            print(f"Warning: found a logo file but couldn't load it ({e}) -- skipping.")

    story.append(Paragraph("Oregon Baseball - Weekly Summer League Report", title_style))
    story.append(Paragraph(f"Week ending {week_end.strftime('%B %d, %Y')}", subtitle_style))
    story.append(Spacer(1, 12))

    story.append(Paragraph("Hitters", section_style))
    hitting_data = _hitting_table_data(report)
    if len(hitting_data) > 1:
        story.append(_styled_table(hitting_data))
    else:
        story.append(Paragraph("No hitting data available this week.", styles["Normal"]))

    story.append(Paragraph("Pitchers", section_style))
    pitching_data = _pitching_table_data(report)
    if len(pitching_data) > 1:
        story.append(_styled_table(pitching_data))
    else:
        story.append(Paragraph("No pitching data available this week.", styles["Normal"]))

    doc.build(story)
    print(f"PDF report saved to: {output_path}")


if __name__ == "__main__":
    from db.connection import get_db_connection

    conn = get_db_connection()
    today = date.today()
    output_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "output_reports")
    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, f"weekly_report_{today.isoformat()}.pdf")

    generate_pdf_report(conn, output_path, week_end=today)
    conn.close()
