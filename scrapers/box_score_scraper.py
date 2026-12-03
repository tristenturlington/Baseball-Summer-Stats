"""
Box-score-based scraper for PrestoSports sites (Arroyo Seco, wclstats.com,
and likely santabarbaraforesters.com). This is a BETTER approach than
presto_scraper.py's per-player-profile scraping: instead of needing to
already know each player's slug/ID ahead of time, this scrapes a team's
box score directly, which lists every player on both teams with their
per-game stats AND their profile link/ID -- all in one fetch.

Workflow:
  1. Fetch the team's schedule page (e.g.
     https://wclstats.com/sports/bsb/2026/schedule?teamId=<id>) to get
     the list of "Box Score" links for games since the last run.
  2. Fetch each new box score, parse both teams' hitting and pitching
     tables.
  3. Match each row to a player by NAME (not by pre-known slug) against
     your `players` table -- if a name matches, insert/update their
     game_log row for that date. This also means player IDs get
     auto-discovered and can be backfilled into players.source_url the
     first time a player appears in a box score, instead of requiring
     manual lookup.

This eliminates the "I don't know this player's slug" problem entirely
for any PrestoSports-platform team, at the cost of one extra fetch per
game (box score) instead of one fetch per player per day.
"""

import re
import requests
from bs4 import BeautifulSoup

from scrapers.table_utils import to_int, to_float
from utils.innings import ip_string_to_outs


class BoxScoreScraper:
    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (compatible; OregonBaseballStatsBot/1.0)"
        })

    def get_recent_box_score_urls(self, schedule_url: str) -> list[dict]:
        """Returns [{'date': ..., 'url': ...}, ...] for every completed
        game on a team's schedule page (schedule_url should include
        ?teamId=<id> to filter to one team)."""
        resp = self.session.get(schedule_url, timeout=self.timeout)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        games = []
        for link in soup.find_all("a", href=True):
            if "boxscores" in link["href"] and link["href"].endswith(".xml"):
                # Filenames look like .../boxscores/20260707_lhiz.xml
                match = re.search(r"/(\d{8})_", link["href"])
                if match:
                    from datetime import datetime
                    game_date = datetime.strptime(match.group(1), "%Y%m%d").date()
                    games.append({"date": game_date, "url": link["href"]})
        return games

    def parse_box_score(self, box_score_url: str) -> dict:
        """Returns {'hitters': [...], 'pitchers': [...]} where each entry
        includes name, player_id (parsed from their profile link), and
        their per-game stat line for that box score."""
        resp = self.session.get(box_score_url, timeout=self.timeout)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        hitters, pitchers = [], []

        for table in soup.find_all("table"):
            header_cells = [c.get_text(strip=True).upper() for c in table.find("tr").find_all(["th", "td"])]
            header_text = " ".join(header_cells)

            if "AB" in header_cells and "RBI" in header_cells and "IP" not in header_cells:
                for tr in table.find_all("tr")[1:]:
                    row = self._parse_hitting_row(tr, header_cells)
                    if row:
                        hitters.append(row)

            elif "IP" in header_cells and "ER" in header_cells:
                for tr in table.find_all("tr")[1:]:
                    row = self._parse_pitching_row(tr, header_cells)
                    if row:
                        pitchers.append(row)

        return {"hitters": hitters, "pitchers": pitchers}

    @staticmethod
    def _extract_name_and_id(cell):
        link = cell.find("a", href=True)
        if link is None:
            return None, None
        name = link.get_text(strip=True)
        match = re.search(r"id=([a-z0-9]+)", link["href"])
        player_id = match.group(1) if match else None
        return name, player_id

    def _parse_hitting_row(self, tr, headers):
        cells = tr.find_all(["td", "th"])
        if len(cells) < 2:
            return None
        name, player_id = self._extract_name_and_id(cells[0])
        if not name or name.lower() == "totals":
            return None
        values = [c.get_text(strip=True) for c in cells]
        # First cell is "pos Name", rest align to headers[1:]
        data = dict(zip(headers[1:], values[1:]))
        return {
            "name": name, "player_id": player_id,
            "AB": to_int(data.get("AB")), "H": to_int(data.get("H")),
            "RBI": to_int(data.get("RBI")), "BB": to_int(data.get("BB")),
            "SO": to_int(data.get("SO")), "R": to_int(data.get("R")),
            # NOTE: 2B/3B/HR aren't columns in this table -- they're listed
            # separately in the "Batting" summary section (e.g. "2B: Carson Luna").
            # A full implementation should also parse that summary block and
            # count occurrences per player name to get their extra-base hits.
        }

    def _parse_pitching_row(self, tr, headers):
        cells = tr.find_all(["td", "th"])
        if len(cells) < 2:
            return None
        name, player_id = self._extract_name_and_id(cells[0])
        if not name or name.lower() == "totals":
            return None
        values = [c.get_text(strip=True) for c in cells]
        data = dict(zip(headers[1:], values[1:]))
        ip_raw = data.get("IP", "0.0")
        return {
            "name": name, "player_id": player_id,
            "IP_outs": ip_string_to_outs(ip_raw) if ip_raw else 0,
            "H": to_int(data.get("H")), "R": to_int(data.get("R")),
            "ER": to_int(data.get("ER")), "BB": to_int(data.get("BB")),
            "SO": to_int(data.get("SO")), "HR": to_int(data.get("HR")),
        }
