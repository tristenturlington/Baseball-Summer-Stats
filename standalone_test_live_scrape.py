"""
Standalone sanity check: scrapes Hudson Carvalho's REAL page on
arroyosecosaints.com and prints the result. No database needed -- this
just proves the scraper works against the live site before you wire it
into anything else.

Run with:
    py standalone_test_live_scrape.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scrapers.presto_scraper import PrestoSportsScraper

HUDSON_URL = "https://www.arroyosecosaints.com/sports/bsb/2026/players/hudsoncarvalhojo0k"

print(f"Fetching {HUDSON_URL} ...")
scraper = PrestoSportsScraper()

print("\n=== Pitching game log (individual games) ===")
try:
    games = scraper.scrape_pitching_game_log(HUDSON_URL)
    if not games:
        print("No games returned -- either he hasn't pitched, or the table wasn't found "
              "(check the site manually to see which).")
    for g in games:
        print(g)
except Exception as e:
    print(f"ERROR: {e}")

print("\n=== Season totals (copied verbatim from site's Career/Total row) ===")
try:
    season = scraper.scrape_season_pitching_totals(HUDSON_URL)
    print(season if season else "No season totals found -- table structure may have changed.")
except Exception as e:
    print(f"ERROR: {e}")

print("\nIf both sections above show real data matching what you see on the live page, "
      "the scraper is confirmed working end-to-end against the real site.")
