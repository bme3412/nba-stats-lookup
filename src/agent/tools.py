"""The agent's three tools: get_schema, list_metrics, run_sql."""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field

import duckdb

from src.etl.load import CURRENT_SEASON
from src.metrics.registry import Metric

from . import shotchart
from .guard import MAX_ROWS, GuardError, Prepared, Result, execute, prepare

ROWS_SHOWN_TO_MODEL = 60
SHOT_CHART_MAX_ROWS = 25_000  # a shot_chart query returns shots, binned before anyone sees them

TOOLS = [
    {
        "name": "get_schema",
        "description": (
            "Describe the warehouse: every queryable table and view with its columns, types "
            "and meaning, plus value conventions (season strings, team codes, available "
            "seasons and date range). Call this before writing SQL."),
        "input_schema": {"type": "object", "properties": {}, "required": [],
                         "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "list_metrics",
        "description": (
            "List every named metric from metrics.yaml: name, definition, unit, default "
            "normalization and caveat. Named metrics must be used in run_sql via macros "
            "like {{offensive_rating}}; never re-derive their formulas."),
        "input_schema": {"type": "object", "properties": {}, "required": [],
                         "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "run_sql",
        "description": (
            "Run one read-only DuckDB SELECT against the warehouse and return the rows. "
            "Metric macros are expanded first: {{metric}} (team's own value), "
            "{{metric:opponent}} (what the team allowed), and for count metrics "
            "{{metric:per_game}}, {{metric:per_100_possessions}} or {{metric:total}}; options "
            "combine, e.g. {{points:opponent:per_game}}. Macros are aggregates over "
            f"their metric's source table (team_possessions unless list_metrics says "
            f"player_box), so use them with GROUP BY. At most {MAX_ROWS} rows are "
            "returned, and a query is stopped after 20 seconds. The last query run with "
            "purpose 'answer' should be the one whose rows answer the question; they are shown "
            "to the user. A query with purpose 'sources' lists the games the answer rests on "
            "(it must return a game_id column); they are cited as NBA.com box score links and "
            "never shown as the answer table. A query with purpose 'shot_chart' returns one row "
            f"per shot (up to {SHOT_CHART_MAX_ROWS:,}) with columns x, y (shots.x_legacy, "
            "shots.y_legacy), made, and optionally series (e.g. the player's name, up to 3): it "
            "is drawn as a half-court shot chart and you get back a zone summary, not the rows."),
        "input_schema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "One SELECT statement (CTEs allowed)."},
                "purpose": {"type": "string", "enum": ["answer", "sources", "shot_chart"],
                            "description": "'answer' (default work), 'sources' (games to cite) "
                                           "or 'shot_chart' (shot locations to draw)."},
            },
            "required": ["sql", "purpose"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]

TABLE_NOTES = {
    "team_possessions": (
        "VIEW. One row per possession per team: side='offense' for the team with the ball, "
        "'defense' for the other. team/opponent are from that team's point of view; "
        "lineup = that team's five on court, opp_lineup = the opponent's five. "
        "team_score_start/opp_score_start and team_score_end/opp_score_end are the "
        "scoreboard from this team's point of view. Use this for "
        "all metric macros (GROUP BY team, or no GROUP BY for league-wide)."),
    "possessions": (
        "One row per possession (offense_team has the ball). Counts include every shot in "
        "the possession, including after offensive rebounds. start_reason in made_fg, made_ft, "
        "def_rebound, turnover, period_start, other. period 5+ = overtime. lineup_off / "
        "lineup_def are sorted player_id lists; test with list_contains(lineup_off, id). "
        "Shots are not attributed to players here: use shots for play-level questions. "
        "Scoreboard: off_score_start/def_score_start = offense/defense points so far in the "
        "game when the possession opens, off_score_end/def_score_end when it closes. Use them "
        "for score-state questions (leads, deficits, comebacks, score at the end of a period = "
        "the end score of the period's last possession) instead of summing points; technical "
        "free throws make the scoreboard and the points column disagree. Scores inside a "
        "possession are not stored: during a free-throw trip or an and-one only the "
        "before and after scores are known, so say so when a question asks about an exact "
        "score that could have been passed mid-trip."),
    "games": "One row per game: home/away team, final score, date, pbp_source.",
    "team_box": (
        "Official team box score per game and team (pts, fgm, fga, fg3m, oreb, ast, stl, blk, "
        "tov, pf, plus_minus, wl). Use for wins/losses, records, and box-score stats "
        "not in possessions (assists, steals, blocks, fouls)."),
    "player_box": (
        "Official player box score per game and player (minutes, pts, fgm, fga, fg3m, fg3a, "
        "ftm, fta, oreb, dreb, reb, ast, stl, blk, tov, pf, plus_minus, wl), with player_name "
        "and team. double_double / triple_double are precomputed with the standard rule (10+ "
        "in two / three of pts, reb, ast, stl, blk): count them, never re-derive them. Use "
        "for player totals, averages (per game = avg over that player's rows), highs and "
        "leaders. Players who were traded have rows under each team. Shooting splits by "
        "zone (corner threes) and per-possession player stats are not available."),
    "shots": (
        "One row per field-goal attempt from play-by-play: shooter player_id, shot_type "
        "('2pt'/'3pt'), made, points, area, corner3, distance_ft, assist_player_id (made "
        "shots), block_player_id (misses), the feed's tags second_chance / fastbreak / "
        "from_turnover / in_paint, and its possession_num (join possessions for lineups and "
        "score). Offensive-rebound link: after_oreb, oreb_player_id = who got the latest "
        "offensive rebound earlier in the same possession (NULL for a team rebound), "
        "seconds_since_oreb, shots_since_oreb (0 = the first shot after that rebound, i.e. "
        "'off the rebound'). Rebounder-to-shooter combos: made shots with shots_since_oreb = 0, "
        "GROUP BY team, oreb_player_id, player_id. Names: join players on player_id."),
    "teams": (
        "Every tricode used since 1996-97, current and historical (SEA, VAN, NJN, CHH, NOH, "
        "NOK, ...): team, team_id, full_name, city, nickname, franchise (today's tricode for "
        "that franchise: SEA -> OKC), first_season, last_season, is_current (today's 30)."),
    "players": (
        "player_id -> player_name, first/last season seen in the warehouse, and bio: "
        "birthdate, height_in (inches), weight_lb, position, country, school, draft_year "
        "(NULL = undrafted), draft_round, draft_number (overall pick). Bio is NULL for coaches. "
        "Age in a season (the standard convention, age on February 1 of the season's end "
        "year): extract(year FROM age(make_date(CAST(left(season, 4) AS INT) + 1, 2, 1), "
        "birthdate)). Say that convention in the answer; for age on a game day use game_date."),
    "awards": (
        "One row per honor per player per season, 1996-97 on (official NBA list): award "
        "(exact names in get_schema award_names, e.g. 'NBA Most Valuable Player', 'All-NBA', "
        "'All-Defensive Team', 'All-Rookie Team', 'NBA All-Star', 'NBA Champion', 'NBA Player "
        "of the Week'), kind (season_award, all_team, all_star, champion, monthly, weekly), "
        "all_team_number (1/2/3 = First/Second/Third Team for All-NBA, All-Defensive, "
        "All-Rookie, NBA Cup All-Tournament), team (tricode, NULL if unknown), conference "
        "(monthly/weekly honors), month / week (date the honor covers). Vote shares, "
        "finalists and awards before 1996-97 are not available. 'NBA All-Star' = selected "
        "(including injury replacements, as the NBA lists them). Join players on player_id."),
}


def get_schema(con: duckdb.DuckDBPyConnection) -> dict:
    out = {"current_season": CURRENT_SEASON, "tables": {}}
    for name, note in TABLE_NOTES.items():
        cols = con.execute(f"DESCRIBE {name}").fetchall()
        out["tables"][name] = {"about": note,
                               "columns": {c[0]: c[1] for c in cols}}
    seasons = con.execute("""SELECT season, season_type, count(*) games, min(game_date),
                             max(game_date) FROM games GROUP BY ALL ORDER BY 1, 2""").fetchall()
    out["coverage"] = [
        {"season": s, "season_type": st, "games": n, "from": str(a), "to": str(b)}
        for s, st, n, a, b in seasons]
    try:
        out["award_names"] = [r[0] for r in con.execute(
            "SELECT award FROM awards GROUP BY 1 ORDER BY count(*) DESC").fetchall()]
    except duckdb.Error:
        out["award_names"] = []
    out["conventions"] = {
        "season": "string like '2025-26' (start year, 2-digit end year). Current: "
                  f"'{CURRENT_SEASON}'.",
        "season_type": "'Regular Season' or 'Playoffs' (no play-in games).",
        "team": "official tricodes, e.g. BOS, LAL, GSW, NYK, PHX, BKN. Map names with the "
                "teams table.",
        "game_id": "10-character string, e.g. '0022500123'.",
        "players": "Find ids with players.player_name ILIKE '%name%'.",
    }
    return out


def list_metrics(metrics: dict[str, Metric]) -> dict:
    return {"usage": "In run_sql write {{name}} (or {{name:opponent}}, {{name:per_game}}, ...) "
                     "instead of a formula. Rate metrics (normalize_by none) take only "
                     ":opponent. Each metric is an aggregate over its source table: "
                     "team_possessions, or player_box (players, or teams as the sum of "
                     "their players; no :opponent).",
            "metrics": [{"name": m.name, "label": m.label, "definition": m.definition,
                         "unit": m.unit, "normalize_by": m.normalize_by, "source": m.source,
                         "caveat": m.caveat}
                        for m in metrics.values()]}


@dataclass
class QueryRecord:
    sql_submitted: str
    sql: str | None = None            # expanded SQL that actually ran
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    truncated: bool = False
    metrics_used: list[str] = field(default_factory=list)
    filters_season: bool = False
    error: str | None = None
    elapsed_s: float = 0.0
    tables: list[str] = field(default_factory=list)
    purpose: str = "answer"  # "sources": games the answer rests on; "shot_chart": shots to draw
    chart: dict | None = None  # shot_chart: hexagons and zone totals (src/agent/shotchart.py)


def _jsonable(v):
    if isinstance(v, float):
        return round(v, 4)
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return v


def run_sql(con, metrics: dict[str, Metric], sql: str,
            purpose: str = "answer") -> tuple[str, QueryRecord, bool]:
    """Returns (tool_result_text, record, is_error)."""
    purpose = purpose if purpose in ("sources", "shot_chart") else "answer"
    rec = QueryRecord(sql_submitted=sql, purpose=purpose)
    try:
        p: Prepared = prepare(sql, metrics, max_rows=SHOT_CHART_MAX_ROWS
                              if purpose == "shot_chart" else MAX_ROWS)
        rec.sql, rec.metrics_used, rec.filters_season = p.sql, p.metrics_used, p.filters_season
        rec.tables = p.tables
        r: Result = execute(con, p)
    except GuardError as e:
        rec.error = str(e)
        return f"Rejected: {e}", rec, True
    except duckdb.Error as e:
        rec.error = str(e).splitlines()[0]
        return f"DuckDB error: {e}", rec, True
    rec.columns, rec.rows, rec.truncated, rec.elapsed_s = r.columns, r.rows, r.truncated, r.elapsed_s
    if purpose == "shot_chart":
        try:
            rec.chart = shotchart.build(r.columns, r.rows)
        except ValueError as e:
            rec.error = str(e)
            return f"Rejected: {e}", rec, True
        rec.rows = []  # the binned chart is kept; the raw shots are not
        payload = shotchart.summary(rec.chart)
        if r.truncated:
            payload["truncated"] = (f"only the first {SHOT_CHART_MAX_ROWS:,} shots were drawn; "
                                    "narrow the query (season, shot type) for all of them")
        return json.dumps(payload), rec, False
    payload = {
        "columns": r.columns,
        "row_count": len(r.rows),
        "rows": [[_jsonable(v) for v in row] for row in r.rows[:ROWS_SHOWN_TO_MODEL]],
    }
    if len(r.rows) > ROWS_SHOWN_TO_MODEL:
        payload["note"] = (f"showing first {ROWS_SHOWN_TO_MODEL} of {len(r.rows)} rows; the "
                           "user sees all of them")
    if r.truncated:
        payload["truncated"] = f"result cut at {MAX_ROWS} rows (automatic LIMIT)"
    if rec.purpose == "sources" and not any(c.lower() == "game_id" for c in r.columns):
        payload["warning_sources"] = "a sources query needs a game_id column; nothing was cited"
    if not p.filters_season:
        payload["warning"] = ("no season/game_date/game_id filter: this spans every season "
                              "in the warehouse")
    return json.dumps(payload), rec, False
