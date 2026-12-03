"""
Renders the season report (from season_report.py) into a clean, simple
PDF: one table for hitters, one for pitchers, title above, logo top
right, only white/black/BYU-blue used anywhere.

Run with:
    py generate_report.py

Requires:
    pip install reportlab beautifulsoup4 requests
    (playwright + chromium only needed if any active player uses the
    wix_waves platform -- see README)
"""

import os
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, PageBreak
from reportlab.lib.enums import TA_LEFT

from season_report import build_season_report

BYU_BLUE = colors.HexColor("#0062B8")
BLACK = colors.black
WHITE = colors.white

HERE = os.path.dirname(os.path.abspath(__file__))
LOGO_PATH = os.path.join(HERE, "assets", "logo.png")
DEFAULT_ROSTER_CSV = os.path.join(HERE, "db", "players_seed.csv")
DEFAULT_OUTPUT_PATH = os.path.join(HERE, "output_reports", "season_stats_report.pdf")


def _fmt(val, decimals=None, default="--"):
    if val is None:
        return default
    if decimals is not None:
        try:
            return f"{val:.{decimals}f}"
        except (TypeError, ValueError):
            return default
    return str(val)


def _hitting_table(hitters: list[dict]) -> Table:
    header = ["Player", "Team", "League", "G", "AB", "H", "2B", "3B", "HR", "RBI", "BB", "SO", "AVG"]
    rows = [header]
    for h in sorted(hitters, key=lambda x: x["name"]):
        avg = _fmt(h.get("AVG"), decimals=3)
        rows.append([
            h["name"], h["team"], h.get("league", ""), _fmt(h.get("G")), _fmt(h.get("AB")), _fmt(h.get("H")),
            _fmt(h.get("2B")), _fmt(h.get("3B")), _fmt(h.get("HR")), _fmt(h.get("RBI")),
            _fmt(h.get("BB")), _fmt(h.get("SO")), avg,
        ])
    return _styled_table(rows, first_col_width=1.4 * inch, second_col_width=1.6 * inch, third_col_width=0.9 * inch)


def _pitching_table(pitchers: list[dict]) -> Table:
    header = ["Player", "Team", "League", "W", "L", "ERA", "IP", "H", "R", "ER", "HR", "HB", "BB", "SO", "WHIP", "Opp. AVG"]
    rows = [header]
    for p in sorted(pitchers, key=lambda x: x["name"]):
        era = _fmt(p.get("ERA"), decimals=2)

        # If a pitcher has recorded innings but the site didn't return a
        # WHIP/opponent-AVG figure, and they've allowed 0 hits (and 0 walks,
        # for WHIP), the real value is mathematically 0 -- 0 hits divided by
        # any number of at-bats is 0.000 -- not unknown. Confirmed real
        # case: Josh Hollis and Trey Thompson, both with 0 H allowed over
        # real recorded innings, were showing "--" instead of "0.000".
        ip_display = p.get("IP_display")
        has_recorded_innings = ip_display not in (None, "", "0.0", "-", "--")
        h_allowed = p.get("H")
        bb_allowed = p.get("BB")

        whip_val = p.get("WHIP")
        if whip_val is None and has_recorded_innings and h_allowed == 0 and bb_allowed == 0:
            whip_val = 0.0
        whip = _fmt(whip_val, decimals=3)

        avg_val = p.get("AVG")
        if avg_val is None and has_recorded_innings and h_allowed == 0:
            avg_val = 0.0
        avg = _fmt(avg_val, decimals=3)

        rows.append([
            p["name"], p["team"], p.get("league", ""), _fmt(p.get("W")), _fmt(p.get("L")), era,
            _fmt(ip_display), _fmt(h_allowed), _fmt(p.get("R")), _fmt(p.get("ER")),
            _fmt(p.get("HR")), _fmt(p.get("HB")), _fmt(bb_allowed), _fmt(p.get("SO")),
            whip, avg,
        ])
    # W, L, ERA, IP, H, R, ER, HR, HB, BB, SO, WHIP, Opp. AVG -- last two headers
    # are wider text than the rest, so they get proportionally more column width.
    col_weights = [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1.3, 1.4]
    return _styled_table(rows, first_col_width=1.2 * inch, second_col_width=1.4 * inch,
                          third_col_width=0.8 * inch, col_weights=col_weights)


def _styled_table(rows: list, first_col_width, second_col_width, third_col_width=None, col_weights=None) -> Table:
    fixed_width = first_col_width + second_col_width + (third_col_width or 0)
    n_fixed_cols = 3 if third_col_width else 2
    n_data_cols = len(rows[0]) - n_fixed_cols
    remaining_width = 9.5 * inch - fixed_width
    if col_weights is None:
        col_weights = [1.0] * n_data_cols
    total_weight = sum(col_weights)
    data_col_widths = [remaining_width * (w / total_weight) for w in col_weights]
    col_widths = ([first_col_width, second_col_width] +
                  ([third_col_width] if third_col_width else []) + data_col_widths)
    left_align_end = n_fixed_cols - 1  # last fixed (text) column index

    table = Table(rows, colWidths=col_widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BYU_BLUE),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("TEXTCOLOR", (0, 1), (-1, -1), BLACK),
        ("BACKGROUND", (0, 1), (-1, -1), WHITE),
        ("GRID", (0, 0), (-1, -1), 0.75, BLACK),
        ("ALIGN", (n_fixed_cols, 0), (-1, -1), "CENTER"),
        ("ALIGN", (0, 0), (left_align_end, -1), "LEFT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return table


def _title_with_logo(title_text: str, title_style):
    """Builds the title (left) + logo (right) header row, reused for both
    the hitters page and the pitchers page."""
    title_para = Paragraph(title_text, title_style)
    if not os.path.exists(LOGO_PATH):
        return title_para

    # Preserve the logo's real aspect ratio instead of forcing it into a
    # square box (which was squishing non-square logos). Height is fixed;
    # width is derived from the image's actual dimensions.
    from PIL import Image as PILImage
    with PILImage.open(LOGO_PATH) as img:
        img_w, img_h = img.size
    target_height = 0.8 * inch
    target_width = target_height * (img_w / img_h)
    logo = Image(LOGO_PATH, width=target_width, height=target_height)

    header_row = Table([[title_para, logo]], colWidths=[8.2 * inch, 1.3 * inch])
    header_row.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (1, 0), (1, 0), "RIGHT"),
    ]))
    return header_row


def generate_pdf(report: dict, output_path: str):
    output_dir = os.path.dirname(output_path)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)

    doc = SimpleDocTemplate(output_path, pagesize=landscape(letter),
                             topMargin=0.5 * inch, bottomMargin=0.5 * inch,
                             leftMargin=0.5 * inch, rightMargin=0.5 * inch)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("Title", parent=styles["Title"], fontName="Helvetica-Bold",
                                  fontSize=20, textColor=BLACK, alignment=TA_LEFT)

    story = []

    # Page 1: Hitters
    story.append(_title_with_logo("BYU Baseball Hitters Summer League Stats", title_style))
    story.append(Spacer(1, 16))
    story.append(_hitting_table(report["hitters"]))

    # Page 2: Pitchers
    story.append(PageBreak())
    story.append(_title_with_logo("BYU Baseball Pitchers Summer League Stats", title_style))
    story.append(Spacer(1, 16))
    story.append(_pitching_table(report["pitchers"]))

    doc.build(story)
    print(f"Report saved to: {output_path}")


if __name__ == "__main__":
    report = build_season_report(DEFAULT_ROSTER_CSV)
    generate_pdf(report, DEFAULT_OUTPUT_PATH)
