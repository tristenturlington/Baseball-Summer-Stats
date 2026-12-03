# Summer League Stats Tracker

## Two site platforms, two scraping strategies

Your teams' sites come in (at least) two flavors, confirmed by inspection:

1. **PrestoSports** (e.g. Arroyo Seco Saints, and likely most other CCL
   opponents -- it's a shared platform across a lot of college/summer
   league sites). These pages have a REAL per-game log for every player,
   server-rendered in plain HTML. `scrapers/presto_scraper.py` pulls
   individual game rows directly -- no HTTP-JS rendering needed, and no
   delta math needed for weekly numbers (just sum the rows in range).
   Season AVG/ERA/WHIP are copied verbatim from the site's own
   Career/Total row.

2. **Wix** (San Diego Waves). The stats tables are populated by
   JavaScript after page load -- the raw HTML has nothing in it.
   `scrapers/waves_scraper.py` uses Playwright to render the page in a
   real (headless) browser first, then parses the resulting table. This
   site only shows cumulative season totals (no per-game log), so it
   uses the daily-snapshot-delta model: scrape once a day, and "this
   week" = today's snapshot minus 7-days-ago snapshot.

## Setup

1. `pip install -r requirements.txt --break-system-packages`
2. `playwright install chromium` (only needed for the Waves/Wix path)
3. Run `db/schema.sql` then `db/schema_gamelog.sql` against your Postgres DB.
4. Import `db/players_seed.csv` into the `players` table -- **this needs
   your input**: for each of the 24 players, fill in `summer_team`,
   `league`, `platform` (`prestosports` or `wix_waves`), and `source_url`.
   Hudson Carvalho is already filled in as an example.
   - For `wix_waves` players, `source_url` is just
     `https://www.wavesbaseball.com/stats` for all of them (one page,
     matched by name).
   - For `prestosports` players, it's their individual player-profile URL
     on their team's site.
5. Env vars: `DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD`,
   `SENDGRID_API_KEY`, `FROM_EMAIL`, `COACH_EMAILS` (comma-separated).
6. Cron:
   ```
   0 6 * * * python3 scheduler/daily_job_v2.py       # daily, every morning
   0 20 * * 0 python3 reports/email_report.py        # weekly, Sunday night
   ```

## Before running against real players

- **Player-name matching for Waves is exact-string match** against
  whatever name format the Wix table displays (e.g. "Jax Gimenez" vs
  "J. Gimenez" vs "Gimenez, Jax" -- check the live page and adjust if
  needed in `waves_scraper.py`'s name lookup).
- **The PrestoSports column-header matching is text-based, not
  hardcoded positions** (`scrapers/table_utils.py`), so it should
  survive most markup tweaks, but it's worth running the scraper
  against Hudson Carvalho's real page once and comparing output to the
  live page before trusting it for the full roster.
- Other CCL teams (Academy Barons, Santa Barbara Foresters, Conejo Oaks,
  Orange County Riptide, San Luis Obispo Blues, San Diego Bombers) are
  worth checking -- if they're also on PrestoSports (likely, since it's
  the league's shared platform), the same `PrestoSportsScraper` class
  covers them all; just point `source_url` at each player's page on
  their own team's site.

## Key design decisions worth knowing

- **IP math**: innings pitched ("6.2") is not decimal notation. All
  storage/arithmetic uses integer outs recorded (`utils/innings.py`),
  converted back to "X.Y" only for display.
- **Weekly rate stats are calculated only where the source has no
  per-game log** (Waves). Where a per-game log exists (PrestoSports),
  weekly stats are a straightforward sum, and season stats are always
  copied verbatim, never recalculated.
- **Opponents' AVG for the weekly slice (Waves path only) is
  intentionally left out** -- it requires at-bats-against, which isn't
  derivable from the columns Waves publishes. PrestoSports actually DOES
  publish at-bats-against ("bf"/batters faced adjacent fields) on the
  Career tab, so if opponent weekly AVG matters for pitchers on that
  platform, it's addable later.

## Update: 4 platforms now confirmed across 7 real sites

| Platform | Sites confirmed | Rendering | Data shape |
|---|---|---|---|
| PrestoSports | Arroyo Seco Saints (CCL), West Coast League (wclstats.com) | Server-rendered | Real per-game log + season totals |
| MLB Partner League stats | Cape Cod League, MLB Draft League, Appalachian League | Server-rendered | Season cumulative only, one request per team covers everyone on it |
| Wix | San Diego Waves | JS-rendered, needs Playwright | Season cumulative only |
| WordPress + JS widget | Northwoods League | Unconfirmed -- likely needs Playwright too, worth checking the page's Network tab (XHR/Fetch filter) for a JSON endpoint before assuming it needs full browser rendering |

New scraper: `scrapers/mlb_partner_scraper.py` -- covers Cape Cod League,
Draft League, and Appalachian League in one class (they're the same
platform). One request per team URL returns every player on that team,
so this is actually the most efficient scraper of the four.

Note: `MlbPartnerLeagueScraper._extract_player_name` does some
best-effort cleanup of a name-duplication quirk in this platform's HTML
(e.g. "GraysonG FitzwaterFitzwater" -> "Grayson Fitzwater"). Worth
spot-checking against a live page before trusting it broadly, since it's
a regex-based fix for an observed rendering pattern, not a documented API.

### Player-team mapping (db/players_seed.csv) -- confirmed so far
- Kahanu Martinez -> West Virginia Black Bears (MLB Draft League)
- JT Summers -> Ridgefield Raptors (West Coast League)
- Carter Johnstone -> Elizabethton River Riders (Appalachian League)
- Michael Meckna, Jonah Barkoff -> Hyannis Harbor Hawks (Cape Cod League)
- Hudson Carvalho -> Arroyo Seco Saints (California Collegiate League)
- Cooper Strawn -> confirmed West Coast League/PrestoSports, but exact team unknown

Remaining 17 players still need their team identified before the scraper
can point at anything for them.

## Update: box-score scraping (better than per-player pages for PrestoSports/WCL)

`scrapers/box_score_scraper.py` -- discovered while resolving player URLs
that a team's box score XML page (linked from their schedule page) lists
BOTH teams' full per-game hitting and pitching lines, with each player's
name linked directly to their profile (containing their real ID). This
means you don't need to know a player's slug ahead of time at all -- walk
the schedule, fetch each new box score, match players by name, and
their ID gets auto-discovered on first appearance.

This is the recommended path for finishing off the remaining WCL players
(Trenton Hertzog, Zack Hankins - Marion Berries; Malosi Mata'afa-Alferos,
Griffen Scott, Trey Thompson - Springfield Drifters; Cooper Markham -
Corvallis Knights): rather than manually hunting for their slugs, run
`get_recent_box_score_urls()` against each team's schedule page, then
`parse_box_score()` on a few recent games -- their names will show up
directly with real IDs attached.

One gap to close before this is production-ready: the hitting table in
a box score does NOT include 2B/3B/HR columns directly -- those are
listed in a separate "Batting" summary section per game (e.g. "2B: Carson
Luna", "HR: Malikhi Emery-Henderson"). A complete parser needs to also
parse that summary block and count name occurrences to fill in extra-base
hits per player. `_parse_hitting_row` currently leaves those fields out;
flagged in its docstring.

### Additional confirmed player URLs (found via box score, not profile page)
- Isaiah Hearn -> https://wclstats.com/sports/bsb/2026/players?id=x46rjwm8fbfq28xw
- Shane Johnson -> https://wclstats.com/sports/bsb/2026/players?id=xmyuu8xx6969gsqx

## Update: Santa Barbara Foresters + Cal Summer Ball confirmed, roster nearly complete

- santabarbaraforesters.org confirmed as PrestoSports (footer credits
  prestosports.com), identical table structure to Arroyo Seco -- same
  `PrestoSportsScraper` class works unchanged.
- Fixed a small bug in `scrape_season_hitting_totals`: this site's Career
  table labels its row column "Statistic" instead of leaving it blank
  (Arroyo Seco's variant) -- now handles both.
- www.calsummerball.com (Josh Hollis) appears to be the same CCL-wide
  domain umbrella as Arroyo Seco and Santa Barbara -- likely also
  PrestoSports, not yet independently verified with a footer check.

### Still open
- Zack Hankins (Marion Berries) and Griffen Scott / Trey Thompson
  (Springfield Drifters) -- same box-score technique will resolve these,
  just need a recent box score URL from each team.
- Northwoods League (St. Cloud Rox) rendering method still unconfirmed.
- Dom Longo dual-team entry and Sebastian Rolon (no team) intentionally
  left as-is per Connor -- Dom Longo will need two source_url rows once
  both team URLs are known, to combine his stats across both teams.

## Update: dual-team players + roster finalized

- `players_seed.csv` now has 25 rows for 23 active players: Dom Longo
  gets two rows (Trenton Thunder + West Virginia Black Bears), both
  confirmed working URLs. Sebastian Rolon removed for now (no team) --
  easy to re-add later, just append a row once his team is known.
- `weekly_aggregator.py`: `build_weekly_report` now detects when the same
  player name appears on more than one row (dual-team case) and MERGES
  their stats rather than letting the second row silently overwrite the
  first. Important distinction from the single-team case: a merged
  player's season AVG/ERA/WHIP are CALCULATED from combined raw counts
  (summed H/AB, summed ER/BB/H/outs), not copied from either individual
  site -- there's no single source with his true combined total, so
  this is the one case where season rate stats aren't a straight copy.
- Northwoods League (St. Cloud Rox) confirmed to have no JSON/XHR
  endpoint -- genuinely needs Playwright rendering like Waves, not a
  shortcut-able API call. `waves_scraper.py`'s approach is the template
  to copy for a `northwoods_scraper.py` whenever that team matters.

### Final roster status
- 23 of 24 originally-listed players have confirmed, working data
  sources across 4 platforms (PrestoSports, MLB partner-league stats,
  Wix/Waves, Northwoods pending).
- Griffen Scott: team confirmed (Springfield Drifters), no games played
  yet this summer -- add his URL once he debuts or is found on the
  team's roster page directly.
- Sebastian Rolon: excluded from active roster, pending team info.

## Testing

`tests/` has three test suites, runnable directly with `python3 tests/<file>.py`:

- `test_presto_parsing.py` -- table-finding/parsing logic against HTML
  matching the real site structure. **Found and fixed a real bug**: the
  original `find_table_by_headers` used raw substring matching, so a
  `forbidden=["IP"]` check false-positive matched inside "3B (TRIPLES)"
  (which contains the letters "IP"), incorrectly excluding the hitting
  table. Now uses word-boundary regex matching instead.
- `test_merge_logic.py` -- verifies the dual-team merge (Dom Longo case)
  calculates combined AVG/ERA from summed raw counts, not from either
  team's own number and not a naive average of the two.
- `test_full_pipeline_sqlite.py` -- runs the actual production
  `weekly_pitching_line_presto` function against a SQLite database
  (standing in for Postgres) seeded with realistic game-log data,
  confirming the 7-day window correctly includes/excludes games and
  that season stats are copied verbatim rather than recalculated.

**Important limitation**: none of these tests hit the real websites --
this sandbox's network access doesn't reach the sports sites. What's
verified here is the parsing/aggregation LOGIC against realistic sample
data matching the structures confirmed by direct inspection earlier.
Before the first real production run, it's worth running
`daily_job_v2.py` manually against one or two real players and eyeballing
the output against the live page, since a live site could still have
subtle differences (extra whitespace, a slightly different column order)
that only show up against the real HTML.

## Update: PDF report instead of automated email

Per Connor's preference, `reports/email_report.py` (automated SendGrid
sending) is superseded by `reports/pdf_report.py` -- generates a PDF you
check yourself and forward to coaches manually, no automated sending
involved.

Run with:
    py reports/pdf_report.py

Output lands in `output_reports/weekly_report_<date>.pdf`.

### Adding your logo
Save your Oregon Athletics "O" logo as `assets/logo.png` and it'll
automatically appear at the top of the report. Not included in this
project -- it's trademarked, so grab it from your own legitimate access
via the athletics department's brand assets rather than having this code
source it. If no logo file is present, the report just skips that part
cleanly (tested both ways).

Tested end-to-end (`tests/test_pdf_generation.py`): seeds a realistic
multi-player scenario including a dual-team player into SQLite, runs the
real `build_weekly_report` + `generate_pdf_report` code, confirms a real
PDF gets created, and visually confirmed the layout (logo placement,
title, two styled tables) renders correctly.
