"""
Scraper for the MLB partner-league stats platform, shared by Cape Cod
League (capecodleague.com), MLB Draft League (mlbdraftleague.com), and
Appalachian League (appyleague.com) -- confirmed identical structure
(same mlbstatic.com assets, same "PLAYER/TEAM" table layout, same
"/undefined/undefined/player/<id>" profile link bug across all three).

Unlike PrestoSports, this platform's team stats page shows ONE row per
player: season-to-date cumulative totals, no per-game log.

CORRECTION from an earlier version of this file: it previously claimed
"no Playwright needed -- confirmed server-rendered." That was wrong --
it was based on inspecting the page through a fetch tool that itself
renders JavaScript, which made the page look server-rendered when it
isn't. Real-world testing (plain requests, then requests+cloudscraper)
consistently found only 1 empty/skeleton <table> on these pages, with
the real per-player stats table inserted by JavaScript after load. This
scraper now tries the fast plain-HTTP path first, and only falls back to
rendering the page with Playwright if that path doesn't find real data
-- so Playwright isn't required at all for players on other platforms.

URL patterns seen (per league, per team slug):
    Cape Cod:     https://www.capecodleague.com/<any-club>/stats/hitting/<team-slug>?playerPool=ALL
                  https://www.capecodleague.com/<any-club>/stats/pitching/<team-slug>?playerPool=ALL
    Draft League: https://www.mlbdraftleague.com/<team-slug>/stats/?playerPool=ALL   (hitting default)
                  https://www.mlbdraftleague.com/<team-slug>/stats/pitching?playerPool=ALL
    Appalachian:  https://www.appyleague.com/stats/<team-slug>?playerPool=ALL         (hitting default)
                  https://www.appyleague.com/stats/pitching/<team-slug>?playerPool=ALL

Each of these pages returns EVERY player on that team in one request --
much more efficient than one request per player.
"""

import requests
from bs4 import BeautifulSoup

from scrapers.table_utils import (parse_table_to_dicts, find_table_by_headers, to_int, to_float,
                                    print_structure_diagnostic)
from scrapers.base_scraper import HittingSnapshot, PitchingSnapshot
from utils.innings import ip_string_to_outs


class MlbPartnerLeagueScraper:
    """One instance covers any of the three MLB partner-league sites --
    they all share the same table structure, only the URL differs."""

    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        })
        self._cloudscraper_session = None

    def _get_cloudscraper(self):
        if self._cloudscraper_session is None:
            import cloudscraper
            self._cloudscraper_session = cloudscraper.create_scraper()
        return self._cloudscraper_session

    def fetch_soup(self, url: str) -> BeautifulSoup:
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code >= 400:
                raise requests.exceptions.HTTPError(f"{resp.status_code}", response=resp)
            return BeautifulSoup(resp.text, "html.parser")
        except requests.exceptions.HTTPError:
            scraper = self._get_cloudscraper()
            resp = scraper.get(url, timeout=self.timeout)
            resp.raise_for_status()
            return BeautifulSoup(resp.text, "html.parser")

    def _fetch_all_rows_paginated(self, url: str, required: list[str], forbidden: list[str] = (),
                                   wait_ms: int = 7000, max_pages: int = 2) -> list[dict]:
        """Renders the page with Playwright and collects table rows across
        ALL pages, clicking through pagination controls -- confirmed
        necessary in real-world testing (Dom Longo was missed on West
        Virginia's roster because he's on page 2, while Trenton's roster
        fit on page 1 and worked fine).

        wait_ms increased from 4000 to 7000: confirmed real evidence that
        this is a timing/race-condition issue, not a fundamentally broken
        click -- the SAME code sometimes successfully loads distinct page
        2 content and sometimes doesn't (West Virginia's page 2 showed
        real new content on one run, then repeated page 1 on another run
        with no code changes in between). More time after the click gives
        the page's own JS more reliable time to finish updating before we
        capture its content.

        Tries several common pagination UI patterns since the exact
        markup isn't confirmed; prints what it finds/clicks at each step
        so a failure here is diagnosable rather than silent."""
        from playwright.sync_api import sync_playwright

        all_rows = []
        previous_signature = None
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(wait_ms)

            for page_num in range(1, max_pages + 1):
                soup = BeautifulSoup(page.content(), "html.parser")
                table = find_table_by_headers(soup, required=required, forbidden=forbidden)
                if table is None:
                    if page_num == 1:
                        print_structure_diagnostic(soup, url)
                    break

                rows = parse_table_to_dicts(table)

                # Confirmed real-world bug: clicking "next" sometimes doesn't
                # actually advance the page (button exists but is functionally
                # disabled in a way our disabled-attribute check didn't catch),
                # which caused the same page to be re-scraped up to max_pages
                # times. Comparing content to the previous page catches this
                # regardless of why the click didn't work, and is more robust
                # than trying to perfectly detect every possible "disabled"
                # button convention.
                # Order-INDEPENDENT comparison -- confirmed real-world need:
                # clicking "next" on a single-page roster appears to reshuffle
                # row order rather than truly repeating identical content,
                # which made the original order-sensitive check never trigger
                # (every "page" looked different even though it was the same
                # 21 players every time) -- this was the direct cause of the
                # 6+ minute runtime, since every single-page team ran all the
                # way to max_pages before stopping.
                current_signature = frozenset(row.get("PLAYER", "") for row in rows)
                if current_signature == previous_signature:
                    print(f"  Page {page_num} of {url}: identical to previous page -- "
                          f"reached the end, stopping (pagination click had no further effect)")
                    break

                print(f"  Page {page_num} of {url}: parsed {len(rows)} rows")
                all_rows.extend(rows)
                previous_signature = current_signature

                next_button = self._find_next_page_button(page)
                if next_button is None:
                    break
                try:
                    next_button.click()
                    page.wait_for_timeout(wait_ms)
                except Exception as e:
                    print(f"  Couldn't click next-page control ({e}) -- stopping at page {page_num}")
                    break

            browser.close()
        return all_rows

    @staticmethod
    def _find_next_page_button(page):
        """Looks for a clickable 'next page' control using several common
        patterns. Returns None if nothing found or the only candidate
        looks disabled (meaning we're already on the last page)."""
        selectors = [
            'button[aria-label*="next" i]',
            '[role="button"][aria-label*="next" i]',
            'a[aria-label*="next" i]',
            'button:has-text("Next")',
        ]
        for selector in selectors:
            try:
                el = page.query_selector(selector)
                if el is None:
                    continue
                if el.get_attribute("aria-disabled") == "true" or el.get_attribute("disabled") is not None:
                    continue
                return el
            except Exception:
                continue
        return None

    def _fetch_soup_rendered(self, url: str, wait_ms: int = 4000) -> BeautifulSoup:
        """Fallback for when the plain-HTTP fetch finds only an empty
        skeleton table -- renders the page with a real (headless) browser
        so JavaScript-inserted content shows up, same approach as
        waves_scraper.py."""
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(wait_ms)
            html = page.content()
            browser.close()
        return BeautifulSoup(html, "html.parser")

    def _fetch_soup_with_rendering_fallback(self, url: str, required: list[str], forbidden: list[str] = ()):
        """Tries the fast plain-HTTP path first; if it doesn't find a
        table matching the expected headers, retries with Playwright
        rendering before giving up."""
        soup = self.fetch_soup(url)
        table = find_table_by_headers(soup, required=required, forbidden=forbidden)
        if table is not None:
            return soup, table

        print(f"  Plain fetch found no matching table on {url} -- retrying with a rendered "
              f"browser (this page appears to load its stats table via JavaScript)...")
        try:
            soup = self._fetch_soup_rendered(url)
        except ImportError:
            print(f"  Playwright isn't installed -- run 'pip install playwright' and "
                  f"'playwright install chromium' to enable this fallback. Skipping {url} for now.")
            return soup, None
        table = find_table_by_headers(soup, required=required, forbidden=forbidden)
        return soup, table

    @staticmethod
    def _print_structure_diagnostic(soup: BeautifulSoup, url: str):
        """When no matching <table> is found, this digs into what IS on
        the page so we can tell what's actually going on instead of
        guessing blind. Checks for the real <table> content, then for
        common React-style div-based "table" patterns (a lot of modern
        sites build grids out of styled <div>s instead of real <table>
        HTML elements)."""
        print(f"  [diagnostic] {url}")

        tables = soup.find_all("table")
        print(f"    Real <table> elements found: {len(tables)}")
        for i, t in enumerate(tables):
            header_row = t.find("tr")
            header_text = header_row.get_text(" | ", strip=True) if header_row else "(no rows at all)"
            print(f"      Table {i}: header/first row = {header_text[:200]}")

        # Check for div-based grid patterns (common in React apps: role="table"/"row"/"cell",
        # or class names containing "table"/"grid"/"row")
        role_tables = soup.find_all(attrs={"role": "table"})
        role_rows = soup.find_all(attrs={"role": "row"})
        print(f"    Elements with role='table': {len(role_tables)}, role='row': {len(role_rows)}")

        grid_like = [tag for tag in soup.find_all(True, class_=True)
                     if any(kw in " ".join(tag.get("class", [])).lower()
                            for kw in ("table", "grid", "stats-row"))]
        print(f"    Elements with a class containing 'table'/'grid'/'stats-row': {len(grid_like)}")
        if grid_like:
            sample_classes = set(" ".join(tag.get("class", [])) for tag in grid_like[:5])
            print(f"    Sample class names: {sample_classes}")

        # Does the page mention any player name we're looking for at all, anywhere in the text?
        body_text = soup.get_text(" ", strip=True)
        print(f"    Total visible text length on page: {len(body_text)} characters")
        if len(body_text) < 500:
            print(f"    Full page text (page is very short, showing all of it): {body_text[:500]}")

    def scrape_team_hitting(self, hitting_url: str) -> dict[str, HittingSnapshot]:
        """Returns {player_name: HittingSnapshot} for every hitter on the
        team page, across ALL pages if the roster is paginated."""
        rows = self._fetch_all_rows_paginated(hitting_url, required=["AB", "AVG"], forbidden=["ERA", "WHIP"])
        if not rows:
            return {}

        results = {}
        for row in rows:
            name = self._extract_player_name(row)
            if not name:
                continue
            results[name] = HittingSnapshot(
                G=to_int(row.get("G")), AB=to_int(row.get("AB")), H=to_int(row.get("H")),
                doubles=to_int(row.get("2B")), triples=to_int(row.get("3B")),
                HR=to_int(row.get("HR")), RBI=to_int(row.get("RBI")),
                BB=to_int(row.get("BB")), SO=to_int(row.get("SO")),
                AVG=to_float(row.get("AVG"), default=0.0),  # copied straight from site
            )
        return results

    def scrape_team_pitching(self, pitching_url: str) -> dict[str, PitchingSnapshot]:
        """Returns {player_name: PitchingSnapshot} for every pitcher on the
        team page, across ALL pages if the roster is paginated."""
        rows = self._fetch_all_rows_paginated(pitching_url, required=["ERA", "WHIP"])
        if not rows:
            return {}

        results = {}
        for row in rows:
            name = self._extract_player_name(row)
            if not name:
                continue
            ip_raw = row.get("IP", "0.0")

            era_raw = row.get("ERA")
            if era_raw is None and row.get("") is not None:
                # Confirmed real pattern (seen consistently across Hyannis,
                # Harwich, and Orleans pitching pages): this platform's
                # default-sorted column (ERA, on every page checked so far)
                # renders with ONLY a sort-arrow icon and no visible "ERA"
                # text at all -- likely conveyed via aria-label/title instead
                # of a text node, which get_text() can't see. Its header
                # collapses to an empty string, but it reliably sits in the
                # same position (right after "L"), so its value is recovered
                # from the "" key rather than silently defaulting to 0.00.
                era_raw = row.get("")

            results[name] = PitchingSnapshot(
                W=to_int(row.get("W")), L=to_int(row.get("L")),
                ip_outs=ip_string_to_outs(ip_raw) if ip_raw not in ("", "-") else 0,
                H=to_int(row.get("H")), R=to_int(row.get("R")), ER=to_int(row.get("ER")),
                HR=to_int(row.get("HR")), HB=to_int(row.get("HB")), BB=to_int(row.get("BB")),
                SO=to_int(row.get("SO")),
                ERA=to_float(era_raw, default=0.0),    # copied straight from site
                WHIP=to_float(row.get("WHIP"), default=0.0),  # copied straight from site
                AVG=to_float(row.get("AVG"), default=0.0),    # opponents' AVG, copied straight from site
            )
        return results

    # Position codes that appear appended to the player name/jersey blob
    # (confirmed real examples: "6 Carter C Johnstone Johnstone 3B 6", etc.)
    _POSITION_CODES = {"P", "C", "1B", "2B", "3B", "SS", "LF", "CF", "RF",
                        "DH", "OF", "IF", "UTL", "UTIL", "INF"}

    @classmethod
    def _extract_player_name(cls, row: dict) -> str:
        """The PLAYER cell on this platform contains a LOT more than just
        the name, all concatenated together -- confirmed real example:
        '4 Dominic D Longo II Longo 3B 4 \u200c \u200c \u200c' packs in a
        jersey number, first name, first initial, last name, a suffix
        (Jr./II/III), the last name AGAIN, a position code, the jersey
        number again, and zero-width-space padding characters.

        This strips the jersey numbers (leading/trailing numeric tokens),
        strips the trailing position code, then takes the FIRST remaining
        token as the first name and the LAST remaining token as the last
        name -- deliberately not trying to perfectly reconstruct suffixes
        or multi-word surnames, since first-name + last-name-fragment is
        enough for the fuzzy matcher to correctly identify the player
        (confirmed against every real example seen so far, including
        multi-word surnames like "St. Pierre" -> matches on "Pierre").
        """
        raw = row.get("PLAYER", "").strip()
        if not raw:
            return ""

        tokens = [t for t in raw.replace("\u200c", " ").split() if t]
        if not tokens:
            return ""

        if tokens[0].isdigit():
            tokens = tokens[1:]
        if tokens and tokens[-1].isdigit():
            tokens = tokens[:-1]
        if tokens and tokens[-1].upper() in cls._POSITION_CODES:
            tokens = tokens[:-1]

        if len(tokens) < 2:
            return raw

        return f"{tokens[0]} {tokens[-1]}"
