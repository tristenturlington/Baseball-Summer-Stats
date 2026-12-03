"""
Scraper for PrestoSports-platform team sites (e.g. Arroyo Seco Saints,
and likely most other California Collegiate League / summer college
league teams -- it's a widely used shared platform, worth checking each
opponent's site since they'll probably share this same structure).

Unlike Waves, these sites expose a REAL per-game log, so this scraper
pulls actual game-by-game rows rather than a single cumulative line.
That means weekly numbers are just "sum the rows in the date range" --
no delta-of-snapshots math needed anywhere in this path.

URL pattern for a player page:
    https://<team-site>/sports/bsb/<year>/players/<player-slug>
Game log data lives on the same page (no separate ?view=gamelog fetch
needed - it's all rendered server-side in one response, confirmed by
inspection).

Section anchors seen on the page (used here as a light hint, but the
primary matching is by column headers via table_utils, which is more
robust to markup/id changes):
    #gamelog-h  = hitting game log
    #gamelog-p  = pitching game log
    #career-h   = career/season hitting totals (Total row = season-to-date)
    #career-p   = career/season pitching totals (Total row = season-to-date)
"""

from datetime import date
import time
from bs4 import BeautifulSoup
import requests

from scrapers.table_utils import parse_table_to_dicts, find_table_by_headers, to_int, to_float
from utils.innings import ip_string_to_outs


REALISTIC_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}


class PrestoSportsScraper:
    league_name = "PrestoSports"  # override per-instance if you want e.g. "California Collegiate League"

    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(REALISTIC_HEADERS)
        self._cloudscraper_session = None  # lazily created only if we hit a 403

    def _get_cloudscraper(self):
        """Some PrestoSports-hosted sites (confirmed: wclstats.com,
        arroyosecosaints.com, santabarbaraforesters.org) sit behind
        Cloudflare bot protection that blocks plain requests even with
        realistic headers. cloudscraper solves Cloudflare's JS challenge
        automatically. Only imported/used if the plain request actually
        gets blocked, to keep the common case simple."""
        if self._cloudscraper_session is None:
            import cloudscraper
            self._cloudscraper_session = cloudscraper.create_scraper()
        return self._cloudscraper_session

    def fetch_soup(self, url: str) -> BeautifulSoup:
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code >= 400:
                raise requests.exceptions.HTTPError(
                    f"{resp.status_code} -- falling back to cloudscraper", response=resp)
            return BeautifulSoup(resp.text, "html.parser")
        except requests.exceptions.HTTPError:
            scraper = self._get_cloudscraper()
            resp = scraper.get(url, timeout=self.timeout)
            resp.raise_for_status()
            return BeautifulSoup(resp.text, "html.parser")

    def _fetch_soup_rendered(self, url: str, wait_ms: int = 4000) -> BeautifulSoup:
        """Fallback for pages where the season/career stats table isn't in
        the plain HTTP response -- confirmed real-world need: wclstats.com
        (West Coast League) only returns a "Date | Opponent | Result" game
        log table via plain fetch, unlike arroyosecosaints.com and
        santabarbaraforesters.org where the full page (including season
        totals) comes back directly. This renders the page with a real
        (headless) browser so any JS-inserted content shows up, same
        approach used for the MLB partner-league sites."""
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            # "networkidle" is unreliable -- confirmed real failure (same
            # issue already fixed for waves_scraper.py): it requires ALL
            # network activity to fully stop, which may never happen on a
            # page with ongoing background analytics/ad requests, tripping
            # Playwright's own 30s navigation timeout before the page even
            # finishes loading. "domcontentloaded" fires much sooner and
            # more reliably.
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            try:
                page.wait_for_selector("table", timeout=10000)
            except Exception:
                pass
            page.wait_for_timeout(wait_ms)
            html = page.content()
            browser.close()
        return BeautifulSoup(html, "html.parser")

    def _fetch_soup_with_rendering_fallback(self, url: str, required: list[str], forbidden: list[str] = (),
                                             max_retries: int = 1):
        """Tries the fast plain-HTTP path first (works for
        arroyosecosaints.com / santabarbaraforesters.org); if that doesn't
        find a table matching the expected headers -- OR if it fails
        outright with a hard error (confirmed real case: a 459 on
        wclstats.com that beat both the plain request AND cloudscraper) --
        retries with a rendered browser, which uses a different
        mechanism/fingerprint that may not hit the same block.

        max_retries defaults to 1 (no additional retry loop beyond the
        plain-fetch-then-render chain) as of a confirmed real finding:
        wclstats.com is currently site-wide rate-limited due to
        cumulative traffic (Connor got the same block manually browsing
        in his own browser, independent of this scraper). Retrying
        aggressively when a site is already telling you it's overloaded
        makes the problem worse, not better -- this was previously 3
        retries with backoff, which likely contributed to extending the
        block rather than helping route around it."""
        for attempt in range(1, max_retries + 1):
            try:
                soup = self.fetch_soup(url)
                table = find_table_by_headers(soup, required=required, forbidden=forbidden)
                if table is not None:
                    return soup, table
                print(f"    Plain fetch found no matching season-totals table on {url} -- "
                      f"retrying with a rendered browser...")
            except Exception as e:
                print(f"    Plain fetch failed on {url} ({e}) -- trying a rendered browser instead...")
                soup = None

            try:
                soup = self._fetch_soup_rendered(url)
            except ImportError:
                print(f"    Playwright isn't installed -- run 'pip install playwright' and "
                      f"'playwright install chromium' to enable this fallback.")
                return soup, None

            table = find_table_by_headers(soup, required=required, forbidden=forbidden)
            if table is not None:
                return soup, table

            if attempt < max_retries:
                print(f"    Still no table found even after rendering (attempt {attempt}/{max_retries}) -- "
                      f"waiting 12s and retrying the whole fetch, since this looks like intermittent "
                      f"rate-limiting rather than a permanent block...")
                time.sleep(12)

        return soup, table

    # ------------------------------------------------------------------
    # Per-game log (this is what powers the "this week" numbers)
    # ------------------------------------------------------------------

    def scrape_hitting_game_log(self, player_url: str, year: int = None) -> list[dict]:
        """Returns one dict per game the player actually appeared in
        (rows where GP is blank/'-' are games the team played but this
        player didn't -- those are skipped)."""
        year = year or date.today().year
        soup = self.fetch_soup(player_url)
        table = find_table_by_headers(soup, required=["DATE", "AB"], forbidden=["ERA", "IP"])
        if table is None:
            return []

        rows = parse_table_to_dicts(table)
        games = []
        for row in rows:
            if to_int(row.get("GP"), default=0) == 0:
                continue  # didn't play this game
            game_date = self._parse_date(row.get("DATE"), year)
            if game_date is None:
                continue
            games.append({
                "game_date": game_date,
                "opponent": row.get("OPPONENT", "").strip(),
                "G": to_int(row.get("GP")),
                "AB": to_int(row.get("AB")),
                "H": to_int(row.get("H")),
                "2B": to_int(row.get("2B")),
                "3B": to_int(row.get("3B")),
                "HR": to_int(row.get("HR")),
                "RBI": to_int(row.get("RBI")),
                "BB": to_int(row.get("BB")),
                "SO": to_int(row.get("K")),  # site labels strikeouts "k"
            })
        return games

    def scrape_pitching_game_log(self, player_url: str, year: int = None) -> list[dict]:
        year = year or date.today().year
        soup = self.fetch_soup(player_url)
        table = find_table_by_headers(soup, required=["DATE", "ERA", "IP"])
        if table is None:
            return []

        rows = parse_table_to_dicts(table)
        games = []
        for row in rows:
            ip_raw = row.get("IP", "-")
            if ip_raw in ("", "-", "--"):
                continue  # didn't pitch this game
            game_date = self._parse_date(row.get("DATE"), year)
            if game_date is None:
                continue
            games.append({
                "game_date": game_date,
                "opponent": row.get("OPPONENT", "").strip(),
                "W": to_int(row.get("W")),
                "L": to_int(row.get("L")),
                "IP_outs": ip_string_to_outs(ip_raw),
                "H": to_int(row.get("H")),
                "R": to_int(row.get("R")),
                "ER": to_int(row.get("ER")),
                "HR": to_int(row.get("HR")),
                "BB": to_int(row.get("BB")),
                "SO": to_int(row.get("K")),
            })
        return games

    # ------------------------------------------------------------------
    # Season-to-date totals -- copied directly from the site's own
    # Career/Total row, never recalculated.
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_overview_stat(soup: BeautifulSoup, row_label_substring: str) -> str | None:
        """The 'Player Stats' summary box near the top of a player page
        (a two-column Overall/Conference table, structurally different
        from the Career Stats table further down) has stats NOT present
        in the Career table -- confirmed real example: 'Batting Average
        Against .304' lives here, not in the Career pitching table.
        Finds that table by its distinctive Overall/Conference header,
        then returns the 'Overall' column value for a matching row
        label (e.g. 'Batting Average Against')."""
        from scrapers.table_utils import _dedupe_consecutive
        trace = []  # collected only for debug output if we end up returning None
        for table_idx, table in enumerate(soup.find_all("table")):
            header_row = table.find("tr")
            if header_row is None:
                continue
            raw_header_texts = [c.get_text(" ", strip=True).upper() for c in header_row.find_all(["th", "td"])]
            header_texts = _dedupe_consecutive(raw_header_texts)
            has_overall = any("OVERALL" in t for t in header_texts)
            # Only require "OVERALL" -- confirmed real finding: this WCL site
            # variant's summary table never has "CONFERENCE" as visible text
            # at all (unclear why -- maybe this template doesn't split by
            # conference, or it's conveyed some other way), which was
            # blocking detection entirely even though "Overall" was right
            # there. Since only the Overall column is ever wanted anyway,
            # requiring Conference to also exist was an unnecessary and
            # incorrect constraint.
            if not has_overall:
                if any(header_texts):  # only trace tables that have SOME header content
                    trace.append(f"Table {table_idx}: no 'OVERALL' found. Raw headers: {raw_header_texts}")
                continue

            overall_idx = next((i for i, t in enumerate(header_texts) if "OVERALL" in t), None)
            trace.append(f"Table {table_idx}: matched 'OVERALL' header. "
                         f"Raw header count={len(raw_header_texts)}, deduped count={len(header_texts)}, "
                         f"overall_idx={overall_idx}, raw headers={raw_header_texts}, "
                         f"deduped headers={header_texts}")
            if overall_idx is None:
                continue

            row_matches = []
            for row_idx, tr in enumerate(table.find_all("tr")[1:]):
                raw_cells = tr.find_all(["td", "th"])
                cells = _dedupe_consecutive([c.get_text(" ", strip=True) for c in raw_cells])
                if len(cells) <= overall_idx:
                    row_matches.append(f"row {row_idx}: SKIPPED, only {len(cells)} cells "
                                        f"(need >{overall_idx}), raw cell count was {len(raw_cells)}")
                    continue
                label = cells[0]
                row_matches.append(f"row {row_idx}: label={label!r}, cells={cells}")
                if row_label_substring.lower() in label.lower():
                    return cells[overall_idx]  # dynamically-found "Overall" column, after dedup
            trace.append(f"  Searched {len(row_matches)} rows in this table, none matched "
                         f"'{row_label_substring}'. Sample: {row_matches[:5]}")

        if trace:
            print(f"    [trace] _extract_overview_stat('{row_label_substring}') found no match. Details:")
            for line in trace:
                print(f"      {line}")
        else:
            print(f"    [trace] _extract_overview_stat('{row_label_substring}'): "
                  f"NO table matched Overall/Conference criteria at all.")
        return None

    def scrape_season_hitting_totals(self, player_url: str) -> dict | None:
        soup, table = self._fetch_soup_with_rendering_fallback(
            player_url, required=["AB", "AVG"], forbidden=["DATE", "ERA"])
        if table is None:
            all_tables = soup.find_all("table") if soup is not None else []
            print(f"    [diagnostic] {player_url}: no season hitting table found even after "
                  f"rendering ({len(all_tables)} <table> elements on the page total)")
            for i, t in enumerate(all_tables):
                header_row = t.find("tr")
                header_text = header_row.get_text(" | ", strip=True) if header_row else "(no rows)"
                print(f"      Table {i} header: {header_text[:250]}")
            return None
        rows = parse_table_to_dicts(table)
        total_row = next(
            (r for r in rows if r.get("STATISTIC") == "Total" or r.get("") == "Total"),
            None,
        )
        # Fallback: some site instances label the row column "Statistic",
        # others leave it blank -- either way "Total" is reliably the last row.
        if total_row is None and rows:
            total_row = rows[-1]
        if total_row is None:
            print(f"    [diagnostic] {player_url}: season hitting table found but has 0 rows")
            return None
        return {
            "G": to_int(total_row.get("GP")), "AB": to_int(total_row.get("AB")),
            "H": to_int(total_row.get("H")), "2B": to_int(total_row.get("2B")),
            "3B": to_int(total_row.get("3B")), "HR": to_int(total_row.get("HR")),
            "RBI": to_int(total_row.get("RBI")), "BB": to_int(total_row.get("BB")),
            "SO": to_int(total_row.get("K")),
            "AVG": to_float(total_row.get("AVG")),  # copied straight from site
        }

    @staticmethod
    def _extract_overview_stat_exact(soup: BeautifulSoup, exact_label: str) -> str | None:
        """Like _extract_overview_stat, but requires an EXACT (case-
        insensitive) match on the row label rather than a substring --
        needed because several real row labels contain each other as
        substrings (e.g. 'Runs' is contained in both 'Earned Runs' and
        'Home Runs Allows'), which would make substring matching
        ambiguous/order-dependent for these specific fields."""
        from scrapers.table_utils import _dedupe_consecutive
        for table in soup.find_all("table"):
            header_row = table.find("tr")
            if header_row is None:
                continue
            header_texts = _dedupe_consecutive(
                [c.get_text(" ", strip=True).upper() for c in header_row.find_all(["th", "td"])])
            if not any("OVERALL" in t for t in header_texts):
                continue
            overall_idx = next((i for i, t in enumerate(header_texts) if "OVERALL" in t), None)
            if overall_idx is None:
                continue
            for tr in table.find_all("tr")[1:]:
                raw_cells = tr.find_all(["td", "th"])
                cells = _dedupe_consecutive([c.get_text(" ", strip=True) for c in raw_cells])
                if len(cells) <= overall_idx:
                    continue
                if cells[0].strip().lower() == exact_label.strip().lower():
                    return cells[overall_idx]
        return None

    def _scrape_pitching_from_overview_box(self, soup: BeautifulSoup) -> dict | None:
        """Fallback for players with too few appearances to have their
        own multi-row 'Career Stats' table yet (confirmed real case:
        Griffen Scott, exactly 1 appearance) -- the 'Player Stats'
        overview box shows current cumulative totals regardless of how
        many games have been played, so this pulls every needed field
        from there directly instead."""
        ip_display = self._extract_overview_stat_exact(soup, "Innings Pitched")
        if ip_display is None:
            return None  # overview box itself isn't present/populated either

        def _int_or_zero(label):
            val = self._extract_overview_stat_exact(soup, label)
            try:
                return int(val)
            except (TypeError, ValueError):
                return 0

        def _flt(label):
            val = self._extract_overview_stat_exact(soup, label)
            try:
                return float(val)
            except (TypeError, ValueError):
                return None

        return {
            "W": _int_or_zero("Wins"), "L": _int_or_zero("Losses"),
            "IP_display": ip_display,
            "H": _int_or_zero("Hits"), "R": _int_or_zero("Runs"), "ER": _int_or_zero("Earned Runs"),
            "HR": _int_or_zero("Home Runs Allows"), "HB": _int_or_zero("Hit Batters"),
            "BB": _int_or_zero("Walks"), "SO": _int_or_zero("Strikeouts"),
            "ERA": _flt("Earned Run Average"),           # copied straight from site
            "WHIP": _flt("WHIP"),                        # copied straight from site
            "AVG": _flt("Batting Average Against"),      # opponent AVG, copied straight from site
        }

    def scrape_season_pitching_totals(self, player_url: str) -> dict | None:
        soup, table = self._fetch_soup_with_rendering_fallback(
            player_url, required=["ERA", "WHIP"], forbidden=["DATE"])
        if table is None:
            if soup is not None:
                fallback = self._scrape_pitching_from_overview_box(soup)
                if fallback is not None:
                    print(f"    '{player_url}': no Career Stats table found (likely too few "
                          f"appearances for one to exist yet), but successfully pulled stats "
                          f"from the Player Stats overview box instead.")
                    return fallback
            all_tables = soup.find_all("table") if soup is not None else []
            print(f"    [diagnostic] {player_url}: no season pitching table found even after "
                  f"rendering ({len(all_tables)} <table> elements on the page total)")
            for i, t in enumerate(all_tables):
                header_row = t.find("tr")
                header_text = header_row.get_text(" | ", strip=True) if header_row else "(no rows)"
                print(f"      Table {i} header: {header_text[:250]}")
            return None
        rows = parse_table_to_dicts(table)
        total_row = next(
            (r for r in rows if r.get("STATISTIC") == "Total" or r.get("") == "Total"),
            None,
        )
        # Fallback: some site instances label the row column "Statistic",
        # others leave it blank -- either way "Total" is reliably the last
        # row IF present. Confirmed real bug: blindly assuming rows[-1] is
        # always the Total row broke Cooper Markham's IP (wrong value) --
        # his page's Career table apparently has additional rows after the
        # true Total row (or in a different order) for WCL specifically.
        if total_row is None and rows:
            row_labels = [r.get("STATISTIC") or r.get("") or "?" for r in rows]
            print(f"    [diagnostic] {player_url}: no row explicitly labeled 'Total' -- "
                  f"falling back to last row. All row labels found: {row_labels}")
            total_row = rows[-1]
        if total_row is None:
            print(f"    [diagnostic] {player_url}: season pitching table found but has 0 rows")
            return None
        # Opponent batting average ("Batting Average Against") isn't in the
        # Career Stats table -- it's in a separate summary box further up
        # the page. Confirmed real example: Hudson Carvalho's page shows
        # "Batting Average Against .304" there.
        baa_text = self._extract_overview_stat(soup, "Batting Average Against")
        if baa_text is None:
            summary_tables = [t for t in soup.find_all("table")
                               if t.find("tr") and "OVERALL" in
                               [c.get_text(" ", strip=True).upper() for c in t.find("tr").find_all(["th", "td"])]]
            print(f"    [diagnostic] {player_url}: 'Batting Average Against' not found. "
                  f"{len(summary_tables)} Overall/Conference-style summary table(s) present on the page.")
            if summary_tables:
                row_labels = [tr.find(["td", "th"]).get_text(" ", strip=True)
                              for tr in summary_tables[0].find_all("tr")[1:] if tr.find(["td", "th"])]
                print(f"      Row labels found in that summary table: {row_labels}")
        return {
            "W": to_int(total_row.get("W")), "L": to_int(total_row.get("L")),
            "IP_display": total_row.get("IP", "0.0"),
            "H": to_int(total_row.get("H")), "R": to_int(total_row.get("R")),
            "ER": to_int(total_row.get("ER")), "HR": to_int(total_row.get("HR")),
            "HB": to_int(total_row.get("HB")),
            "BB": to_int(total_row.get("BB")), "SO": to_int(total_row.get("K")),
            "ERA": to_float(total_row.get("ERA")),    # copied straight from site
            "WHIP": to_float(total_row.get("WHIP")),  # copied straight from site
            "AVG": to_float(baa_text),                # opponent AVG, copied straight from site
        }

    # ------------------------------------------------------------------

    @staticmethod
    def _parse_date(date_str: str, year: int):
        """Site shows dates like 'Jun 27' with no year. We attach the
        year from the season URL (e.g. /2026/players/...)."""
        if not date_str:
            return None
        date_str = date_str.strip()
        for fmt in ("%b %d", "%B %d"):
            try:
                from datetime import datetime
                parsed = datetime.strptime(date_str, fmt)
                return date(year, parsed.month, parsed.day)
            except ValueError:
                continue
        return None
