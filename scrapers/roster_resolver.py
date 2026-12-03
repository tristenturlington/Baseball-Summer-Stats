"""
For PrestoSports sites (Arroyo Seco, wclstats.com/WCL, and probably
santabarbaraforesters.com/CCL), individual player URLs have unpredictable
slugs (e.g. "hudsoncarvalhojo0k") that can't be guessed -- they have to be
looked up from the team's roster page, which lists every player with a
link to their profile.

This resolver does that lookup ONCE per player (cache the result in
players.source_url after running it) rather than requiring you to
manually hunt down each URL by hand.

Usage:
    resolver = RosterResolver()
    url = resolver.find_player_url("https://wclstats.com/sports/bsb/2026/roster/ridgefield",
                                    "Isaiah Hearn")
"""

import re
import requests
from bs4 import BeautifulSoup


class RosterResolver:
    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (compatible; OregonBaseballStatsBot/1.0)"
        })

    @staticmethod
    def _normalize(name: str) -> str:
        return re.sub(r"[^a-z]", "", name.lower())

    def find_player_url(self, roster_url: str, player_name: str) -> str | None:
        resp = self.session.get(roster_url, timeout=self.timeout)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        target = self._normalize(player_name)
        best_match = None

        for link in soup.find_all("a", href=True):
            text = link.get_text(strip=True)
            if not text:
                continue
            if self._normalize(text) == target:
                best_match = link["href"]
                break
            # Fallback: last-name-only match, in case the roster shows
            # "Hearn, Isaiah" or similar reversed formatting
            last_name = player_name.split()[-1]
            if self._normalize(last_name) in self._normalize(text) and best_match is None:
                best_match = link["href"]

        if best_match and best_match.startswith("/"):
            from urllib.parse import urlparse
            parsed = urlparse(roster_url)
            best_match = f"{parsed.scheme}://{parsed.netloc}{best_match}"

        return best_match

    def resolve_team_roster(self, roster_url: str, player_names: list[str]) -> dict[str, str]:
        """Resolve multiple players from the same team in one page fetch."""
        resp = self.session.get(roster_url, timeout=self.timeout)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        results = {}
        links = [(self._normalize(a.get_text(strip=True)), a["href"])
                 for a in soup.find_all("a", href=True) if a.get_text(strip=True)]

        for name in player_names:
            target = self._normalize(name)
            match = next((href for text, href in links if text == target), None)
            if match is None:
                last_name = self._normalize(name.split()[-1])
                match = next((href for text, href in links if last_name in text), None)
            if match and match.startswith("/"):
                from urllib.parse import urlparse
                parsed = urlparse(roster_url)
                match = f"{parsed.scheme}://{parsed.netloc}{match}"
            results[name] = match

        return results


if __name__ == "__main__":
    # Example: resolve every WCL player on a given team in one shot.
    resolver = RosterResolver()
    # NOTE: verify this roster URL pattern against the live site before relying on it --
    # it's a best guess based on wclstats.com's URL conventions, not yet confirmed.
    ridgefield_players = ["Isaiah Hearn", "JT Summers", "Shane Johnson"]
    urls = resolver.resolve_team_roster(
        "https://wclstats.com/sports/bsb/2026/roster/ridgefield", ridgefield_players
    )
    for name, url in urls.items():
        print(f"{name}: {url}")
