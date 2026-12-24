-- Warehouse DDL. Tables are rebuilt from data/parquet/ by src/etl/load.py.
-- Conventions (season format, team tricodes, possession definition): see CLAUDE.md.

CREATE OR REPLACE TABLE teams (         -- every tricode used 1996-97 on, current and historical
    team          VARCHAR PRIMARY KEY,   -- tricode as played, e.g. 'BOS', 'SEA', 'NJN'
    team_id       BIGINT NOT NULL,       -- NBA team id: stays with the franchise when it moves
    full_name     VARCHAR,               -- name under this tricode (latest if it changed)
    city          VARCHAR,
    nickname      VARCHAR,
    franchise     VARCHAR NOT NULL,      -- today's tricode for that franchise: SEA -> OKC
    first_season  VARCHAR,               -- seasons this tricode appears in the warehouse
    last_season   VARCHAR,
    is_current    BOOLEAN NOT NULL       -- one of today's 30 teams
);

CREATE OR REPLACE TABLE players (
    player_id     BIGINT PRIMARY KEY,
    player_name   VARCHAR,
    first_season  VARCHAR,               -- first season in this warehouse, e.g. '2021-22'
    last_season   VARCHAR,
    -- bio from CommonPlayerInfo (NULL for coaches and anyone without a box-score line)
    birthdate     DATE,
    height_in     INTEGER,               -- inches: 6-6 -> 78
    weight_lb     INTEGER,
    position      VARCHAR,               -- 'Guard', 'Forward-Center', ...
    country       VARCHAR,
    school        VARCHAR,
    draft_year    INTEGER,               -- NULL = undrafted
    draft_round   INTEGER,
    draft_number  INTEGER                -- overall pick
);

-- One row per honor per player (PlayerAwards), NBA seasons 1996-97 on.
CREATE OR REPLACE TABLE awards (
    player_id       BIGINT NOT NULL,
    season          VARCHAR NOT NULL,     -- '2024-25'
    award           VARCHAR NOT NULL,     -- feed name: 'NBA Most Valuable Player', 'All-NBA', ...
    kind            VARCHAR NOT NULL,     -- season_award, all_team, all_star, champion, monthly, weekly
    all_team_number INTEGER,              -- 1/2/3 for All-NBA, All-Defensive, All-Rookie, Cup teams
    team            VARCHAR,              -- tricode the player was with, when the feed names one
    team_name       VARCHAR,              -- the feed's team name
    conference      VARCHAR,              -- 'East'/'West' for monthly/weekly honors
    month           DATE,                 -- monthly honors: first day of the month
    week            DATE                  -- weekly honors: the week's Monday
);

CREATE OR REPLACE TABLE games (
    game_id       VARCHAR PRIMARY KEY,   -- '0022400001'
    season        VARCHAR NOT NULL,      -- '2024-25'
    season_type   VARCHAR NOT NULL,      -- 'Regular Season' | 'Playoffs'
    game_date     DATE NOT NULL,
    home_team     VARCHAR NOT NULL,
    away_team     VARCHAR NOT NULL,
    home_pts      INTEGER,
    away_pts      INTEGER,
    pbp_source    VARCHAR                -- 'cdnnba' (nba_data bulk) | 'nba_api'
);

CREATE OR REPLACE TABLE team_box (       -- official team box scores (validation truth)
    game_id       VARCHAR NOT NULL,
    season        VARCHAR NOT NULL,
    season_type   VARCHAR NOT NULL,
    game_date     DATE NOT NULL,
    team          VARCHAR NOT NULL,
    opponent      VARCHAR NOT NULL,
    is_home       BOOLEAN,
    wl            VARCHAR,
    minutes       INTEGER,
    pts INTEGER, fgm INTEGER, fga INTEGER, fg3m INTEGER, fg3a INTEGER,
    ftm INTEGER, fta INTEGER, oreb INTEGER, dreb INTEGER, reb INTEGER,
    ast INTEGER, stl INTEGER, blk INTEGER, tov INTEGER, pf INTEGER,
    plus_minus INTEGER,
    PRIMARY KEY (game_id, team)
);

CREATE OR REPLACE TABLE player_box (     -- official player box scores (LeagueGameLog, player mode)
    game_id       VARCHAR NOT NULL,
    season        VARCHAR NOT NULL,
    season_type   VARCHAR NOT NULL,
    game_date     DATE NOT NULL,
    player_id     BIGINT NOT NULL,
    player_name   VARCHAR NOT NULL,
    team          VARCHAR NOT NULL,
    opponent      VARCHAR NOT NULL,
    is_home       BOOLEAN,
    wl            VARCHAR,
    minutes       INTEGER,
    pts INTEGER, fgm INTEGER, fga INTEGER, fg3m INTEGER, fg3a INTEGER,
    ftm INTEGER, fta INTEGER, oreb INTEGER, dreb INTEGER, reb INTEGER,
    ast INTEGER, stl INTEGER, blk INTEGER, tov INTEGER, pf INTEGER,
    plus_minus INTEGER,
    double_double BOOLEAN NOT NULL,   -- 10+ in at least two of pts, reb, ast, stl, blk
    triple_double BOOLEAN NOT NULL,   -- 10+ in at least three of them
    PRIMARY KEY (game_id, player_id)
);

CREATE OR REPLACE TABLE shots (          -- one row per field-goal attempt (from play-by-play)
    game_id            VARCHAR NOT NULL,
    possession_num     INTEGER NOT NULL,  -- joins possessions (lineups, score, start_reason)
    action_number      INTEGER NOT NULL,  -- feed actionNumber
    season             VARCHAR NOT NULL,
    season_type        VARCHAR NOT NULL,
    game_date          DATE NOT NULL,
    period             INTEGER NOT NULL,
    clock_seconds      DOUBLE NOT NULL,   -- seconds left in the period
    team               VARCHAR NOT NULL,  -- shooting team
    opponent           VARCHAR NOT NULL,
    player_id          BIGINT,            -- shooter
    shot_type          VARCHAR NOT NULL,  -- '2pt' | '3pt'
    sub_type           VARCHAR,           -- Jump Shot, Layup, DUNK, Hook, ...
    made               BOOLEAN NOT NULL,
    points             INTEGER NOT NULL,
    area               VARCHAR,           -- feed area (missing in the 2026-27 live feed)
    corner3            BOOLEAN,           -- NULL: an old-feed three with no zone or coordinates
    distance_ft        DOUBLE,
    x_legacy           DOUBLE,
    y_legacy           DOUBLE,
    assist_player_id   BIGINT,            -- made shots only
    block_player_id    BIGINT,            -- missed shots only
    second_chance      BOOLEAN,           -- the feed's own tags; NULL before 2020-21 (not in
    fastbreak          BOOLEAN,           --   the older feed)
    from_turnover      BOOLEAN,
    in_paint           BOOLEAN,
    after_oreb         BOOLEAN NOT NULL,  -- an offensive rebound came earlier in this possession
    oreb_player_id     BIGINT,            -- who got the latest one (NULL: team rebound / none)
    seconds_since_oreb DOUBLE,            -- clock time from that rebound to this shot
    shots_since_oreb   INTEGER            -- 0 = first attempt after that rebound
    -- unique on (game_id, action_number), checked by load.build_warehouse: no PRIMARY KEY,
    -- whose index would be about 40% of the warehouse file and is never used by queries
);

CREATE OR REPLACE TABLE possessions (
    game_id             VARCHAR NOT NULL,
    possession_num      INTEGER NOT NULL,  -- order within the game, from 1
    season              VARCHAR NOT NULL,
    season_type         VARCHAR NOT NULL,
    game_date           DATE NOT NULL,
    offense_team        VARCHAR NOT NULL,
    defense_team        VARCHAR NOT NULL,
    period              INTEGER NOT NULL,  -- 5+ = overtime
    start_reason        VARCHAR NOT NULL,  -- made_fg|made_ft|def_rebound|turnover|period_start|other
    end_reason          VARCHAR,           -- made_fg|made_ft|def_rebound|turnover|period_end|...
    had_off_rebound     BOOLEAN NOT NULL,
    n_off_rebounds      INTEGER NOT NULL,  -- player + team offensive rebounds
    n_team_off_rebounds INTEGER NOT NULL,  -- team part (box-score OREB = difference)
    points              INTEGER NOT NULL,
    fg2m INTEGER NOT NULL, fg2a INTEGER NOT NULL,
    fg3m INTEGER NOT NULL, fg3a INTEGER NOT NULL,
    corner3m            INTEGER NOT NULL,
    ftm INTEGER NOT NULL, fta INTEGER NOT NULL,
    turnovers           INTEGER NOT NULL,
    lineup_off          BIGINT[],          -- sorted player_ids on court
    lineup_def          BIGINT[],
    seconds             DOUBLE NOT NULL,
    -- scoreboard (points so far in the game) when the possession opens / closes
    off_score_start     INTEGER NOT NULL,
    def_score_start     INTEGER NOT NULL,
    off_score_end       INTEGER NOT NULL,
    def_score_end       INTEGER NOT NULL
    -- unique on (game_id, possession_num), checked by load.build_warehouse (no PRIMARY KEY:
    -- see shots)
);

-- One row per (possession, team): side = 'offense' for the team with the ball, 'defense'
-- for the other. Every metric in metrics.yaml is an aggregate over this view, grouped by
-- team (or league-wide), so offense, defense and net metrics share one GROUP BY.
--   lineup     = this team's five on court; opp_lineup = the opponent's five.
--   team_score_* / opp_score_* = the scoreboard from this team's point of view.
CREATE OR REPLACE VIEW team_possessions AS
SELECT 'offense' AS side, offense_team AS team, defense_team AS opponent,
       lineup_off AS lineup, lineup_def AS opp_lineup,
       off_score_start AS team_score_start, def_score_start AS opp_score_start,
       off_score_end AS team_score_end, def_score_end AS opp_score_end, *
FROM possessions
UNION ALL
SELECT 'defense' AS side, defense_team AS team, offense_team AS opponent,
       lineup_def AS lineup, lineup_off AS opp_lineup,
       def_score_start AS team_score_start, off_score_start AS opp_score_start,
       def_score_end AS team_score_end, off_score_end AS opp_score_end, *
FROM possessions;
