"""
Renders the weekly report dict into an HTML email and sends it via
SendGrid. Swap the send_email() body for Mailgun/Postmark/SMTP if
you'd rather use one of those -- the HTML rendering logic stays the same
either way.
"""

import os
from datetime import date
from reports.weekly_aggregator import build_weekly_report


def _hitting_row(name, team, line):
    tw, season = line["this_week"], line["season"]
    return f"""
    <tr>
      <td>{name}</td><td>{team}</td>
      <td>{tw['AB']}-{tw['H']}, {tw['HR']} HR, {tw['RBI']} RBI, {tw['BB']} BB, {tw['SO']} K
          {"(.%03d)" % round((tw['AVG'] or 0)*1000) if tw['AVG'] is not None else "(no ABs)"}</td>
      <td>{season['AVG']:.3f} AVG, {season['HR']} HR, {season['RBI']} RBI ({season['AB']} AB)</td>
    </tr>"""


def _pitching_row(name, team, line):
    tw, season = line["this_week"], line["season"]
    tw_era = f"{tw['ERA']:.2f}" if tw['ERA'] is not None else "--"
    tw_whip = f"{tw['WHIP']:.3f}" if tw['WHIP'] is not None else "--"
    return f"""
    <tr>
      <td>{name}</td><td>{team}</td>
      <td>{tw['IP']} IP, {tw['ER']} ER, {tw['BB']} BB, {tw['SO']} K, ERA {tw_era}, WHIP {tw_whip}</td>
      <td>{season['ERA']:.2f} ERA, {season['WHIP']:.3f} WHIP, {season['IP']} IP</td>
    </tr>"""


def render_html_report(report: dict, week_end: date) -> str:
    hitting_rows, pitching_rows = [], []

    for name, entry in sorted(report.items()):
        team = entry.get("team") or ""
        if entry.get("hitting"):
            hitting_rows.append(_hitting_row(name, team, entry["hitting"]))
        if entry.get("pitching"):
            pitching_rows.append(_pitching_row(name, team, entry["pitching"]))

    return f"""
    <html><body style="font-family: Arial, sans-serif; font-size: 14px;">
      <h2>Weekly Summer League Report - week ending {week_end.strftime('%B %d, %Y')}</h2>

      <h3>Hitters</h3>
      <table border="1" cellpadding="6" cellspacing="0" style="border-collapse: collapse;">
        <tr style="background:#eee;"><th>Player</th><th>Team</th><th>This Week</th><th>Season</th></tr>
        {"".join(hitting_rows) if hitting_rows else "<tr><td colspan='4'>No hitting data</td></tr>"}
      </table>

      <h3 style="margin-top:24px;">Pitchers</h3>
      <table border="1" cellpadding="6" cellspacing="0" style="border-collapse: collapse;">
        <tr style="background:#eee;"><th>Player</th><th>Team</th><th>This Week</th><th>Season</th></tr>
        {"".join(pitching_rows) if pitching_rows else "<tr><td colspan='4'>No pitching data</td></tr>"}
      </table>
    </body></html>
    """


def send_email(html_body: str, subject: str, recipients: list[str]):
    """Sends via SendGrid. Set SENDGRID_API_KEY and FROM_EMAIL as env vars."""
    import sendgrid
    from sendgrid.helpers.mail import Mail

    sg = sendgrid.SendGridAPIClient(api_key=os.environ["SENDGRID_API_KEY"])
    message = Mail(
        from_email=os.environ["FROM_EMAIL"],
        to_emails=recipients,
        subject=subject,
        html_content=html_body,
    )
    response = sg.client.mail.send.post(request_body=message.get())
    if response.status_code >= 300:
        raise RuntimeError(f"SendGrid send failed: {response.status_code} {response.body}")


def run_weekly_email(conn, coach_emails: list[str]):
    today = date.today()
    report = build_weekly_report(conn, week_end=today)
    html = render_html_report(report, week_end=today)
    subject = f"Summer League Weekly Report - {today.strftime('%b %d, %Y')}"
    send_email(html, subject, coach_emails)


if __name__ == "__main__":
    from db.connection import get_db_connection
    conn = get_db_connection()
    coach_emails = os.environ.get("COACH_EMAILS", "").split(",")
    run_weekly_email(conn, [e.strip() for e in coach_emails if e.strip()])
    conn.close()
