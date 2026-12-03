"""
TEMPLATE adapter for one league site.

Copy this file per league (e.g. capecod_scraper.py, northwoods_scraper.py)
and fill in the actual selectors/JSON keys once you send me a real page.
The parsing logic below is intentionally generic BeautifulSoup table-parsing --
swap it for a direct JSON call if the site loads stats via an API
(check the browser Network tab; if you see a JSON response with the
stats in it, hit that URL directly instead of parsing HTML -- it's far
more reliable than scraping a rendered table).
"""

from bs4 import BeautifulSoup
from scrapers.base_scraper import LeagueScraper, HittingSnapshot, PitchingSnapshot
from utils.innings import ip_string_to_outs


class ExampleLeagueScraper(LeagueScraper):
    league_name = "Example League"

    def scrape_hitter(self, source_url: str):
        html = self.fetch(source_url)
        soup = BeautifulSoup(html, "html.parser")

        # --- SITE-SPECIFIC: replace these selectors with the real ones ---
        stats_table = soup.select_one("table.hitting-stats")
        if stats_table is None:
            return None
        row = stats_table.select_one("tbody tr")
        cells = [c.get_text(strip=True) for c in row.select("td")]
        # Expected column order -- adjust to match the real site:
        # [G, AB, H, 2B, 3B, HR, RBI, BB, SO, AVG]
        # -------------------------------------------------------------

        return HittingSnapshot(
            G=int(cells[0]),
            AB=int(cells[1]),
            H=int(cells[2]),
            doubles=int(cells[3]),
            triples=int(cells[4]),
            HR=int(cells[5]),
            RBI=int(cells[6]),
            BB=int(cells[7]),
            SO=int(cells[8]),
            AVG=float(cells[9]),
        )

    def scrape_pitcher(self, source_url: str):
        html = self.fetch(source_url)
        soup = BeautifulSoup(html, "html.parser")

        # --- SITE-SPECIFIC: replace these selectors with the real ones ---
        stats_table = soup.select_one("table.pitching-stats")
        if stats_table is None:
            return None
        row = stats_table.select_one("tbody tr")
        cells = [c.get_text(strip=True) for c in row.select("td")]
        # Expected column order -- adjust to match the real site:
        # [W, L, ERA, IP, H, R, ER, HR, HB, BB, SO, WHIP, AVG]
        # -------------------------------------------------------------

        return PitchingSnapshot(
            W=int(cells[0]),
            L=int(cells[1]),
            ip_outs=ip_string_to_outs(cells[3]),
            H=int(cells[4]),
            R=int(cells[5]),
            ER=int(cells[6]),
            HR=int(cells[7]),
            HB=int(cells[8]),
            BB=int(cells[9]),
            SO=int(cells[10]),
            ERA=float(cells[2]),
            WHIP=float(cells[11]),
            AVG=float(cells[12]),
        )
