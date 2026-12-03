"""
Base interface for league scrapers.

Each summer league site gets its own adapter subclassing LeagueScraper.
The daily job doesn't care which site it's talking to -- it just calls
scrape_player() on whichever adapter matches that player's league, and
gets back a normalized dict it can insert straight into the snapshot
tables.

Why per-site adapters: every league site will have different HTML
structure or a different JSON endpoint. Isolating that per-site mess
into its own file means one site breaking (they redesign their page)
doesn't take down scraping for every other league.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional
import requests


@dataclass
class HittingSnapshot:
    G: int
    AB: int
    H: int
    doubles: int   # "2B" - can't use a leading digit as a Python identifier
    triples: int   # "3B"
    HR: int
    RBI: int
    BB: int
    SO: int
    AVG: float          # copied directly from the site, not calculated


@dataclass
class PitchingSnapshot:
    W: int
    L: int
    ip_outs: int         # converted from site's "X.Y" string via ip_string_to_outs()
    H: int
    R: int
    ER: int
    HR: int
    HB: int
    BB: int
    SO: int
    ERA: float           # copied directly from the site
    WHIP: float          # copied directly from the site
    AVG: float           # opponents' AVG, copied directly from the site


class LeagueScraper(ABC):
    """One subclass per league site (e.g. CapeCodScraper, NorthwoodsScraper)."""

    league_name: str = "UNSET"

    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (compatible; OregonBaseballStatsBot/1.0)"
        })

    @abstractmethod
    def scrape_hitter(self, source_url: str) -> Optional[HittingSnapshot]:
        """Fetch + parse a hitter's current cumulative season stats."""
        raise NotImplementedError

    @abstractmethod
    def scrape_pitcher(self, source_url: str) -> Optional[PitchingSnapshot]:
        """Fetch + parse a pitcher's current cumulative season stats."""
        raise NotImplementedError

    def fetch(self, url: str) -> str:
        """Shared HTTP fetch w/ basic error handling. Adapters call this,
        then do their own site-specific parsing on the returned HTML/JSON text."""
        resp = self.session.get(url, timeout=self.timeout)
        resp.raise_for_status()
        return resp.text
