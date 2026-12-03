"""
Scraper for wavesbaseball.com/stats.

BREAKTHROUGH (found via Connor's own browser dev tools, not something
reachable through automated search): the visible stats table is actually
rendered inside an IFRAME from a third-party Wix app called "Wix Visual
Data" (hosted at wix-visual-data.appspot.com), which lets a site owner
upload a spreadsheet and display it as a table. The underlying data
comes from a clean JSON API:

    https://wix-visual-data.appspot.com/api/file?instance=<TOKEN>&compId=<COMP_ID>&originCompId=&isSite=true

...which returns `{"csvData": "Number,Last,First,GP,PA,AB,AVG,...\r\n..."}`
-- real, clean CSV text, confirmed against Tyler Wick's actual real stat
line. This is a MUCH better data source than trying to scrape the
rendered DOM table (which never worked, even with extensive Playwright
tuning) -- it's the platform's own real backend.

The catch: the `instance` token is a signed, time-limited value tied to
a specific page load -- it can't be hardcoded once and reused forever.
This scraper solves that by using Playwright to load the real page once
per run, extracting the iframe's actual `src` URL (which contains a
fresh instance token every time), then making a plain `requests` call to
the file API using that freshly-extracted token -- Playwright is only
used to grab the token, not to scrape the visible table itself.

Confirmed required headers for the file API call (from a captured
`curl` command): `referer` must be the iframe's OWN url (same-origin),
not wavesbaseball.com itself -- a same-origin fetch, not a cross-site one.
"""

import csv
import io
import time
from urllib.parse import urlparse, parse_qs

import requests

from scrapers.base_scraper import HittingSnapshot, PitchingSnapshot


class WavesScraper:
    STATS_URL = "https://www.wavesbaseball.com/stats"

    def __init__(self, wait_ms: int = 6000):
        self.wait_ms = wait_ms
        self._hitting_iframe_src = None
        self._pitching_iframe_src = None
        self._discovered = False

    def _discover_iframe_urls(self):
        """Loads the real page once with Playwright, finds every Wix
        Visual Data iframe on it, and classifies each as hitting or
        pitching based on its actual CSV header row (AVG/OBP/SLG =
        hitting, ERA/WHIP = pitching) -- rather than assuming a fixed
        compId, since there was no way to confirm which compId is which
        without fetching each one."""
        from playwright.sync_api import sync_playwright

        iframe_srcs = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            # "networkidle" is unreliable here -- confirmed real failure:
            # it requires ALL network activity to fully stop, which may
            # never happen on a page with ongoing background analytics/ad
            # requests, causing Playwright's own 30s navigation timeout to
            # trip before the page even finishes loading. "domcontentloaded"
            # fires much sooner and more reliably; the extra fixed wait
            # below still gives iframes time to load their own content.
            page.goto(self.STATS_URL, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(self.wait_ms)

            for frame in page.frames:
                if "wix-visual-data.appspot.com" in frame.url:
                    iframe_srcs.append(frame.url)

            browser.close()

        print(f"    Found {len(iframe_srcs)} Wix Visual Data iframe(s) on the page.")

        for i, src in enumerate(iframe_srcs):
            if i > 0:
                time.sleep(2)  # small gap between hitting the same endpoint twice
            csv_text = self._fetch_csv_from_iframe_src(src)
            if csv_text is None:
                continue
            header_line = csv_text.split("\n", 1)[0].upper()
            if "AVG" in header_line and "OBP" in header_line:
                self._hitting_iframe_src = src
                print("    Classified one iframe as HITTING stats.")
            elif "ERA" in header_line or "WHIP" in header_line:
                self._pitching_iframe_src = src
                print("    Classified one iframe as PITCHING stats.")

        self._discovered = True

    @staticmethod
    def _build_file_url(iframe_src: str):
        """Given an iframe's src URL (which contains instance+compId as
        query params), builds the corresponding api/file URL. Returns
        (file_url, referer) or None if the iframe src doesn't have the
        expected params."""
        parsed = urlparse(iframe_src)
        qs = parse_qs(parsed.query)
        instance = qs.get("instance", [None])[0]
        comp_id = qs.get("compId", [None])[0]
        if not instance or not comp_id:
            return None
        file_url = (f"https://wix-visual-data.appspot.com/api/file?instance={instance}"
                    f"&compId={comp_id}&originCompId=&isSite=true")
        return file_url, iframe_src

    def _fetch_csv_from_iframe_src(self, iframe_src: str, max_retries: int = 3):
        built = self._build_file_url(iframe_src)
        if built is None:
            return None
        file_url, referer = built

        headers = {
            "accept": "application/json, text/plain, */*",
            "referer": referer,
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "same-origin",
            "user-agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
        }

        for attempt in range(1, max_retries + 1):
            try:
                resp = requests.get(file_url, headers=headers, timeout=45)
                resp.raise_for_status()
                data = resp.json()
                return data.get("csvData")
            except Exception as e:
                if attempt < max_retries:
                    print(f"    Attempt {attempt}/{max_retries} failed fetching CSV "
                          f"({e}) -- retrying...")
                    time.sleep(3)
                else:
                    print(f"    Failed fetching CSV from iframe {iframe_src[:80]}... "
                          f"after {max_retries} attempts: {e}")
        return None

    def scrape_all_hitters(self) -> dict:
        if not self._discovered:
            self._discover_iframe_urls()
        if self._hitting_iframe_src is None:
            print("    No hitting-stats iframe found/classified.")
            return {}

        csv_text = self._fetch_csv_from_iframe_src(self._hitting_iframe_src)
        if csv_text is None:
            return {}

        results = {}
        for row in csv.DictReader(io.StringIO(csv_text)):
            first = (row.get("First") or "").strip()
            last = (row.get("Last") or "").strip()
            name = f"{first} {last}".strip()
            if not name:
                continue

            def _int(key, default=0):
                try:
                    return int(row.get(key, default) or default)
                except ValueError:
                    return default

            def _flt(key):
                try:
                    return float(row.get(key))
                except (ValueError, TypeError):
                    return None

            results[name] = HittingSnapshot(
                G=_int("GP"), AB=_int("AB"), H=_int("H"),
                doubles=_int("2B"), triples=_int("3B"), HR=_int("HR"),
                RBI=_int("RBI"), BB=_int("BB"), SO=_int("SO"),
                AVG=_flt("AVG"),  # copied straight from site
            )
        return results

    def scrape_all_pitchers(self) -> dict:
        if not self._discovered:
            self._discover_iframe_urls()
        if self._pitching_iframe_src is None:
            print("    No pitching-stats iframe found/classified.")
            return {}

        csv_text = self._fetch_csv_from_iframe_src(self._pitching_iframe_src)
        if csv_text is None:
            return {}

        from utils.innings import ip_string_to_outs

        results = {}
        for row in csv.DictReader(io.StringIO(csv_text)):
            first = (row.get("First") or "").strip()
            last = (row.get("Last") or "").strip()
            name = f"{first} {last}".strip()
            if not name:
                continue

            def _int(key, default=0):
                try:
                    return int(row.get(key, default) or default)
                except ValueError:
                    return default

            def _flt(key):
                try:
                    return float(row.get(key))
                except (ValueError, TypeError):
                    return None

            ip_raw = row.get("IP", "0.0")
            results[name] = PitchingSnapshot(
                W=_int("W"), L=_int("L"),
                ip_outs=ip_string_to_outs(ip_raw) if ip_raw not in ("", "-") else 0,
                H=_int("H"), R=_int("R"), ER=_int("ER"), HR=_int("HR"),
                HB=_int("HB"), BB=_int("BB"), SO=_int("SO"),
                ERA=_flt("ERA"), WHIP=_flt("WHIP"), AVG=_flt("AVG"),
            )
        return results
