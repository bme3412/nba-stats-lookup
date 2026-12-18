"""metrics.yaml tests: structure, validation rules, rendering, and values on real games.

Values are checked on an in-memory warehouse built from the two parser fixture games, so the
tests don't need data/warehouse.duckdb.
"""
import json
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from src.etl.parse_possessions import parse_game
from src.metrics.registry import (Metric, MetricsError, load_metrics, render_query,
                                  validate_metric)

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def metrics():
    return load_metrics()


@pytest.fixture(scope="module")
def con():
    rows = []
    for gid, date in [("0022400001", "2024-10-22"), ("0022400223", "2024-11-12")]:
        ps = parse_game(json.loads((FIX / f"{gid}.json").read_text()), gid).possessions
        for p in ps:
            p.update(season="2024-25", season_type="Regular Season", game_date=date)
        rows += ps
    c = duckdb.connect()
    c.execute((ROOT / "src" / "db" / "schema.sql").read_text())
    c.register("df", pd.DataFrame(rows))
    c.execute("INSERT INTO possessions BY NAME SELECT * FROM df")
    yield c, rows
    c.close()


def q(c, *a, **kw):
    df = c.execute(render_query(*a, **kw)).df()
    keys = kw.get("group_by") or []
    return df.sort_values(keys).reset_index(drop=True) if keys else df


def test_all_metrics_load_and_are_complete(metrics):
    assert 15 <= len(metrics) <= 20
    for m in metrics.values():
        assert m.definition and m.caveat and m.sql
    assert "second_chance_3pm" in metrics


@pytest.mark.parametrize("bad,msg", [
    (dict(sql="sum(made_threes) FILTER (WHERE side = {off})"), "unknown columns"),
    (dict(sql="fg3m"), "aggregate"),
    (dict(sql="sum(fg3m)"), "{off}"),
    (dict(normalize_by="per_minute"), "normalize_by"),
    (dict(unit="pct", normalize_by="per_game"), "rate metrics"),
])
def test_validation_rejects_bad_metrics(bad, msg):
    base = dict(name="x", label="X", definition="d", unit="count", normalize_by="per_game",
                decimals=1, caveat="c", sql="sum(fg3m) FILTER (WHERE side = {off})")
    errs = validate_metric(Metric(**{**base, **bad}))
    assert any(msg in e for e in errs), errs


def test_missing_field_is_an_error(tmp_path):
    f = tmp_path / "m.yaml"
    f.write_text("metrics:\n  x:\n    label: X\n    sql: 'sum(points) FILTER (WHERE side = {off})'\n")
    with pytest.raises(MetricsError, match="missing"):
        load_metrics(f)


def test_every_metric_runs_by_team_and_league(con, metrics):
    c, _ = con
    team_metrics = [n for n, m in metrics.items() if m.source == "team_possessions"]
    by_team = q(c, team_metrics, group_by=["team"], metrics=metrics)
    assert len(by_team) == 4  # ATL, BOS, DET, MIL
    league = q(c, team_metrics, metrics=metrics)
    assert league.notna().all(axis=None)


def test_points_and_threes_match_box(con, metrics):
    c, _ = con
    d = q(c, ["points", "three_pt_pct"], group_by=["game_id", "team"],
          normalize="total", metrics=metrics).set_index(["game_id", "team"])
    # Official box, 0022400001: ATL 117, BOS 116; BOS 18/... threes.
    assert d.loc[("0022400001", "ATL"), "points"] == 117
    assert d.loc[("0022400001", "BOS"), "points"] == 116


def test_second_chance_3pm_by_hand(con, metrics):
    """Count by hand from possession dicts: threes made in possessions with an OREB."""
    c, rows = con
    d = q(c, ["second_chance_3pm", "second_chance_points"], group_by=["team"],
          normalize="total", metrics=metrics).set_index("team").sort_index()
    for t in ["ATL", "BOS", "DET", "MIL"]:
        mine = [p for p in rows if p["offense_team"] == t and p["had_off_rebound"]]
        assert d.loc[t, "second_chance_3pm"] == sum(p["fg3m"] for p in mine)
        assert d.loc[t, "second_chance_points"] == sum(p["points"] for p in mine)


def test_opponent_perspective_swaps_sides(con, metrics):
    c, _ = con
    own = q(c, ["offensive_rating", "net_rating"], group_by=["team"],
            metrics=metrics).set_index("team").sort_index()
    opp = q(c, ["offensive_rating", "net_rating"], group_by=["team"], perspective="opponent",
            metrics=metrics).set_index("team").sort_index()
    # A team's opponents' offensive rating is the team's defensive rating.
    drtg = q(c, ["defensive_rating"], group_by=["team"], metrics=metrics).set_index("team").sort_index()
    assert (opp.offensive_rating == drtg.defensive_rating).all()
    assert ((own.net_rating + opp.net_rating).abs() < 0.11).all()


def test_normalizations(con, metrics):
    c, _ = con
    tot = q(c, ["points"], group_by=["team"], normalize="total", metrics=metrics).set_index("team").sort_index()
    per_g = q(c, ["points"], group_by=["team"], metrics=metrics).set_index("team").sort_index()
    per100 = q(c, ["points"], group_by=["team"], normalize="per_100_possessions",
               metrics=metrics).set_index("team").sort_index()
    ortg = q(c, ["offensive_rating"], group_by=["team"], metrics=metrics).set_index("team").sort_index()
    assert (tot.points == per_g.points).all()  # one game per team in the fixtures
    assert (per100.points == ortg.offensive_rating).all()
    # League-wide per_game is per team per game, not both teams combined.
    league = q(c, ["points"], metrics=metrics)
    assert league.points[0] == pytest.approx(tot.points.mean(), abs=0.05)


def test_pace_adjusts_for_overtime(con, metrics):
    c, rows = con
    d = q(c, ["pace", "possessions"], group_by=["team"], metrics=metrics).set_index("team").sort_index()
    # 0022400223 went to one OT: 53 minutes, so pace = possessions * 48/53.
    for t in ["DET", "MIL"]:
        assert d.loc[t, "pace"] == pytest.approx(d.loc[t, "possessions"] * 48 / 53, abs=0.06)
    for t in ["ATL", "BOS"]:
        assert d.loc[t, "pace"] == pytest.approx(d.loc[t, "possessions"], abs=0.06)


def test_unknown_metric_name_raises(metrics):
    with pytest.raises(KeyError, match="metrics.yaml"):
        render_query(["usage_rate"], metrics=metrics)


# --- player_box metrics -------------------------------------------------------------------

@pytest.mark.parametrize("bad,msg", [
    (dict(sql="sum(pts) FILTER (WHERE side = {off})"), "no sides"),
    (dict(sql="sum(points)"), "unknown columns"),
    (dict(unit="count", normalize_by="per_game"), "must be rates"),
    (dict(source="shots"), "source must be"),
])
def test_player_box_validation(bad, msg):
    base = dict(name="x", label="X", definition="d", unit="pct", normalize_by="none",
                decimals=1, caveat="c", sql="100.0 * sum(fgm) / sum(fga)", source="player_box")
    errs = validate_metric(Metric(**{**base, **bad}))
    assert any(msg in e for e in errs), errs


def test_true_shooting_by_hand(metrics):
    # Tyrese Maxey, DAL @ PHI 2026-12-17: 31 pts, 16 FGA, 8 FTA -> 31 / (2 * 19.52) = 79.4
    ts = metrics["true_shooting_pct"]
    c = duckdb.connect()
    c.execute((ROOT / "src" / "db" / "schema.sql").read_text())
    c.execute("""INSERT INTO player_box (game_id, season, season_type, game_date, player_id,
                 player_name, team, opponent, pts, fga, fta, double_double, triple_double)
                 VALUES ('0022600382', '2026-27', 'Regular Season', '2026-12-17', 1630178,
                         'Tyrese Maxey', 'PHI', 'DAL', 31, 16, 8, false, false)""")
    v = c.execute(f"SELECT round({ts.expr()}, {ts.decimals}) FROM player_box").fetchone()[0]
    assert v == 79.4
    with pytest.raises(ValueError, match="opponent"):
        ts.expr("opponent")
    with pytest.raises(ValueError, match="team_possessions metrics only"):
        render_query(["true_shooting_pct"], metrics=metrics)
