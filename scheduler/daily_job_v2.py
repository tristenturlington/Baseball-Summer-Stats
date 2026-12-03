"""
Daily job v2 -- handles two different platform types side by side:

  platform = 'prestosports' -> scrape per-game log rows (hitting_game_log /
      pitching_game_log) + season totals (season_totals_current), one
      HTTP request per player page, no browser needed.

  platform = 'wix_waves' -> render the shared stats page ONCE with
      Playwright (all players are on one page), then match each player
      by name and insert today's cumulative snapshot
      (hitting_snapshot_daily / pitching_snapshot_daily).

Run daily via cron:
    0 6 * * * python3 scheduler/daily_job_v2.py >> /var/log/summer_stats.log 2>&1
"""

from datetime import date
import logging

from db.connection import get_db_connection
from scrapers.presto_scraper import PrestoSportsScraper
from scrapers.waves_scraper import WavesScraper

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("daily_job_v2")

presto = PrestoSportsScraper()
waves = WavesScraper()


def get_active_players(conn):
    with conn.cursor() as cur:
        cur.execute("""
            SELECT player_id, name, position_type, platform, source_url
            FROM players WHERE active = TRUE
        """)
        return cur.fetchall()


# --------------------------------------------------------------------
# PrestoSports path: per-game upserts + season totals refresh
# --------------------------------------------------------------------

def upsert_hitting_games(conn, player_id, games):
    with conn.cursor() as cur:
        for g in games:
            cur.execute("""
                INSERT INTO hitting_game_log
                    (player_id, game_date, opponent, G, AB, H, "2B", "3B", HR, RBI, BB, SO)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (player_id, game_date) DO UPDATE SET
                    opponent=EXCLUDED.opponent, G=EXCLUDED.G, AB=EXCLUDED.AB, H=EXCLUDED.H,
                    "2B"=EXCLUDED."2B", "3B"=EXCLUDED."3B", HR=EXCLUDED.HR, RBI=EXCLUDED.RBI,
                    BB=EXCLUDED.BB, SO=EXCLUDED.SO, scraped_at=NOW()
            """, (player_id, g["game_date"], g["opponent"], g["G"], g["AB"], g["H"],
                  g["2B"], g["3B"], g["HR"], g["RBI"], g["BB"], g["SO"]))
    conn.commit()


def upsert_pitching_games(conn, player_id, games):
    with conn.cursor() as cur:
        for g in games:
            cur.execute("""
                INSERT INTO pitching_game_log
                    (player_id, game_date, opponent, W, L, IP_outs, H, R, ER, HR, BB, SO)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (player_id, game_date) DO UPDATE SET
                    opponent=EXCLUDED.opponent, W=EXCLUDED.W, L=EXCLUDED.L,
                    IP_outs=EXCLUDED.IP_outs, H=EXCLUDED.H, R=EXCLUDED.R, ER=EXCLUDED.ER,
                    HR=EXCLUDED.HR, BB=EXCLUDED.BB, SO=EXCLUDED.SO, scraped_at=NOW()
            """, (player_id, g["game_date"], g["opponent"], g["W"], g["L"], g["IP_outs"],
                  g["H"], g["R"], g["ER"], g["HR"], g["BB"], g["SO"]))
    conn.commit()


def upsert_season_totals(conn, player_id, stat_type, totals):
    with conn.cursor() as cur:
        if stat_type == "hitting":
            cur.execute("""
                INSERT INTO season_totals_current (player_id, stat_type, G, AB, H, "2B", "3B", HR, RBI, BB, SO, AVG)
                VALUES (%s,'hitting',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (player_id, stat_type) DO UPDATE SET
                    G=EXCLUDED.G, AB=EXCLUDED.AB, H=EXCLUDED.H, "2B"=EXCLUDED."2B",
                    "3B"=EXCLUDED."3B", HR=EXCLUDED.HR, RBI=EXCLUDED.RBI, BB=EXCLUDED.BB,
                    SO=EXCLUDED.SO, AVG=EXCLUDED.AVG, updated_at=NOW()
            """, (player_id, totals["G"], totals["AB"], totals["H"], totals["2B"], totals["3B"],
                  totals["HR"], totals["RBI"], totals["BB"], totals["SO"], totals["AVG"]))
        else:
            cur.execute("""
                INSERT INTO season_totals_current (player_id, stat_type, W, L, IP_display, H, R, ER, HR, BB, SO, ERA, WHIP)
                VALUES (%s,'pitching',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (player_id, stat_type) DO UPDATE SET
                    W=EXCLUDED.W, L=EXCLUDED.L, IP_display=EXCLUDED.IP_display, H=EXCLUDED.H,
                    R=EXCLUDED.R, ER=EXCLUDED.ER, HR=EXCLUDED.HR, BB=EXCLUDED.BB, SO=EXCLUDED.SO,
                    ERA=EXCLUDED.ERA, WHIP=EXCLUDED.WHIP, updated_at=NOW()
            """, (player_id, totals["W"], totals["L"], totals["IP_display"], totals["H"],
                  totals["R"], totals["ER"], totals["HR"], totals["BB"], totals["SO"],
                  totals["ERA"], totals["WHIP"]))
    conn.commit()


def run_prestosports_player(conn, player_id, position_type, source_url):
    if position_type in ("hitter", "both"):
        games = presto.scrape_hitting_game_log(source_url)
        upsert_hitting_games(conn, player_id, games)
        season = presto.scrape_season_hitting_totals(source_url)
        if season:
            upsert_season_totals(conn, player_id, "hitting", season)
    if position_type in ("pitcher", "both"):
        games = presto.scrape_pitching_game_log(source_url)
        upsert_pitching_games(conn, player_id, games)
        season = presto.scrape_season_pitching_totals(source_url)
        if season:
            upsert_season_totals(conn, player_id, "pitching", season)


# --------------------------------------------------------------------
# Waves (Wix) path: one page render covers every player on the roster
# --------------------------------------------------------------------

def upsert_hitting_snapshot(conn, player_id, snap, today):
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO hitting_snapshot_daily
                (player_id, snapshot_date, G, AB, H, "2B", "3B", HR, RBI, BB, SO, AVG)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (player_id, snapshot_date) DO UPDATE SET
                G=EXCLUDED.G, AB=EXCLUDED.AB, H=EXCLUDED.H, "2B"=EXCLUDED."2B",
                "3B"=EXCLUDED."3B", HR=EXCLUDED.HR, RBI=EXCLUDED.RBI, BB=EXCLUDED.BB,
                SO=EXCLUDED.SO, AVG=EXCLUDED.AVG, scraped_at=NOW()
        """, (player_id, today, snap.G, snap.AB, snap.H, snap.doubles, snap.triples,
              snap.HR, snap.RBI, snap.BB, snap.SO, snap.AVG))
    conn.commit()


def upsert_pitching_snapshot(conn, player_id, snap, today):
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO pitching_snapshot_daily
                (player_id, snapshot_date, W, L, IP_outs, H, R, ER, HR, HB, BB, SO, ERA, WHIP, AVG)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (player_id, snapshot_date) DO UPDATE SET
                W=EXCLUDED.W, L=EXCLUDED.L, IP_outs=EXCLUDED.IP_outs, H=EXCLUDED.H,
                R=EXCLUDED.R, ER=EXCLUDED.ER, HR=EXCLUDED.HR, HB=EXCLUDED.HB, BB=EXCLUDED.BB,
                SO=EXCLUDED.SO, ERA=EXCLUDED.ERA, WHIP=EXCLUDED.WHIP, AVG=EXCLUDED.AVG, scraped_at=NOW()
        """, (player_id, today, snap.W, snap.L, snap.ip_outs, snap.H, snap.R, snap.ER,
              snap.HR, snap.HB, snap.BB, snap.SO, snap.ERA, snap.WHIP, snap.AVG))
    conn.commit()


def run_waves_players(conn, waves_players, today):
    """waves_players: list of (player_id, name, position_type) tuples for
    every active player whose platform is 'wix_waves'. One page render
    serves all of them."""
    hitters = waves.scrape_all_hitters()
    pitchers = waves.scrape_all_pitchers()

    for player_id, name, position_type in waves_players:
        if position_type in ("hitter", "both"):
            snap = hitters.get(name)
            if snap:
                upsert_hitting_snapshot(conn, player_id, snap, today)
            else:
                logger.warning(f"'{name}' not found on Waves hitting table today")
        if position_type in ("pitcher", "both"):
            snap = pitchers.get(name)
            if snap:
                upsert_pitching_snapshot(conn, player_id, snap, today)
            else:
                logger.warning(f"'{name}' not found on Waves pitching table today")


# --------------------------------------------------------------------

def run():
    today = date.today()
    conn = get_db_connection()
    players = get_active_players(conn)

    waves_players = []

    for player_id, name, position_type, platform, source_url in players:
        try:
            if platform == "prestosports":
                run_prestosports_player(conn, player_id, position_type, source_url)
                logger.info(f"Scraped {name} (PrestoSports) OK")
            elif platform == "wix_waves":
                waves_players.append((player_id, name, position_type))
            else:
                logger.warning(f"Unknown platform '{platform}' for player {name} -- skipping")
        except Exception as e:
            logger.error(f"FAILED scraping {name}: {e}")

    if waves_players:
        try:
            run_waves_players(conn, waves_players, today)
            logger.info(f"Scraped {len(waves_players)} Waves players OK")
        except Exception as e:
            logger.error(f"FAILED Waves batch scrape: {e}")

    conn.close()
    logger.info("Daily scrape run complete.")


if __name__ == "__main__":
    run()
