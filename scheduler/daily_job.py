"""
Daily job: run every active player through their league's scraper,
insert today's snapshot. Meant to be triggered by cron once a day,
e.g.:

    0 6 * * * /usr/bin/python3 /path/to/scheduler/daily_job.py >> /var/log/summer_stats.log 2>&1

Design goals:
  - One player/site failing should not stop the whole run.
  - Every run is logged to scrape_log so a broken adapter is visible,
    not silent.
  - Idempotent: re-running same day overwrites today's snapshot
    (ON CONFLICT DO UPDATE) rather than erroring or duplicating.
"""

from datetime import date
import logging

from db.connection import get_db_connection  # your existing DB helper
from scrapers.example_scraper import ExampleLeagueScraper
# from scrapers.capecod_scraper import CapeCodScraper
# from scrapers.northwoods_scraper import NorthwoodsScraper

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("daily_job")

# Map league name (as stored in players.league) -> scraper instance
SCRAPERS = {
    "Example League": ExampleLeagueScraper(),
    # "Cape Cod": CapeCodScraper(),
    # "Northwoods": NorthwoodsScraper(),
}


def get_active_players(conn):
    with conn.cursor() as cur:
        cur.execute("""
            SELECT player_id, name, position_type, league, source_url
            FROM players
            WHERE active = TRUE
        """)
        return cur.fetchall()


def upsert_hitting_snapshot(conn, player_id, snap, today):
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO hitting_snapshot_daily
                (player_id, snapshot_date, G, AB, H, "2B", "3B", HR, RBI, BB, SO, AVG)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (player_id, snapshot_date) DO UPDATE SET
                G = EXCLUDED.G, AB = EXCLUDED.AB, H = EXCLUDED.H,
                "2B" = EXCLUDED."2B", "3B" = EXCLUDED."3B", HR = EXCLUDED.HR,
                RBI = EXCLUDED.RBI, BB = EXCLUDED.BB, SO = EXCLUDED.SO,
                AVG = EXCLUDED.AVG, scraped_at = NOW()
        """, (player_id, today, snap.G, snap.AB, snap.H, snap.doubles,
              snap.triples, snap.HR, snap.RBI, snap.BB, snap.SO, snap.AVG))
    conn.commit()


def upsert_pitching_snapshot(conn, player_id, snap, today):
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO pitching_snapshot_daily
                (player_id, snapshot_date, W, L, IP_outs, H, R, ER, HR, HB, BB, SO, ERA, WHIP, AVG)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (player_id, snapshot_date) DO UPDATE SET
                W = EXCLUDED.W, L = EXCLUDED.L, IP_outs = EXCLUDED.IP_outs,
                H = EXCLUDED.H, R = EXCLUDED.R, ER = EXCLUDED.ER, HR = EXCLUDED.HR,
                HB = EXCLUDED.HB, BB = EXCLUDED.BB, SO = EXCLUDED.SO,
                ERA = EXCLUDED.ERA, WHIP = EXCLUDED.WHIP, AVG = EXCLUDED.AVG,
                scraped_at = NOW()
        """, (player_id, today, snap.W, snap.L, snap.ip_outs, snap.H, snap.R,
              snap.ER, snap.HR, snap.HB, snap.BB, snap.SO, snap.ERA, snap.WHIP, snap.AVG))
    conn.commit()


def log_run(conn, league, status, ok_count, fail_count, error_detail, today):
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO scrape_log (league, run_date, status, players_ok, players_failed, error_detail)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (league, today, status, ok_count, fail_count, error_detail))
    conn.commit()


def run():
    today = date.today()
    conn = get_db_connection()
    players = get_active_players(conn)

    results_by_league = {}  # league -> {"ok": n, "failed": n, "errors": [...]}

    for player_id, name, position_type, league, source_url in players:
        scraper = SCRAPERS.get(league)
        stats = results_by_league.setdefault(league, {"ok": 0, "failed": 0, "errors": []})

        if scraper is None:
            logger.warning(f"No scraper registered for league '{league}' (player: {name})")
            stats["failed"] += 1
            stats["errors"].append(f"{name}: no scraper for league '{league}'")
            continue

        try:
            if position_type in ("hitter", "both"):
                snap = scraper.scrape_hitter(source_url)
                if snap:
                    upsert_hitting_snapshot(conn, player_id, snap, today)
            if position_type in ("pitcher", "both"):
                snap = scraper.scrape_pitcher(source_url)
                if snap:
                    upsert_pitching_snapshot(conn, player_id, snap, today)
            stats["ok"] += 1
            logger.info(f"Scraped {name} ({league}) OK")

        except Exception as e:
            stats["failed"] += 1
            stats["errors"].append(f"{name}: {e}")
            logger.error(f"FAILED scraping {name} ({league}): {e}")

    for league, stats in results_by_league.items():
        status = "success" if stats["failed"] == 0 else ("partial" if stats["ok"] > 0 else "failed")
        log_run(conn, league, status, stats["ok"], stats["failed"],
                "; ".join(stats["errors"]) if stats["errors"] else None, today)

    conn.close()
    logger.info("Daily scrape run complete.")


if __name__ == "__main__":
    run()
