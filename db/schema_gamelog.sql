-- ============================================================
-- Extension: per-game log tables (for PrestoSports-platform sites,
-- which expose real per-game box scores per player -- e.g. Arroyo
-- Seco Saints and most other California Collegiate League teams).
--
-- This is a BETTER data model than the daily-snapshot-delta approach
-- used for Waves: instead of subtracting two cumulative snapshots,
-- we store the actual game-by-game line and just filter/sum by date
-- range. "This week" = SUM(rows WHERE game_date BETWEEN ...).
-- Season-to-date rate stats (AVG/ERA/WHIP) are still copied directly
-- from the site's own Career/Total row -- never recalculated.
-- ============================================================

CREATE TABLE IF NOT EXISTS hitting_game_log (
    id          SERIAL PRIMARY KEY,
    player_id   INT NOT NULL REFERENCES players(player_id),
    game_date   DATE NOT NULL,
    opponent    TEXT,
    G           INT DEFAULT 0,
    AB          INT DEFAULT 0,
    H           INT DEFAULT 0,
    "2B"        INT DEFAULT 0,
    "3B"        INT DEFAULT 0,
    HR          INT DEFAULT 0,
    RBI         INT DEFAULT 0,
    BB          INT DEFAULT 0,
    SO          INT DEFAULT 0,
    scraped_at  TIMESTAMP DEFAULT NOW(),
    UNIQUE(player_id, game_date)
);

CREATE TABLE IF NOT EXISTS pitching_game_log (
    id          SERIAL PRIMARY KEY,
    player_id   INT NOT NULL REFERENCES players(player_id),
    game_date   DATE NOT NULL,
    opponent    TEXT,
    W           INT DEFAULT 0,
    L           INT DEFAULT 0,
    IP_outs     INT DEFAULT 0,   -- converted from site's "X.Y" at scrape time
    H           INT DEFAULT 0,
    R           INT DEFAULT 0,
    ER          INT DEFAULT 0,
    HR          INT DEFAULT 0,
    BB          INT DEFAULT 0,
    SO          INT DEFAULT 0,
    scraped_at  TIMESTAMP DEFAULT NOW(),
    UNIQUE(player_id, game_date)
);

-- Season-to-date totals, copied verbatim from the site's Career/Total row.
-- Refreshed daily; always overwritten (no history needed, since the site
-- itself only ever shows current season-to-date).
CREATE TABLE IF NOT EXISTS season_totals_current (
    player_id   INT NOT NULL REFERENCES players(player_id),
    stat_type   TEXT CHECK (stat_type IN ('hitting', 'pitching')) NOT NULL,
    G           INT, AB INT, H INT, "2B" INT, "3B" INT, HR INT, RBI INT,
    BB INT, SO INT, AVG NUMERIC(4,3),
    W INT, L INT, IP_display TEXT, ERA NUMERIC(5,2), WHIP NUMERIC(4,3),
    R INT, ER INT,
    updated_at  TIMESTAMP DEFAULT NOW(),
    PRIMARY KEY (player_id, stat_type)
);

CREATE INDEX IF NOT EXISTS idx_hitting_gamelog_player_date ON hitting_game_log(player_id, game_date);
CREATE INDEX IF NOT EXISTS idx_pitching_gamelog_player_date ON pitching_game_log(player_id, game_date);
