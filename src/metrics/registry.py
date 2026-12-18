"""Load, validate and render metrics from metrics.yaml (the only source of metric formulas).

    from src.metrics.registry import load_metrics, render_query
    m = load_metrics()
    sql = render_query(["offensive_rating", "second_chance_3pm"],
                       group_by=["team"], where="season = '2025-26'")

Most metrics are aggregates over team_possessions. A metric with `source: player_box` is an
aggregate over the official player box scores instead (players, or teams as the sum of their
players); it has no {off}/{def} sides, no opponent version, and is always a rate.

render_query builds a SELECT over team_possessions (team_possessions metrics only). Options:
  perspective='team'      the group's own numbers (default)
  perspective='opponent'  the same metric for its opponents ("allowed"), by swapping {off}/{def}
  normalize=None          each metric's normalize_by; or 'total' / 'per_game' /
                          'per_100_possessions' to override count metrics
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import sqlglot
import yaml
from sqlglot import exp

ROOT = Path(__file__).resolve().parents[2]
METRICS_PATH = ROOT / "metrics.yaml"

REQUIRED = ("label", "definition", "sql", "unit", "normalize_by", "decimals", "caveat")
OPTIONAL = ("source",)
NORMALIZATIONS = ("none", "per_game", "per_100_possessions")
UNITS = ("count", "pct", "per_100", "per_possession", "per_48", "seconds")

# Columns of the team_possessions view (src/db/schema.sql).
VIEW_COLUMNS = {
    "side", "team", "opponent", "lineup", "opp_lineup",
    "game_id", "possession_num", "season", "season_type", "game_date", "offense_team",
    "defense_team", "period", "start_reason", "end_reason", "had_off_rebound",
    "n_off_rebounds", "n_team_off_rebounds", "points", "fg2m", "fg2a", "fg3m", "fg3a",
    "corner3m", "ftm", "fta", "turnovers", "lineup_off", "lineup_def", "seconds",
    "off_score_start", "def_score_start", "off_score_end", "def_score_end",
    "team_score_start", "opp_score_start", "team_score_end", "opp_score_end",
}

# Columns of player_box (src/db/schema.sql).
PLAYER_BOX_COLUMNS = {
    "game_id", "season", "season_type", "game_date", "player_id", "player_name", "team",
    "opponent", "is_home", "wl", "minutes", "pts", "fgm", "fga", "fg3m", "fg3a", "ftm", "fta",
    "oreb", "dreb", "reb", "ast", "stl", "blk", "tov", "pf", "plus_minus", "double_double",
    "triple_double",
}

SOURCES = {"team_possessions": VIEW_COLUMNS, "player_box": PLAYER_BOX_COLUMNS}


@dataclass(frozen=True)
class Metric:
    name: str
    label: str
    definition: str
    sql: str
    unit: str
    normalize_by: str
    decimals: int
    caveat: str
    source: str = "team_possessions"

    def expr(self, perspective: str = "team") -> str:
        if self.source != "team_possessions":
            if perspective == "opponent":
                raise ValueError(f"{self.name} is a {self.source} metric; it has no opponent "
                                 f"version")
            return self.sql
        off, deff = ("'offense'", "'defense'")
        if perspective == "opponent":
            off, deff = deff, off
        return self.sql.replace("{off}", off).replace("{def}", deff)

    def normalized_expr(self, perspective: str = "team", normalize: str | None = None) -> str:
        e = self.expr(perspective)
        how = self.normalize_by if self.normalize_by == "none" else (normalize or self.normalize_by)
        if how in ("none", "total"):
            return e
        if how == "per_game":
            # team-games: league-wide this is per team per game, by team it is per game
            return f"({e}) * 1.0 / nullif(count(DISTINCT (game_id, team)), 0)"
        if how == "per_100_possessions":
            side = "'defense'" if perspective == "opponent" else "'offense'"
            return f"100.0 * ({e}) / nullif(count(*) FILTER (WHERE side = {side}), 0)"
        raise ValueError(f"unknown normalization {how!r}")


class MetricsError(ValueError):
    pass


def load_metrics(path: Path = METRICS_PATH) -> dict[str, Metric]:
    raw = yaml.safe_load(path.read_text())["metrics"]
    out, errors = {}, []
    for name, spec in raw.items():
        missing = [k for k in REQUIRED if k not in spec or spec[k] in (None, "")]
        if missing:
            errors.append(f"{name}: missing {missing}")
            continue
        m = Metric(name=name, **{k: spec[k] for k in REQUIRED + OPTIONAL if k in spec})
        errors += validate_metric(m)
        out[name] = m
    if errors:
        raise MetricsError("; ".join(errors))
    return out


def validate_metric(m: Metric) -> list[str]:
    errs = []
    if not m.name.isidentifier() or m.name != m.name.lower():
        errs.append(f"{m.name}: name must be snake_case")
    if m.normalize_by not in NORMALIZATIONS:
        errs.append(f"{m.name}: normalize_by must be one of {NORMALIZATIONS}")
    if m.unit not in UNITS:
        errs.append(f"{m.name}: unit must be one of {UNITS}")
    if m.unit != "count" and m.normalize_by != "none":
        errs.append(f"{m.name}: rate metrics must use normalize_by: none")
    if m.source not in SOURCES:
        return errs + [f"{m.name}: source must be one of {tuple(SOURCES)}"]
    if m.source == "team_possessions":
        if "{off}" not in m.sql and "{def}" not in m.sql:
            errs.append(f"{m.name}: sql must filter by side using {{off}}/{{def}}")
        perspectives = ("team", "opponent")
    else:
        if "{off}" in m.sql or "{def}" in m.sql:
            errs.append(f"{m.name}: {m.source} metrics have no sides; drop {{off}}/{{def}}")
        if m.normalize_by != "none":
            errs.append(f"{m.name}: {m.source} metrics must be rates (normalize_by: none)")
        perspectives = ("team",)
    for persp in perspectives:
        try:
            tree = sqlglot.parse_one(f"SELECT {m.expr(persp)} FROM {m.source}",
                                     read="duckdb")
        except sqlglot.errors.ParseError as e:
            errs.append(f"{m.name}: does not parse ({e})")
            continue
        sel = tree.expressions
        if len(sel) != 1:
            errs.append(f"{m.name}: sql must be a single expression")
        if not any(isinstance(n, exp.AggFunc) for n in tree.find_all(exp.AggFunc)):
            errs.append(f"{m.name}: sql must be an aggregate")
        if tree.find(exp.Subquery) or tree.find(exp.Select, bfs=False) is not tree:
            errs.append(f"{m.name}: no subqueries")
        unknown = {c.name for c in tree.find_all(exp.Column)} - SOURCES[m.source]
        if unknown:
            errs.append(f"{m.name}: unknown columns {sorted(unknown)}")
    return errs


def render_query(names: list[str], group_by: list[str] | None = None,
                 where: str | None = None, perspective: str = "team",
                 normalize: str | None = None, order_by: str | None = None,
                 metrics: dict[str, Metric] | None = None) -> str:
    metrics = metrics or load_metrics()
    group_by = group_by or []
    cols = list(group_by)
    for n in names:
        if n not in metrics:
            raise KeyError(f"unknown metric {n!r}; see metrics.yaml")
        m = metrics[n]
        if m.source != "team_possessions":
            raise ValueError(f"{n} is a {m.source} metric; render_query covers "
                             f"team_possessions metrics only")
        cols.append(f"round({m.normalized_expr(perspective, normalize)}, {m.decimals}) AS {n}")
    sample_side = "'defense'" if perspective == "opponent" else "'offense'"
    cols.append(f"count(*) FILTER (WHERE side = {sample_side}) AS sample_possessions")
    sql = f"SELECT {', '.join(cols)}\nFROM team_possessions"
    if where:
        sql += f"\nWHERE {where}"
    if group_by:
        sql += f"\nGROUP BY {', '.join(group_by)}"
    if order_by:
        sql += f"\nORDER BY {order_by}"
    return sqlglot.transpile(sql, read="duckdb", write="duckdb", pretty=True)[0]
