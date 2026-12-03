-- ============================================================
-- Summer League Stats Tracker - Schema
-- ============================================================
-- Design notes:
--   * Season-level rate stats (AVG, ERA, WHIP) are copied directly
--     from each league site - never recalculated.
--   * Weekly rate stats do NOT exist on the source sites (cumulative
--     season stats only), so they are derived by subtracting two
--     daily snapshots and calculating from the counting-stat delta.
--   * IP is stored as IP_outs (integer) so subtraction is correct.
--     "6.2" innings = 6 innings + 2 outs = 20 outs total.
-- ============================================================

CREATE TABLE IF NOT EXISTS players (
    player_id     SERIAL PRIMARY KEY,
    name          TEXT NOT NULL,
    position_type TEXT CHECK (position_type IN ('hitter', 'pitcher', 'both')) NOT NULL,
    summer_team   TEXT,
    league        TEXT NOT NULL,          -- e.g. 'California Collegiate League'
    platform      TEXT CHECK (platform IN ('prestosports', 'wix_waves')) NOT NULL,
    source_url    TEXT,                   -- direct link to their stats page
    roster_year   INT NOT NULL,
    active        BOOLEAN DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS hitting_snapshot_daily (
    id            SERIAL PRIMARY KEY,
    player_id     INT NOT NULL REFERENCES players(player_id),
    snapshot_date DATE NOT NULL,
    G             INT DEFAULT 0,
    AB            INT DEFAULT 0,
    H             INT DEFAULT 0,
    "2B"          INT DEFAULT 0,
    "3B"          INT DEFAULT 0,
    HR            INT DEFAULT 0,
    RBI           INT DEFAULT 0,
    BB            INT DEFAULT 0,
    SO            INT DEFAULT 0,
    AVG           NUMERIC(4,3),           -- copied straight from site
    scraped_at    TIMESTAMP DEFAULT NOW(),
    UNIQUE(player_id, snapshot_date)
);

CREATE TABLE IF NOT EXISTS pitching_snapshot_daily (
    id            SERIAL PRIMARY KEY,
    player_id     INT NOT NULL REFERENCES players(player_id),
    snapshot_date DATE NOT NULL,
    W             INT DEFAULT 0,
    L             INT DEFAULT 0,
    IP_outs       INT DEFAULT 0,          -- converted from "X.Y" at scrape time
    H             INT DEFAULT 0,
    R             INT DEFAULT 0,
    ER            INT DEFAULT 0,
    HR            INT DEFAULT 0,
    HB            INT DEFAULT 0,
    BB            INT DEFAULT 0,
    SO            INT DEFAULT 0,
    ERA           NUMERIC(5,2),           -- copied straight from site
    WHIP          NUMERIC(4,3),           -- copied straight from site
    AVG           NUMERIC(4,3),           -- opponents' AVG, copied straight from site
    scraped_at    TIMESTAMP DEFAULT NOW(),
    UNIQUE(player_id, snapshot_date)
);

-- Track scrape run health so a broken site doesn't fail silently
CREATE TABLE IF NOT EXISTS scrape_log (
    id          SERIAL PRIMARY KEY,
    league      TEXT NOT NULL,
    run_date    DATE NOT NULL,
    status      TEXT CHECK (status IN ('success', 'partial', 'failed')) NOT NULL,
    players_ok  INT DEFAULT 0,
    players_failed INT DEFAULT 0,
    error_detail TEXT,
    ran_at      TIMESTAMP DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_hitting_player_date ON hitting_snapshot_daily(player_id, snapshot_date);
CREATE INDEX IF NOT EXISTS idx_pitching_player_date ON pitching_snapshot_daily(player_id, snapshot_date);
