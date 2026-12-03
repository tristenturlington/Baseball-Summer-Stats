"""
Live season-stats builder. No database -- every time this runs, it
scrapes each player's CURRENT season totals directly from their team's
site and returns a plain data structure. This is intentionally simple
since weekly tracking/history was scratched; only current season stats
matter now.

The core function `build_season_report()` returns plain dicts/lists,
kept separate from rendering (PDF vs. website JSON, etc.) so the same
data can feed either output later.

Usage:
    from season_report import build_season_report
    report = build_season_report("db/players_seed.csv")
    # report == {"hitters": [...], "pitchers": [...]}
"""

import csv
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scrapers.presto_scraper import PrestoSportsScraper
from scrapers.mlb_partner_scraper import MlbPartnerLeagueScraper
from scrapers.name_matching import find_best_match
from scrapers.northwoods_scraper import NorthwoodsScraper
# NOTE: WavesScraper is imported lazily inside _get_waves() below, NOT here --
# it needs Playwright installed, which shouldn't be required just to run
# players on the prestosports/mlb_partner platforms.

presto = PrestoSportsScraper()
mlb_partner = MlbPartnerLeagueScraper()
northwoods = NorthwoodsScraper()

# Waves needs Playwright and is only instantiated if actually needed
# (avoids requiring playwright installed just to run PrestoSports/MLB-partner players)
_waves_instance = None
_waves_hitters_cache = None
_waves_pitchers_cache = None


def _get_waves():
    global _waves_instance
    if _waves_instance is None:
        from scrapers.waves_scraper import WavesScraper
        _waves_instance = WavesScraper()
    return _waves_instance


def _fuzzy_lookup(cache: dict, roster_name: str):
    """Looks up roster_name in cache, falling back to fuzzy name matching
    (handles suffixes like 'Dominic Longo II' vs 'Dom Longo', nicknames
    like 'Jackson' vs 'Jax', etc.) if an exact match isn't found."""
    if roster_name in cache:
        return cache[roster_name]
    matched_key = find_best_match(roster_name, list(cache.keys()))
    if matched_key:
        return cache[matched_key]
    # Nothing matched at all -- show what WAS actually parsed, so we can
    # tell whether this is a name-format mismatch or the parsing itself
    # is still producing garbage/empty names.
    sample = list(cache.keys())[:8]
    print(f"    [diagnostic] Looking for '{roster_name}' -- {len(cache)} names were parsed from "
          f"this page. Sample of what WAS found: {sample}")
    return None


def _blank_hitter_row(name: str, team: str, league: str = "") -> dict:
    """A player who hasn't appeared in the scraped data yet (e.g. hasn't
    played a game this season) still gets a row in the report -- just
    with every stat blank, rather than being silently omitted."""
    return {"name": name, "team": team, "league": league, "G": None, "AB": None, "H": None,
            "2B": None, "3B": None, "HR": None, "RBI": None, "BB": None,
            "SO": None, "AVG": None}


def _blank_pitcher_row(name: str, team: str, league: str = "") -> dict:
    return {"name": name, "team": team, "league": league, "W": None, "L": None, "ERA": None,
            "IP_display": None, "H": None, "R": None, "ER": None, "HR": None,
            "HB": None, "BB": None, "SO": None, "WHIP": None, "AVG": None}


def load_manual_overrides(csv_path: str) -> dict:
    """Manual overrides let you type in a player's real stats directly,
    bypassing scraping entirely for that player -- a safety net for when
    a site is temporarily uncooperative (rate-limited, etc.) but you need
    a complete report anyway. Keyed by player name; if the file doesn't
    exist, returns an empty dict (no overrides, normal scraping for
    everyone)."""
    import os
    if not os.path.exists(csv_path):
        return {}
    with open(csv_path, newline="", encoding="utf-8") as f:
        return {row["name"].strip(): row for row in csv.DictReader(f) if row.get("name", "").strip()}


def _override_to_hitter_row(name: str, team: str, league: str, override: dict) -> dict:
    def _i(key):
        val = override.get(key, "").strip()
        if not val:
            return None
        try:
            return int(val)
        except ValueError:
            print(f"    Warning: override for '{name}', field '{key}' = {val!r} isn't a whole "
                  f"number -- leaving it blank rather than crashing. Double-check your columns "
                  f"line up in manual_overrides.csv.")
            return None

    def _f(key):
        val = override.get(key, "").strip()
        if not val:
            return None
        try:
            return float(val)
        except ValueError:
            print(f"    Warning: override for '{name}', field '{key}' = {val!r} isn't a number "
                  f"-- leaving it blank rather than crashing. Double-check your columns line up "
                  f"in manual_overrides.csv.")
            return None

    return {"name": name, "team": team, "league": league,
            "G": _i("G"), "AB": _i("AB"), "H": _i("H"), "2B": _i("2B"), "3B": _i("3B"),
            "HR": _i("HR"), "RBI": _i("RBI"), "BB": _i("BB"), "SO": _i("SO"), "AVG": _f("AVG")}


def _override_to_pitcher_row(name: str, team: str, league: str, override: dict) -> dict:
    def _i(key):
        val = override.get(key, "").strip()
        if not val:
            return None
        try:
            return int(val)
        except ValueError:
            print(f"    Warning: override for '{name}', field '{key}' = {val!r} isn't a whole "
                  f"number -- leaving it blank rather than crashing. Double-check your columns "
                  f"line up in manual_overrides.csv.")
            return None

    def _f(key):
        val = override.get(key, "").strip()
        if not val:
            return None
        try:
            return float(val)
        except ValueError:
            print(f"    Warning: override for '{name}', field '{key}' = {val!r} isn't a number "
                  f"-- leaving it blank rather than crashing. Double-check your columns line up "
                  f"in manual_overrides.csv.")
            return None

    return {"name": name, "team": team, "league": league,
            "W": _i("W"), "L": _i("L"), "ERA": _f("ERA"), "IP_display": override.get("IP", "").strip() or None,
            "H": _i("H"), "R": _i("R"), "ER": _i("ER"), "HR": _i("HR"), "HB": _i("HB"),
            "BB": _i("BB"), "SO": _i("SO"), "WHIP": _f("WHIP"), "AVG": _f("OPP_AVG")}


def _hitter_row_with_override_fallback(name: str, team: str, league: str, overrides: dict) -> dict:
    """Called only when scraping has already failed to find this player's
    stats -- checks for a manual override before giving up with a blank
    row. This means overrides are a pure safety net: they never block a
    successful scrape, they only kick in when scraping genuinely comes
    back empty."""
    if name in overrides:
        print(f"    '{name}' -- scraping found nothing, using manual override instead of blank row")
        return _override_to_hitter_row(name, team, league, overrides[name])
    return _blank_hitter_row(name, team, league)


def _pitcher_row_with_override_fallback(name: str, team: str, league: str, overrides: dict) -> dict:
    if name in overrides:
        print(f"    '{name}' -- scraping found nothing, using manual override instead of blank row")
        return _override_to_pitcher_row(name, team, league, overrides[name])
    return _blank_pitcher_row(name, team, league)


def load_roster(csv_path: str) -> list[dict]:
    with open(csv_path, newline="", encoding="utf-8") as f:
        return [row for row in csv.DictReader(f) if row.get("name", "").strip()]


def build_season_report(csv_path: str) -> dict:
    roster = load_roster(csv_path)
    hitters, pitchers = [], []

    overrides_path = os.path.join(os.path.dirname(csv_path), "manual_overrides.csv")
    overrides = load_manual_overrides(overrides_path)
    if overrides:
        print(f"Loaded {len(overrides)} manual override(s) from {overrides_path}")

    # Cache team-level scrapes so players sharing one team URL (mlb_partner,
    # wix_waves) only trigger one fetch each, not one per player.
    mlb_partner_hitting_cache = {}
    mlb_partner_pitching_cache = {}
    northwoods_hitting_cache = {}
    waves_hitters_cache = None
    waves_pitchers_cache = None

    for player in roster:
        name = player["name"]
        team = player["summer_team"]
        league = player.get("league", "")
        position_type = player["position_type"]
        platform = player["platform"]
        url = player.get("source_url", "").strip()

        if not url:
            print(f"'{name}' ({team}) -- no source_url set yet, adding blank row")
            if position_type in ("hitter", "both"):
                hitters.append(_hitter_row_with_override_fallback(name, team, league, overrides))
            if position_type in ("pitcher", "both"):
                pitchers.append(_pitcher_row_with_override_fallback(name, team, league, overrides))
            continue

        try:
            if platform == "prestosports":
                # Small delay to avoid tripping rate limits on sites like
                # wclstats.com, which appears to block rapid back-to-back
                # requests (confirmed: real-world run got blocked hitting
                # 5+ WCL player pages in quick succession).
                # Confirmed real-world evidence: wclstats.com is currently
                # site-wide rate-limited due to cumulative traffic (Connor
                # got the same block manually browsing in his own
                # browser). This delay was increased from 1.5s to give the
                # site's rate limiter meaningfully more breathing room --
                # slower is better than continuing to hammer a site that's
                # already telling us it's overloaded.
                time.sleep(5)
                if position_type in ("hitter", "both"):
                    stats, had_error = None, False
                    try:
                        stats = presto.scrape_season_hitting_totals(url)
                    except Exception as e:
                        print(f"'{name}' -- error fetching hitting totals ({e}) -- adding blank row")
                        had_error = True
                    if stats:
                        hitters.append({"name": name, "team": team, "league": league, **stats})
                    else:
                        if not had_error:
                            print(f"'{name}' -- no season hitting totals found at {url} -- adding blank row")
                        hitters.append(_hitter_row_with_override_fallback(name, team, league, overrides))
                if position_type in ("pitcher", "both"):
                    stats, had_error = None, False
                    try:
                        stats = presto.scrape_season_pitching_totals(url)
                    except Exception as e:
                        print(f"'{name}' -- error fetching pitching totals ({e}) -- adding blank row")
                        had_error = True
                    if stats:
                        pitchers.append({"name": name, "team": team, "league": league, **stats})
                    else:
                        if not had_error:
                            print(f"'{name}' -- no season pitching totals found at {url} -- adding blank row")
                        pitchers.append(_pitcher_row_with_override_fallback(name, team, league, overrides))

            elif platform == "mlb_partner":
                if position_type == "hitter":
                    if url not in mlb_partner_hitting_cache:
                        mlb_partner_hitting_cache[url] = mlb_partner.scrape_team_hitting(url)
                    snap = _fuzzy_lookup(mlb_partner_hitting_cache[url], name)
                    if snap:
                        hitters.append({
                            "name": name, "team": team, "league": league, "G": snap.G, "AB": snap.AB, "H": snap.H,
                            "2B": snap.doubles, "3B": snap.triples, "HR": snap.HR, "RBI": snap.RBI,
                            "BB": snap.BB, "SO": snap.SO, "AVG": snap.AVG,
                        })
                    else:
                        print(f"'{name}' not found on {url} -- adding blank row (likely hasn't played yet)")
                        hitters.append(_hitter_row_with_override_fallback(name, team, league, overrides))
                else:  # pitcher
                    if url not in mlb_partner_pitching_cache:
                        mlb_partner_pitching_cache[url] = mlb_partner.scrape_team_pitching(url)
                    snap = _fuzzy_lookup(mlb_partner_pitching_cache[url], name)
                    if snap:
                        from utils.innings import outs_to_ip_string
                        pitchers.append({
                            "name": name, "team": team, "league": league, "W": snap.W, "L": snap.L,
                            "IP_display": outs_to_ip_string(snap.ip_outs), "H": snap.H, "R": snap.R,
                            "ER": snap.ER, "HR": snap.HR, "HB": snap.HB, "BB": snap.BB, "SO": snap.SO,
                            "ERA": snap.ERA, "WHIP": snap.WHIP, "AVG": snap.AVG,
                        })
                    else:
                        print(f"'{name}' not found on {url} -- adding blank row (likely hasn't pitched yet)")
                        pitchers.append(_pitcher_row_with_override_fallback(name, team, league, overrides))

            elif platform == "wix_waves":
                waves = _get_waves()
                global _waves_hitters_cache, _waves_pitchers_cache
                if position_type == "hitter":
                    if _waves_hitters_cache is None:
                        _waves_hitters_cache = waves.scrape_all_hitters()
                    snap = _fuzzy_lookup(_waves_hitters_cache, name)
                    if snap:
                        hitters.append({
                            "name": name, "team": team, "league": league, "G": snap.G, "AB": snap.AB, "H": snap.H,
                            "2B": snap.doubles, "3B": snap.triples, "HR": snap.HR, "RBI": snap.RBI,
                            "BB": snap.BB, "SO": snap.SO, "AVG": snap.AVG,
                        })
                    else:
                        print(f"'{name}' not found on Waves hitting table -- adding blank row")
                        hitters.append(_hitter_row_with_override_fallback(name, team, league, overrides))
                else:
                    if _waves_pitchers_cache is None:
                        _waves_pitchers_cache = waves.scrape_all_pitchers()
                    snap = _fuzzy_lookup(_waves_pitchers_cache, name)
                    if snap:
                        from utils.innings import outs_to_ip_string
                        pitchers.append({
                            "name": name, "team": team, "league": league, "W": snap.W, "L": snap.L,
                            "IP_display": outs_to_ip_string(snap.ip_outs), "H": snap.H, "R": snap.R,
                            "ER": snap.ER, "HR": snap.HR, "HB": snap.HB, "BB": snap.BB, "SO": snap.SO,
                            "ERA": snap.ERA, "WHIP": snap.WHIP, "AVG": snap.AVG,
                        })
                    else:
                        print(f"'{name}' not found on Waves pitching table -- adding blank row")
                        pitchers.append(_pitcher_row_with_override_fallback(name, team, league, overrides))

            elif platform == "northwoods":
                # Real JSON API, confirmed via browser dev tools -- no
                # Playwright needed at all, unlike Waves. Only hitting is
                # supported so far since the one Oregon player on this
                # platform (Nolan Geislinger) is a hitter.
                if url not in northwoods_hitting_cache:
                    northwoods_hitting_cache[url] = northwoods.scrape_team_hitting(url)
                snap = _fuzzy_lookup(northwoods_hitting_cache[url], name)
                if snap:
                    hitters.append({
                        "name": name, "team": team, "league": league, "G": snap.G, "AB": snap.AB, "H": snap.H,
                        "2B": snap.doubles, "3B": snap.triples, "HR": snap.HR, "RBI": snap.RBI,
                        "BB": snap.BB, "SO": snap.SO, "AVG": snap.AVG,
                    })
                else:
                    print(f"'{name}' not found on Northwoods team page -- adding blank row")
                    hitters.append(_hitter_row_with_override_fallback(name, team, league, overrides))

            else:
                print(f"Skipping {name} -- unrecognized platform '{platform}'")

        except Exception as e:
            print(f"ERROR scraping {name} ({team}): {e}")

    return {"hitters": hitters, "pitchers": pitchers}


if __name__ == "__main__":
    csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "db", "players_seed.csv")
    report = build_season_report(csv_path)
    print(f"\nScraped {len(report['hitters'])} hitter rows, {len(report['pitchers'])} pitcher rows.")
    for h in report["hitters"]:
        print(h)
    for p in report["pitchers"]:
        print(p)
