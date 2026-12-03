"""
Full integration test: seeds a realistic multi-player scenario (including
a dual-team Dom-Longo-style player) into SQLite, runs the REAL
build_weekly_report + generate_pdf_report code, and confirms an actual
PDF file gets created with real content in it.
"""

import os
import sys
import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SCHEMA = """
CREATE TABLE players (
    player_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, position_type TEXT NOT NULL,
    summer_team TEXT, league TEXT, platform TEXT NOT NULL,
    source_url TEXT, roster_year INTEGER, active INTEGER DEFAULT 1
);
CREATE TABLE hitting_game_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, player_id INTEGER, game_date TEXT, opponent TEXT,
    G INTEGER, AB INTEGER, H INTEGER, "2B" INTEGER, "3B" INTEGER, HR INTEGER, RBI INTEGER, BB INTEGER, SO INTEGER,
    UNIQUE(player_id, game_date)
);
CREATE TABLE pitching_game_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, player_id INTEGER, game_date TEXT, opponent TEXT,
    W INTEGER, L INTEGER, IP_outs INTEGER, H INTEGER, R INTEGER, ER INTEGER, HR INTEGER, BB INTEGER, SO INTEGER,
    UNIQUE(player_id, game_date)
);
CREATE TABLE season_totals_current (
    player_id INTEGER, stat_type TEXT,
    G INTEGER, AB INTEGER, H INTEGER, "2B" INTEGER, "3B" INTEGER, HR INTEGER, RBI INTEGER, BB INTEGER, SO INTEGER, AVG REAL,
    W INTEGER, L INTEGER, IP_display TEXT, ERA REAL, WHIP REAL, R INTEGER, ER INTEGER,
    PRIMARY KEY (player_id, stat_type)
);
CREATE TABLE hitting_snapshot_daily (
    id INTEGER PRIMARY KEY AUTOINCREMENT, player_id INTEGER, snapshot_date TEXT,
    G INTEGER, AB INTEGER, H INTEGER, "2B" INTEGER, "3B" INTEGER, HR INTEGER, RBI INTEGER, BB INTEGER, SO INTEGER, AVG REAL,
    scraped_at TEXT,
    UNIQUE(player_id, snapshot_date)
);
CREATE TABLE pitching_snapshot_daily (
    id INTEGER PRIMARY KEY AUTOINCREMENT, player_id INTEGER, snapshot_date TEXT,
    W INTEGER, L INTEGER, IP_outs INTEGER, H INTEGER, R INTEGER, ER INTEGER, HR INTEGER, HB INTEGER, BB INTEGER, SO INTEGER,
    ERA REAL, WHIP REAL, AVG REAL, scraped_at TEXT,
    UNIQUE(player_id, snapshot_date)
);
"""

class SqliteCursorShim:
    def __init__(self, real_cursor):
        self._cur = real_cursor
    def execute(self, query, params=None):
        return self._cur.execute(query.replace("%s", "?"), params or ())
    def fetchone(self):
        return self._cur.fetchone()
    def fetchall(self):
        return self._cur.fetchall()
    def close(self):
        self._cur.close()

class PsycopgLikeConnection:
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
    def execute(self, *a, **k):
        return self._conn.execute(*a, **k)

conn = sqlite3.connect(":memory:")
conn.executescript(SCHEMA)
today = date(2026, 7, 8)

# Player 1: a hitter with a good week
conn.execute("INSERT INTO players (name, position_type, summer_team, league, platform) VALUES (?,?,?,?,?)",
             ("Isaiah Hearn", "hitter", "Ridgefield Raptors", "West Coast League", "prestosports"))
p1 = conn.execute("SELECT player_id FROM players WHERE name='Isaiah Hearn'").fetchone()[0]
for d, ab, h, hr, rbi, bb, so in [(today - timedelta(days=1), 4, 2, 1, 3, 1, 0), (today - timedelta(days=4), 3, 1, 0, 0, 2, 1)]:
    conn.execute("""INSERT INTO hitting_game_log (player_id, game_date, opponent, G, AB, H, "2B","3B",HR,RBI,BB,SO)
                     VALUES (?,?,?,1,?,?,0,0,?,?,?,?)""", (p1, d.isoformat(), "opp", ab, h, hr, rbi, bb, so))
conn.execute("""INSERT INTO season_totals_current (player_id, stat_type, G, AB, H, "2B","3B",HR,RBI,BB,SO,AVG)
                VALUES (?,'hitting',27,95,32,11,1,5,32,14,20,0.337)""", (p1,))

# Player 2: a pitcher
conn.execute("INSERT INTO players (name, position_type, summer_team, league, platform) VALUES (?,?,?,?,?)",
             ("Hudson Carvalho", "pitcher", "Arroyo Seco Saints", "California Collegiate League", "prestosports"))
p2 = conn.execute("SELECT player_id FROM players WHERE name='Hudson Carvalho'").fetchone()[0]
conn.execute("""INSERT INTO pitching_game_log (player_id, game_date, opponent, W, L, IP_outs, H, R, ER, HR, BB, SO)
                VALUES (?,?,?,1,0,20,5,2,1,0,1,7)""", (p2, (today - timedelta(days=2)).isoformat(), "@ Owls"))
conn.execute("""INSERT INTO season_totals_current (player_id, stat_type, W, L, IP_display, H, R, ER, HR, BB, SO, ERA, WHIP)
                VALUES (?,'pitching',4,2,'40.2',35,18,15,3,12,42,3.32,1.16)""", (p2,))

# Player 3: dual-team hitter (Dom-Longo style) -- two rows, same name, two teams
conn.execute("INSERT INTO players (name, position_type, summer_team, league, platform) VALUES (?,?,?,?,?)",
             ("Dom Longo", "hitter", "Trenton Thunder", "MLB Draft League", "wix_waves"))
p3a = conn.execute("SELECT player_id FROM players WHERE name='Dom Longo' AND summer_team='Trenton Thunder'").fetchone()[0]
conn.execute("INSERT INTO players (name, position_type, summer_team, league, platform) VALUES (?,?,?,?,?)",
             ("Dom Longo", "hitter", "West Virginia Black Bears", "MLB Draft League", "wix_waves"))
p3b = conn.execute("SELECT player_id FROM players WHERE name='Dom Longo' AND summer_team='West Virginia Black Bears'").fetchone()[0]

for pid, d, ab, h in [(p3a, today - timedelta(days=1), 5, 2), (p3b, today - timedelta(days=3), 4, 1)]:
    conn.execute("""INSERT INTO hitting_snapshot_daily (player_id, snapshot_date, G, AB, H, "2B","3B",HR,RBI,BB,SO,AVG)
                     VALUES (?,?,10,?,?,0,0,0,2,1,3,0.310)""", (pid, d.isoformat(), ab, h))
    conn.execute("""INSERT INTO hitting_snapshot_daily (player_id, snapshot_date, G, AB, H, "2B","3B",HR,RBI,BB,SO,AVG)
                     VALUES (?,?,9,?,?,0,0,0,1,1,2,0.300)""", (pid, (d - timedelta(days=7)).isoformat(), ab - 2, h - 1))

conn.commit()
wrapped = PsycopgLikeConnection(conn)

from reports.pdf_report import generate_pdf_report

output_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "test_output_report.pdf")
generate_pdf_report(wrapped, output_path, week_end=today)

assert os.path.exists(output_path), "FAIL: PDF file was not created"
size = os.path.getsize(output_path)
assert size > 1000, f"FAIL: PDF file suspiciously small ({size} bytes)"
print(f"PASS: PDF created successfully at {output_path} ({size} bytes)")
