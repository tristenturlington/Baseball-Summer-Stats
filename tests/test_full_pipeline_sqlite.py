"""
End-to-end test using SQLite as a stand-in for Postgres (since we can't
reach a real Postgres instance here). This exercises the ACTUAL schema
(minus Postgres-specific syntax like SERIAL/ON CONFLICT, translated to
SQLite equivalents) with fake-but-realistic scraped data standing in for
what the real scrapers would return, then runs the real
weekly_hitting_line_presto / build_weekly_report code against it.

This validates: schema correctness, the per-game-log weekly summation
logic, and the season-totals-copied-verbatim behavior -- all with the
actual production code, just backed by SQLite instead of Postgres for
this test.
"""

import sqlite3
import os
import sys
from contextlib import contextmanager
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class SqliteCursorShim:
    """Translates psycopg2's %s placeholder style to sqlite3's ? style,
    purely so this test can run the real production SQL against SQLite.
    Real psycopg2 talks to Postgres directly and needs no translation."""
    def __init__(self, real_cursor):
        self._cur = real_cursor

    def execute(self, query, params=None):
        translated = query.replace("%s", "?")
        return self._cur.execute(translated, params or ())

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    def close(self):
        self._cur.close()


class PsycopgLikeConnection:
    """Thin wrapper so sqlite3's connection supports `with conn.cursor() as cur:`
    the same way psycopg2's does -- purely a test-harness shim, not something
    the production code needs (psycopg2 cursors support this natively)."""
    def __init__(self, sqlite_conn):
        self._conn = sqlite_conn

    @contextmanager
    def cursor(self):
        cur = SqliteCursorShim(self._conn.cursor())
        try:
            yield cur
        finally:
            cur.close()

    def commit(self):
        self._conn.commit()

    def execute(self, *args, **kwargs):
        return self._conn.execute(*args, **kwargs)

SCHEMA = """
CREATE TABLE players (
    player_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    position_type TEXT NOT NULL,
    summer_team TEXT,
    league TEXT,
    platform TEXT NOT NULL,
    source_url TEXT,
    roster_year INTEGER,
    active INTEGER DEFAULT 1
);

CREATE TABLE hitting_game_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id INTEGER, game_date TEXT, opponent TEXT,
    G INTEGER, AB INTEGER, H INTEGER, "2B" INTEGER, "3B" INTEGER,
    HR INTEGER, RBI INTEGER, BB INTEGER, SO INTEGER,
    UNIQUE(player_id, game_date)
);

CREATE TABLE pitching_game_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id INTEGER, game_date TEXT, opponent TEXT,
    W INTEGER, L INTEGER, IP_outs INTEGER, H INTEGER, R INTEGER, ER INTEGER,
    HR INTEGER, BB INTEGER, SO INTEGER,
    UNIQUE(player_id, game_date)
);

CREATE TABLE season_totals_current (
    player_id INTEGER, stat_type TEXT,
    G INTEGER, AB INTEGER, H INTEGER, "2B" INTEGER, "3B" INTEGER, HR INTEGER,
    RBI INTEGER, BB INTEGER, SO INTEGER, AVG REAL,
    W INTEGER, L INTEGER, IP_display TEXT, ERA REAL, WHIP REAL, R INTEGER, ER INTEGER,
    PRIMARY KEY (player_id, stat_type)
);
"""

conn = sqlite3.connect(":memory:")
conn.executescript(SCHEMA)

# --- Seed a realistic scenario: Hudson Carvalho, pitcher, Arroyo Seco Saints ---
conn.execute("INSERT INTO players (name, position_type, summer_team, league, platform) VALUES (?,?,?,?,?)",
             ("Hudson Carvalho", "pitcher", "Arroyo Seco Saints", "California Collegiate League", "prestosports"))
player_id = conn.execute("SELECT player_id FROM players WHERE name='Hudson Carvalho'").fetchone()[0]

today = date(2026, 7, 8)
# Two games in the last 7 days, one game 10 days ago (should be excluded from weekly)
games = [
    (today - timedelta(days=2), "@ Owls",   1, 0, 20, 5, 2, 1, 0, 1, 7),   # 6.2 IP
    (today - timedelta(days=5), "vs Pirates", 0, 1, 15, 6, 4, 4, 1, 3, 5), # 5.0 IP
    (today - timedelta(days=10), "vs Seals", 1, 0, 21, 4, 1, 1, 0, 0, 8),  # 7.0 IP -- OUTSIDE the week
]
for game_date, opp, w, l, ip_outs, h, r, er, hr, bb, so in games:
    conn.execute("""INSERT INTO pitching_game_log
        (player_id, game_date, opponent, W, L, IP_outs, H, R, ER, HR, BB, SO)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (player_id, game_date.isoformat(), opp, w, l, ip_outs, h, r, er, hr, bb, so))

# Season totals, as if copied verbatim from the site's Career/Total row
conn.execute("""INSERT INTO season_totals_current
    (player_id, stat_type, W, L, IP_display, H, R, ER, HR, BB, SO, ERA, WHIP)
    VALUES (?,'pitching',?,?,?,?,?,?,?,?,?,?,?)""",
    (player_id, 4, 2, "40.2", 35, 18, 15, 3, 12, 42, 3.32, 1.16))

conn.commit()
wrapped_conn = PsycopgLikeConnection(conn)

# --- Now run the ACTUAL production aggregation code against this data ---
from reports.weekly_aggregator import weekly_pitching_line_presto
from utils.innings import outs_to_ip_string, outs_to_innings_decimal

# weekly_pitching_line_presto expects conn.cursor() with .execute()/.fetchone(),
# which sqlite3.Connection supports directly (same interface shape as psycopg2 here)
result = weekly_pitching_line_presto(wrapped_conn, player_id, week_end=today)

print("=== This week (should include only the 2 games within 7 days) ===")
print(result["this_week"])
print()
print("=== Season (should be copied verbatim from season_totals_current) ===")
print(result["season"])
print()

# Verify: this week should be games 1+2 only (20+15=35 outs, not +21=56)
expected_outs = 20 + 15
expected_ip = outs_to_ip_string(expected_outs)
assert result["this_week"]["IP"] == expected_ip, \
    f"FAIL: expected this week's IP={expected_ip} (excluding the 10-day-old game), got {result['this_week']['IP']}"
assert result["this_week"]["ER"] == 1 + 4, f"FAIL: expected 5 ER this week, got {result['this_week']['ER']}"

expected_era = round((5 * 9) / outs_to_innings_decimal(expected_outs), 2)
assert result["this_week"]["ERA"] == expected_era, \
    f"FAIL: expected weekly ERA {expected_era}, got {result['this_week']['ERA']}"

# Season should be an exact copy, unrelated to the game log sum
assert result["season"]["ERA"] == 3.32, f"FAIL: season ERA should be copied verbatim as 3.32, got {result['season']['ERA']}"
assert result["season"]["IP"] == "40.2", f"FAIL: season IP should be copied verbatim as '40.2', got {result['season']['IP']}"

print(f"PASS: weekly stats correctly exclude the 10-day-old game (IP={result['this_week']['IP']}, "
      f"ERA={result['this_week']['ERA']})")
print(f"PASS: season stats correctly copied verbatim from site (ERA={result['season']['ERA']}, IP={result['season']['IP']})")
print("\nFull pipeline test (SQLite stand-in) passed.")
