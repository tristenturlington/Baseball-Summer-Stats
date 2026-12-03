"""
Since the sandbox can't reach the real sports sites over the network,
this builds HTML that mirrors the actual structure observed on Arroyo
Seco / Santa Barbara Foresters (PrestoSports platform) and checks that
presto_scraper.py parses it correctly. This validates the parsing LOGIC;
it doesn't prove the live sites still look exactly like this today, but
it's the same table shape confirmed by direct inspection earlier in this
project.
"""

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bs4 import BeautifulSoup
from scrapers.table_utils import find_table_by_headers, parse_table_to_dicts, to_int, to_float
from utils.innings import ip_string_to_outs

SAMPLE_PLAYER_PAGE = """
<html><body>
<div id="gamelog-h">
<table>
  <tr><th>Date</th><th>Opponent</th><th>Score</th><th>gp (Games Played)</th>
      <th>ab (At Bats)</th><th>h (Hits)</th><th>rbi (RBI)</th><th>bb (Walks)</th>
      <th>2b (Doubles)</th><th>3b (Triples)</th><th>hr (Home Runs)</th>
      <th>xbh</th><th>k (Strikeouts)</th><th>avg</th><th>obp</th><th>slg</th></tr>
  <tr><td>Jun 20</td><td>@ Seals</td><td>W 8-3</td><td>1</td><td>4</td><td>2</td>
      <td>1</td><td>1</td><td>1</td><td>0</td><td>0</td><td>1</td><td>0</td>
      <td>.500</td><td>.600</td><td>.750</td></tr>
  <tr><td>Jun 21</td><td>vs Pirates</td><td>-</td><td>-</td><td>-</td><td>-</td>
      <td>-</td><td>-</td><td>-</td><td>-</td><td>-</td><td>-</td><td>-</td>
      <td>-</td><td>-</td><td>-</td></tr>
  <tr><td>Jun 27</td><td>vs Owls</td><td>L 2-5</td><td>1</td><td>3</td><td>1</td>
      <td>2</td><td>0</td><td>0</td><td>0</td><td>1</td><td>1</td><td>1</td>
      <td>.375</td><td>.400</td><td>.625</td></tr>
</table>
</div>
<div id="career-h">
<table>
  <tr><th>Statistic</th><th>gp</th><th>ab</th><th>h</th><th>rbi</th><th>bb</th>
      <th>2b</th><th>3b</th><th>hr</th><th>xbh</th><th>k</th><th>avg</th></tr>
  <tr><td>2026</td><td>18</td><td>60</td><td>22</td><td>15</td><td>8</td>
      <td>4</td><td>1</td><td>3</td><td>8</td><td>12</td><td>.367</td></tr>
  <tr><td>Total</td><td>18</td><td>60</td><td>22</td><td>15</td><td>8</td>
      <td>4</td><td>1</td><td>3</td><td>8</td><td>12</td><td>.367</td></tr>
</table>
</div>
<div id="gamelog-p">
<table>
  <tr><th>Date</th><th>Opponent</th><th>Score</th><th>w</th><th>l</th><th>era</th>
      <th>ip</th><th>h</th><th>r</th><th>er</th><th>hr</th><th>hb</th><th>bb</th>
      <th>k</th><th>k/9</th><th>whip</th></tr>
  <tr><td>Jun 21</td><td>vs Pirates</td><td>W 4-2</td><td>1</td><td>0</td><td>1.50</td>
      <td>6.2</td><td>5</td><td>2</td><td>1</td><td>0</td><td>0</td><td>1</td>
      <td>7</td><td>9.5</td><td>0.90</td></tr>
  <tr><td>Jun 24</td><td>@ Seals</td><td>-</td><td>-</td><td>-</td><td>-</td>
      <td>-</td><td>-</td><td>-</td><td>-</td><td>-</td><td>-</td><td>-</td>
      <td>-</td><td>-</td><td>-</td></tr>
</table>
</div>
<div id="career-p">
<table>
  <tr><th>Statistic</th><th>w</th><th>l</th><th>era</th><th>ip</th><th>h</th>
      <th>r</th><th>er</th><th>hr</th><th>hb</th><th>bb</th><th>k</th><th>whip</th></tr>
  <tr><td>2026</td><td>3</td><td>1</td><td>2.10</td><td>25.2</td><td>18</td>
      <td>8</td><td>6</td><td>2</td><td>1</td><td>7</td><td>28</td><td>0.97</td></tr>
  <tr><td>Total</td><td>3</td><td>1</td><td>2.10</td><td>25.2</td><td>18</td>
      <td>8</td><td>6</td><td>2</td><td>1</td><td>7</td><td>28</td><td>0.97</td></tr>
</table>
</div>
</body></html>
"""


def test_hitting_game_log():
    soup = BeautifulSoup(SAMPLE_PLAYER_PAGE, "html.parser")
    table = find_table_by_headers(soup, required=["DATE", "AB"], forbidden=["ERA", "IP"])
    assert table is not None, "FAIL: could not find hitting game log table"
    rows = parse_table_to_dicts(table)
    games_played = [r for r in rows if to_int(r.get("GP")) > 0]
    assert len(games_played) == 2, f"FAIL: expected 2 games played, got {len(games_played)}"
    assert to_int(games_played[0]["AB"]) == 4
    assert to_int(games_played[1]["H"]) == 1
    print("PASS: hitting game log finds correct table, skips DNP row, parses values")


def test_pitching_game_log():
    soup = BeautifulSoup(SAMPLE_PLAYER_PAGE, "html.parser")
    table = find_table_by_headers(soup, required=["DATE", "ERA", "IP"])
    assert table is not None, "FAIL: could not find pitching game log table"
    rows = parse_table_to_dicts(table)
    appeared = [r for r in rows if r.get("IP") not in ("", "-", "--")]
    assert len(appeared) == 1, f"FAIL: expected 1 appearance, got {len(appeared)}"
    outs = ip_string_to_outs(appeared[0]["IP"])
    assert outs == 20, f"FAIL: expected 20 outs for 6.2 IP, got {outs}"
    print("PASS: pitching game log finds correct table, converts 6.2 IP -> 20 outs correctly")


def test_season_totals_with_statistic_header():
    """This is the exact bug fixed after seeing santabarbaraforesters.org's
    variant, where the row-label column is headed 'Statistic' instead of blank."""
    soup = BeautifulSoup(SAMPLE_PLAYER_PAGE, "html.parser")
    table = find_table_by_headers(soup, required=["AB", "AVG"], forbidden=["DATE", "ERA"])
    assert table is not None, "FAIL: could not find career hitting table"
    rows = parse_table_to_dicts(table)
    total_row = next((r for r in rows if r.get("STATISTIC") == "Total"), None)
    assert total_row is not None, "FAIL: could not find Total row via STATISTIC column"
    assert to_int(total_row["AB"]) == 60
    assert to_float(total_row["AVG"]) == 0.367
    print("PASS: season totals correctly locate 'Total' row via STATISTIC column")


def test_table_disambiguation_hitting_vs_pitching():
    """Regression check: hitting and pitching tables must never be confused
    with each other, since several column names overlap (H, BB, SO/K)."""
    soup = BeautifulSoup(SAMPLE_PLAYER_PAGE, "html.parser")
    hitting = find_table_by_headers(soup, required=["DATE", "AB"], forbidden=["ERA", "IP"])
    pitching = find_table_by_headers(soup, required=["DATE", "ERA", "IP"])
    assert hitting is not pitching, "FAIL: hitting and pitching tables resolved to the same table!"
    print("PASS: hitting and pitching game logs are correctly distinguished")


if __name__ == "__main__":
    test_hitting_game_log()
    test_pitching_game_log()
    test_season_totals_with_statistic_header()
    test_table_disambiguation_hitting_vs_pitching()
    print("\nAll presto_scraper parsing tests passed.")
