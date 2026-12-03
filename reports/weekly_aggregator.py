"""
Weekly aggregator.

For each player, produces a dict with two halves:
  - "season": copied straight from today's snapshot (AVG/ERA/WHIP already
    calculated by the league site - no math needed).
  - "this_week": derived by subtracting last week's snapshot from
    today's snapshot, then calculating AVG/ERA/WHIP from THAT delta
    (this is the one place rate-stat math is unavoidable, since no
    league site publishes a "past 7 days" line).

If a player has no snapshot from 7 days ago (e.g. just joined), we fall
back to their earliest available snapshot within the window so the
report doesn't 500 out.
"""

from datetime import date, timedelta
from utils.innings import outs_to_ip_string, outs_to_innings_decimal, ip_string_to_outs


def _get_snapshot_on_or_before(conn, table, player_id, target_date):
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT * FROM {table}
            WHERE player_id = %s AND snapshot_date <= %s
            ORDER BY snapshot_date DESC
            LIMIT 1
        """, (player_id, target_date))
        return cur.fetchone()


def weekly_hitting_line(conn, player_id, week_end=None):
    week_end = week_end or date.today()
    week_start = week_end - timedelta(days=7)

    end_snap = _get_snapshot_on_or_before(conn, "hitting_snapshot_daily", player_id, week_end)
    start_snap = _get_snapshot_on_or_before(conn, "hitting_snapshot_daily", player_id, week_start)

    if end_snap is None:
        return None  # no data at all for this player yet

    # column order matches schema: id, player_id, snapshot_date, G, AB, H, 2B, 3B, HR, RBI, BB, SO, AVG, scraped_at
    _, _, _, e_g, e_ab, e_h, e_2b, e_3b, e_hr, e_rbi, e_bb, e_so, e_avg, _ = end_snap

    if start_snap is None:
        s_g = s_ab = s_h = s_2b = s_3b = s_hr = s_rbi = s_bb = s_so = 0
    else:
        _, _, _, s_g, s_ab, s_h, s_2b, s_3b, s_hr, s_rbi, s_bb, s_so, _, _ = start_snap

    week_ab = e_ab - s_ab
    week_h = e_h - s_h
    week_avg = round(week_h / week_ab, 3) if week_ab > 0 else None

    return {
        "this_week": {
            "G": e_g - s_g, "AB": week_ab, "H": week_h,
            "2B": e_2b - s_2b, "3B": e_3b - s_3b, "HR": e_hr - s_hr,
            "RBI": e_rbi - s_rbi, "BB": e_bb - s_bb, "SO": e_so - s_so,
            "AVG": week_avg,
        },
        "season": {
            "G": e_g, "AB": e_ab, "H": e_h, "2B": e_2b, "3B": e_3b,
            "HR": e_hr, "RBI": e_rbi, "BB": e_bb, "SO": e_so,
            "AVG": float(e_avg) if e_avg is not None else None,  # copied straight from site
        },
    }


def weekly_pitching_line(conn, player_id, week_end=None):
    week_end = week_end or date.today()
    week_start = week_end - timedelta(days=7)

    end_snap = _get_snapshot_on_or_before(conn, "pitching_snapshot_daily", player_id, week_end)
    start_snap = _get_snapshot_on_or_before(conn, "pitching_snapshot_daily", player_id, week_start)

    if end_snap is None:
        return None

    # id, player_id, snapshot_date, W, L, IP_outs, H, R, ER, HR, HB, BB, SO, ERA, WHIP, AVG, scraped_at
    _, _, _, e_w, e_l, e_outs, e_h, e_r, e_er, e_hr, e_hb, e_bb, e_so, e_era, e_whip, e_avg, _ = end_snap

    if start_snap is None:
        s_w = s_l = s_outs = s_h = s_r = s_er = s_hr = s_hb = s_bb = s_so = 0
    else:
        _, _, _, s_w, s_l, s_outs, s_h, s_r, s_er, s_hr, s_hb, s_bb, s_so, _, _, _, _ = start_snap

    week_outs = e_outs - s_outs
    week_er = e_er - s_er
    week_bb = e_bb - s_bb
    week_h = e_h - s_h

    week_innings_decimal = outs_to_innings_decimal(week_outs)
    week_era = round((week_er * 9) / week_innings_decimal, 2) if week_innings_decimal > 0 else None
    week_whip = round((week_bb + week_h) / week_innings_decimal, 3) if week_innings_decimal > 0 else None
    # Note: weekly opponents' AVG is intentionally omitted here -- it requires
    # at-bats-against, which isn't derivable from these columns alone (see
    # earlier discussion). Season AVG below is fine since it's copied as-is.

    return {
        "this_week": {
            "W": e_w - s_w, "L": e_l - s_l,
            "IP": outs_to_ip_string(week_outs),
            "H": week_h, "R": e_r - s_r, "ER": week_er,
            "HR": e_hr - s_hr, "HB": e_hb - s_hb, "BB": week_bb, "SO": e_so - s_so,
            "ERA": week_era, "WHIP": week_whip,
        },
        "season": {
            "W": e_w, "L": e_l, "IP": outs_to_ip_string(e_outs),
            "H": e_h, "R": e_r, "ER": e_er, "HR": e_hr, "HB": e_hb,
            "BB": e_bb, "SO": e_so,
            "ERA": float(e_era) if e_era is not None else None,     # copied straight from site
            "WHIP": float(e_whip) if e_whip is not None else None, # copied straight from site
            "AVG": float(e_avg) if e_avg is not None else None,    # copied straight from site
        },
    }


def weekly_hitting_line_presto(conn, player_id, week_end=None):
    """PrestoSports path: real per-game rows, so 'this week' is just a
    sum over game_date in range -- no delta/subtraction needed. Season
    line is copied straight from season_totals_current (site's own
    Career/Total row)."""
    week_end = week_end or date.today()
    week_start = week_end - timedelta(days=7)

    with conn.cursor() as cur:
        cur.execute("""
            SELECT COALESCE(SUM(G),0), COALESCE(SUM(AB),0), COALESCE(SUM(H),0),
                   COALESCE(SUM("2B"),0), COALESCE(SUM("3B"),0), COALESCE(SUM(HR),0),
                   COALESCE(SUM(RBI),0), COALESCE(SUM(BB),0), COALESCE(SUM(SO),0)
            FROM hitting_game_log
            WHERE player_id = %s AND game_date BETWEEN %s AND %s
        """, (player_id, week_start, week_end))
        g, ab, h, doubles, triples, hr, rbi, bb, so = cur.fetchone()

        cur.execute("""
            SELECT G, AB, H, "2B", "3B", HR, RBI, BB, SO, AVG
            FROM season_totals_current WHERE player_id = %s AND stat_type = 'hitting'
        """, (player_id,))
        season_row = cur.fetchone()

    week_avg = round(h / ab, 3) if ab > 0 else None
    season = None
    if season_row:
        s_g, s_ab, s_h, s_2b, s_3b, s_hr, s_rbi, s_bb, s_so, s_avg = season_row
        season = {"G": s_g, "AB": s_ab, "H": s_h, "2B": s_2b, "3B": s_3b, "HR": s_hr,
                  "RBI": s_rbi, "BB": s_bb, "SO": s_so,
                  "AVG": float(s_avg) if s_avg is not None else None}  # copied straight from site

    return {
        "this_week": {"G": g, "AB": ab, "H": h, "2B": doubles, "3B": triples, "HR": hr,
                      "RBI": rbi, "BB": bb, "SO": so, "AVG": week_avg},
        "season": season,
    }


def weekly_pitching_line_presto(conn, player_id, week_end=None):
    week_end = week_end or date.today()
    week_start = week_end - timedelta(days=7)

    with conn.cursor() as cur:
        cur.execute("""
            SELECT COALESCE(SUM(W),0), COALESCE(SUM(L),0), COALESCE(SUM(IP_outs),0),
                   COALESCE(SUM(H),0), COALESCE(SUM(R),0), COALESCE(SUM(ER),0),
                   COALESCE(SUM(HR),0), COALESCE(SUM(BB),0), COALESCE(SUM(SO),0)
            FROM pitching_game_log
            WHERE player_id = %s AND game_date BETWEEN %s AND %s
        """, (player_id, week_start, week_end))
        w, l, outs, h, r, er, hr, bb, so = cur.fetchone()

        cur.execute("""
            SELECT W, L, IP_display, H, R, ER, HR, BB, SO, ERA, WHIP
            FROM season_totals_current WHERE player_id = %s AND stat_type = 'pitching'
        """, (player_id,))
        season_row = cur.fetchone()

    innings_decimal = outs_to_innings_decimal(outs)
    week_era = round((er * 9) / innings_decimal, 2) if innings_decimal > 0 else None
    week_whip = round((bb + h) / innings_decimal, 3) if innings_decimal > 0 else None

    season = None
    if season_row:
        s_w, s_l, s_ip_display, s_h, s_r, s_er, s_hr, s_bb, s_so, s_era, s_whip = season_row
        season = {"W": s_w, "L": s_l, "IP": s_ip_display, "H": s_h, "R": s_r, "ER": s_er,
                  "HR": s_hr, "BB": s_bb, "SO": s_so,
                  "ERA": float(s_era) if s_era is not None else None,     # copied straight from site
                  "WHIP": float(s_whip) if s_whip is not None else None} # copied straight from site

    return {
        "this_week": {"W": w, "L": l, "IP": outs_to_ip_string(outs), "H": h, "R": r,
                      "ER": er, "HR": hr, "BB": bb, "SO": so, "ERA": week_era, "WHIP": week_whip},
        "season": season,
    }


def _merge_hitting_lines(line_a: dict, line_b: dict) -> dict:
    """Combine two teams' hitting lines for the same player. Unlike the
    single-team case, season AVG can't just be copied from one site here
    -- there's no single source with the "true" combined total, so it's
    calculated from the summed H/AB across both teams instead."""
    def sum_period(a, b):
        keys = ["G", "AB", "H", "2B", "3B", "HR", "RBI", "BB", "SO"]
        merged = {k: (a.get(k) or 0) + (b.get(k) or 0) for k in keys}
        merged["AVG"] = round(merged["H"] / merged["AB"], 3) if merged["AB"] > 0 else None
        return merged

    return {
        "this_week": sum_period(line_a["this_week"], line_b["this_week"]),
        "season": sum_period(line_a["season"] or {}, line_b["season"] or {}),
    }


def _merge_pitching_lines(line_a: dict, line_b: dict) -> dict:
    """Same idea for pitching -- ERA/WHIP recalculated from combined
    ER/BB/H/outs rather than copied from either team alone."""
    def sum_period(a, b):
        keys = ["W", "L", "H", "R", "ER", "HR", "BB", "SO"]
        merged = {k: (a.get(k) or 0) + (b.get(k) or 0) for k in keys}
        outs_a = ip_string_to_outs(a.get("IP", "0.0")) if a.get("IP") else 0
        outs_b = ip_string_to_outs(b.get("IP", "0.0")) if b.get("IP") else 0
        total_outs = outs_a + outs_b
        merged["IP"] = outs_to_ip_string(total_outs)
        innings_decimal = outs_to_innings_decimal(total_outs)
        merged["ERA"] = round((merged["ER"] * 9) / innings_decimal, 2) if innings_decimal > 0 else None
        merged["WHIP"] = round((merged["BB"] + merged["H"]) / innings_decimal, 3) if innings_decimal > 0 else None
        return merged

    return {
        "this_week": sum_period(line_a["this_week"], line_b["this_week"]),
        "season": sum_period(line_a["season"] or {}, line_b["season"] or {}),
    }


def build_weekly_report(conn, week_end=None):
    """Returns {player_name: {...}} for every active player, hitters and
    pitchers alike, routing to the right aggregation path based on which
    platform their team's site uses. Players who appear on MULTIPLE rows
    under the same name (e.g. a dual-team player like Dom Longo) get their
    stats combined into one merged entry rather than the later row
    silently overwriting the earlier one."""
    week_end = week_end or date.today()
    report = {}

    with conn.cursor() as cur:
        cur.execute("""
            SELECT player_id, name, position_type, summer_team, platform
            FROM players WHERE active = TRUE
        """)
        players = cur.fetchall()

    for player_id, name, position_type, team, platform in players:
        if platform == "prestosports":
            hitting = weekly_hitting_line_presto(conn, player_id, week_end) if position_type in ("hitter", "both") else None
            pitching = weekly_pitching_line_presto(conn, player_id, week_end) if position_type in ("pitcher", "both") else None
        else:
            hitting = weekly_hitting_line(conn, player_id, week_end) if position_type in ("hitter", "both") else None
            pitching = weekly_pitching_line(conn, player_id, week_end) if position_type in ("pitcher", "both") else None

        if name not in report:
            report[name] = {
                "team": team, "position_type": position_type,
                "hitting": hitting, "pitching": pitching,
            }
        else:
            # Same player, second team row (e.g. Dom Longo) -- merge instead of overwrite.
            existing = report[name]
            existing["team"] = f"{existing['team']} / {team}"
            if hitting and existing.get("hitting"):
                existing["hitting"] = _merge_hitting_lines(existing["hitting"], hitting)
            elif hitting:
                existing["hitting"] = hitting
            if pitching and existing.get("pitching"):
                existing["pitching"] = _merge_pitching_lines(existing["pitching"], pitching)
            elif pitching:
                existing["pitching"] = pitching

    return report
