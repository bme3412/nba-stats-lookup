"""Sanity report for metrics.yaml.

1. Every metric, league-wide, per season and season type -> reports/metrics_league.csv
2. Team-level cross-check against official box scores (team_box) for the metrics the box can
   reproduce -> reports/metrics_vs_box.csv. Reports the largest absolute team-season gap.

Usage: uv run python -m src.metrics.sanity
"""
from __future__ import annotations

import duckdb
import pandas as pd

from src.etl.load import DB_PATH, REPORTS
from .registry import load_metrics, render_query

# Box-score versions of metrics that team_box can reproduce exactly (same definition).
BOX_EQUIV = {
    "points": "sum(pts) * 1.0 / count(*)",
    "efg_pct": "100.0 * (sum(fgm) + 0.5 * sum(fg3m)) / sum(fga)",
    "three_pt_pct": "100.0 * sum(fg3m) / sum(fg3a)",
    "three_pt_attempt_rate": "100.0 * sum(fg3a) / sum(fga)",
    "free_throw_rate": "sum(fta) * 1.0 / sum(fga)",
}


def main() -> None:
    metrics = load_metrics()
    con = duckdb.connect(str(DB_PATH), read_only=True)

    team_metrics = [n for n, m in metrics.items() if m.source == "team_possessions"]
    league = con.execute(render_query(team_metrics, group_by=["season", "season_type"],
                                      order_by="season, season_type", metrics=metrics)).df()
    league.to_csv(REPORTS / "metrics_league.csv", index=False)

    rows = []
    for name, box_sql in BOX_EQUIV.items():
        ours = con.execute(render_query([name], group_by=["season", "team"],
                                        where="season_type = 'Regular Season'",
                                        metrics=metrics)).df()
        box = con.execute(f"""SELECT season, team, {box_sql} AS box FROM team_box
                              WHERE season_type = 'Regular Season' GROUP BY ALL""").df()
        m = ours.merge(box, on=["season", "team"])
        m["gap"] = (m[name] - m["box"]).abs()
        rows.append({"metric": name, "team_seasons": len(m),
                     "max_abs_gap": round(m.gap.max(), 3), "mean_abs_gap": round(m.gap.mean(), 4)})
    vs_box = pd.DataFrame(rows)
    vs_box.to_csv(REPORTS / "metrics_vs_box.csv", index=False)
    con.close()

    pd.set_option("display.width", 250)
    print(league[league.season_type == "Regular Season"].drop(columns="season_type")
          .set_index("season").T.to_string())
    print()
    print(vs_box.to_string(index=False))


if __name__ == "__main__":
    main()
