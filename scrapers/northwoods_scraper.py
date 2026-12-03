"""
Scraper for Northwoods League's real backend API (scorebook.northwoodsleague.com),
discovered directly via browser dev tools (Connor found the exact endpoint --
not something reachable through web_fetch/search, since it's a live API call
never indexed anywhere). Confirmed clean, real JSON -- no HTML parsing, no
Playwright, no rendering fallback needed.

Confirmed URL pattern (one per team):
    https://scorebook.northwoodsleague.com/api/statistics/all/0/team/<team_id>?general=true

CONFIRMED REAL top-level structure (this took two rounds to get right --
the first assumption, that the top-level list itself was the player list,
was wrong; the real shape wraps everything in metadata):

    [
      {
        "info": {...team/season metadata...},
        "types": {
          "batting":  {"keys": [...], "stats": [ {player dict}, ... ], "totals": {...}},
          "fielding": {"keys": [...], "stats": [ {player dict}, ... ], "totals": {...}},
          "pitching": {"keys": [...], "stats": [ {player dict}, ... ], "totals": {...}}
        }
      }
    ]

So the real path to hitters is `data[0]["types"]["batting"]["stats"]`, and
pitchers is `data[0]["types"]["pitching"]["stats"]`.

Confirmed real hitting player dict shape (Nolan Geislinger's actual row):
    {"firstname": "Nolan", "lastname": "Geislinger", "G": 32, "AB": 107,
     "H": 32, "2B": 0, "3B": 1, "HR": 1, "RBI": 30, "BB": 37, "K": 23,
     "AVG": ".299", ...}

Confirmed real pitching player dict shape includes "BAA" (batting average
against) directly -- no separate summary-table lookup needed, unlike the
PrestoSports platform.
    {"firstname": "...", "lastname": "...", "W": 2, "L": 1, "IP": "21.2",
     "H": 17, "R": 5, "ER": 4, "BB": 6, "K": 25, "HR": 1, "HB": 1,
     "ERA": "1.66", "WHIP": "1.06", "BAA": "0.224", ...}
"""

import requests

from scrapers.base_scraper import HittingSnapshot, PitchingSnapshot


class NorthwoodsScraper:
    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
            "Accept": "application/json",
        })

    @staticmethod
    def _find_types_dict(data, depth: int = 0, max_depth: int = 6):
        """Recursively searches the parsed JSON (any combination of nested
        dicts/lists) for the dict containing 'types' with 'batting' inside
        it -- rather than assuming a fixed wrapper path. Confirmed real-
        world need: this endpoint has returned the team data wrapped
        THREE different ways across different runs (a list containing one
        dict, a plain dict directly, and nested under a 'statistics' key)
        with no apparent pattern to which one it'll use next. Searching
        recursively for the actual content, rather than hardcoding any one
        specific path, is robust against however it's wrapped."""
        if depth > max_depth:
            return None
        if isinstance(data, dict):
            types_val = data.get("types")
            if isinstance(types_val, dict) and "batting" in types_val:
                return types_val
            for v in data.values():
                result = NorthwoodsScraper._find_types_dict(v, depth + 1, max_depth)
                if result is not None:
                    return result
        elif isinstance(data, list):
            for item in data:
                result = NorthwoodsScraper._find_types_dict(item, depth + 1, max_depth)
                if result is not None:
                    return result
        return None

    def _fetch_team_data(self, url: str) -> dict | None:
        """Fetches the real JSON and recursively finds the 'types' dict
        (containing batting/pitching stats) regardless of how it's
        wrapped at the top level."""
        resp = self.session.get(url, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()

        types_dict = self._find_types_dict(data)
        if types_dict is None:
            print(f"    [diagnostic] {url}: couldn't find a 'types.batting' structure anywhere "
                  f"in the response, no matter how it's wrapped. Top-level type: {type(data).__name__}, "
                  f"keys (if dict): {list(data.keys()) if isinstance(data, dict) else 'N/A'}")
            return None

        return {"types": types_dict}

    @staticmethod
    def _safe_int(val, default=0):
        try:
            return int(val)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _safe_float(val):
        try:
            return float(val)
        except (TypeError, ValueError):
            return None

    def scrape_team_hitting(self, url: str) -> dict[str, HittingSnapshot]:
        """Returns {player_name: HittingSnapshot} for every hitter on the team."""
        team_data = self._fetch_team_data(url)
        if team_data is None:
            return {}

        stats = team_data.get("types", {}).get("batting", {}).get("stats", [])
        if not stats:
            print(f"    [diagnostic] {url}: 'types.batting.stats' was empty or missing.")
            return {}

        results = {}
        for p in stats:
            first = (p.get("firstname") or "").strip()
            last = (p.get("lastname") or "").strip()
            name = f"{first} {last}".strip()
            if not name:
                continue

            results[name] = HittingSnapshot(
                G=self._safe_int(p.get("G")), AB=self._safe_int(p.get("AB")),
                H=self._safe_int(p.get("H")),
                doubles=self._safe_int(p.get("2B")), triples=self._safe_int(p.get("3B")),
                HR=self._safe_int(p.get("HR")), RBI=self._safe_int(p.get("RBI")),
                BB=self._safe_int(p.get("BB")), SO=self._safe_int(p.get("K")),
                AVG=self._safe_float(p.get("AVG")),  # copied straight from site
            )
        return results

    def scrape_team_pitching(self, url: str) -> dict[str, PitchingSnapshot]:
        """Returns {player_name: PitchingSnapshot} for every pitcher on the team."""
        team_data = self._fetch_team_data(url)
        if team_data is None:
            return {}

        stats = team_data.get("types", {}).get("pitching", {}).get("stats", [])
        if not stats:
            print(f"    [diagnostic] {url}: 'types.pitching.stats' was empty or missing.")
            return {}

        from utils.innings import ip_string_to_outs

        results = {}
        for p in stats:
            first = (p.get("firstname") or "").strip()
            last = (p.get("lastname") or "").strip()
            name = f"{first} {last}".strip()
            if not name:
                continue

            ip_raw = p.get("IP", "0.0")
            results[name] = PitchingSnapshot(
                W=self._safe_int(p.get("W")), L=self._safe_int(p.get("L")),
                ip_outs=ip_string_to_outs(ip_raw) if ip_raw not in ("", "-") else 0,
                H=self._safe_int(p.get("H")), R=self._safe_int(p.get("R")),
                ER=self._safe_int(p.get("ER")), HR=self._safe_int(p.get("HR")),
                HB=self._safe_int(p.get("HB")), BB=self._safe_int(p.get("BB")),
                SO=self._safe_int(p.get("K")),
                ERA=self._safe_float(p.get("ERA")),    # copied straight from site
                WHIP=self._safe_float(p.get("WHIP")),  # copied straight from site
                AVG=self._safe_float(p.get("BAA")),    # opponent AVG, copied straight from site
            )
        return results
