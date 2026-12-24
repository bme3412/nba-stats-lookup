"""Player awards and bio (birthdate, height, draft) from stats.nba.com.

PlayerAwards and CommonPlayerInfo are per-player endpoints, cached to
data/raw/nba_api/players/{awards,info}/<player_id>.json.gz. `fetch` fills the cache for every
player in player_box (about 2,900 players, 2 requests each: about 100 minutes the first time).
The nightly job refetches current players' awards once a week (weekly and monthly honors,
All-Star, end-of-season awards) and fetches new players once.

Kept: NBA seasons 1996-97 on (the warehouse's scope; awards before that are only known for
players who also played after it, so they would be incomplete). Dropped: Olympic medals (not
an NBA season), malformed seasons ('2006-06', a duplicate of a 2006-07 row), and weekly or
monthly honors in a season the player has no box-score line for (Robert Parish as a 1998-99
Player of the Week; done in load.load_awards). Duplicate rows (the feed lists some
championships twice) are removed. Rows the feed files under the wrong player are fixed in
overrides/awards.yaml.

Usage: uv run python -m src.etl.awards [--refresh-current]
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import time

import duckdb
import pandas as pd
import yaml

from . import nba_api_client as api
from .download import ROOT

AWARDS_DIR = api.API_DIR / "players" / "awards"
INFO_DIR = api.API_DIR / "players" / "info"
FIRST_SEASON = "1996-97"
REFRESH_DAYS = 7
OVERRIDES = ROOT / "overrides" / "awards.yaml"

KIND = [  # (pattern on DESCRIPTION, kind), first match wins
    (r"^All-NBA$|^All-Defensive Team$|^All-Rookie Team$|All-Tournament Team", "all_team"),
    (r"^NBA All-Star$", "all_star"),
    (r"^NBA Champion$", "champion"),
    (r"of the Month$", "monthly"),
    (r"of the Week$", "weekly"),
]


def _kind(desc: str) -> str:
    for pat, k in KIND:
        if re.search(pat, desc):
            return k
    return "season_award"  # MVP, DPOY, ROY, 6MOY, MIP, Finals MVP, All-Star MVP, Cup MVP, ...


def _read(path) -> dict | None:
    return json.loads(gzip.decompress(path.read_bytes())) if path.exists() else None


def fetch(player_ids: list[int], current_ids: set[int] = frozenset(),
          refresh_current: bool = False) -> list[tuple]:
    """Fill the cache. With refresh_current, current players' awards older than
    REFRESH_DAYS are refetched. Returns the failures (player_id, endpoint, error)."""
    fails = []
    now = time.time()
    for i, pid in enumerate(player_ids):
        f = AWARDS_DIR / f"{pid}.json.gz"
        stale = (refresh_current and pid in current_ids and f.exists()
                 and now - f.stat().st_mtime > REFRESH_DAYS * 86400)
        for fn, refresh in ((api.player_awards, stale), (api.player_info, False)):
            try:
                fn(pid, refresh=refresh)
            except Exception as e:
                fails.append((pid, fn.__name__, f"{type(e).__name__}: {e}"[:120]))
        if i and i % 250 == 0:
            print(f"  players {i}/{len(player_ids)}, {len(fails)} failures", flush=True)
    return fails


def _valid_season(s: str) -> bool:
    return (re.fullmatch(r"\d{4}-\d{2}", s) is not None
            and int(s[5:]) == (int(s[:4]) + 1) % 100)


def apply_overrides(df: pd.DataFrame, path=None) -> pd.DataFrame:
    path = path or OVERRIDES
    if not path.exists():
        return df
    for fix in yaml.safe_load(path.read_text()).get("fixes", []):
        hit = pd.Series(True, index=df.index)
        for k, v in fix["match"].items():
            hit &= df[k] == v
        if hit.sum() != 1:
            raise ValueError(f"awards override matches {int(hit.sum())} rows: {fix['match']}")
        for k, v in fix["set"].items():
            df.loc[hit, k] = v
    return df


def _month(s: str | None):
    """'04/01/2013' or '3/1/2025' -> date (first of the month)."""
    if not s:
        return None
    d = pd.to_datetime(s, format="%m/%d/%Y", errors="coerce")
    return None if pd.isna(d) else d.date()


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def awards_frame(player_ids: list[int]) -> pd.DataFrame:
    rows = []
    for pid in player_ids:
        d = _read(AWARDS_DIR / f"{pid}.json.gz")
        if not d:
            continue
        rs = d["resultSets"][0]
        for r in rs["rowSet"]:
            a = dict(zip(rs["headers"], r))
            season = a["SEASON"] or ""
            if not _valid_season(season) or season < FIRST_SEASON:
                continue  # Olympic medals ('2024'), typos ('2006-06'), pre-1996-97 seasons
            conf = a["CONFERENCE"] if a["CONFERENCE"] in ("East", "West") else None
            week = pd.to_datetime(a["WEEK"], errors="coerce") if a["WEEK"] else None
            rows.append({
                "player_id": pid,
                "season": season,
                "award": a["DESCRIPTION"],
                "kind": _kind(a["DESCRIPTION"]),
                "all_team_number": _int(a["ALL_NBA_TEAM_NUMBER"]),
                "team_name": a["TEAM"] or None,
                "conference": conf,
                "month": _month(a["MONTH"]),
                "week": None if week is None or pd.isna(week) else week.date(),
            })
    df = pd.DataFrame(rows, columns=["player_id", "season", "award", "kind", "all_team_number",
                                     "team_name", "conference", "month", "week"])
    df = apply_overrides(df)
    df["all_team_number"] = df["all_team_number"].astype("Int64")
    # The feed repeats some rows (championships listed twice): keep one per honor.
    return df.drop_duplicates(["player_id", "season", "award", "all_team_number", "month",
                               "week"]).reset_index(drop=True)


def _height_in(h: str | None):
    m = re.fullmatch(r"(\d+)-(\d+)", h or "")
    return int(m[1]) * 12 + int(m[2]) if m else None


def info_frame(player_ids: list[int]) -> pd.DataFrame:
    rows = []
    for pid in player_ids:
        d = _read(INFO_DIR / f"{pid}.json.gz")
        if not d or not d["resultSets"][0]["rowSet"]:
            continue
        rs = d["resultSets"][0]
        a = dict(zip(rs["headers"], rs["rowSet"][0]))
        bd = pd.to_datetime(a.get("BIRTHDATE"), errors="coerce")
        rows.append({
            "player_id": pid,
            "birthdate": None if pd.isna(bd) else bd.date(),
            "height_in": _height_in(a.get("HEIGHT")),
            "weight_lb": _int(a.get("WEIGHT")),
            "position": a.get("POSITION") or None,
            "country": a.get("COUNTRY") or None,
            "school": a.get("SCHOOL") or None,
            "draft_year": _int(a.get("DRAFT_YEAR")),  # 'Undrafted' -> NULL
            "draft_round": _int(a.get("DRAFT_ROUND")),
            "draft_number": _int(a.get("DRAFT_NUMBER")),
        })
    return pd.DataFrame(rows, columns=["player_id", "birthdate", "height_in", "weight_lb",
                                       "position", "country", "school", "draft_year",
                                       "draft_round", "draft_number"])


def player_ids_from(con: duckdb.DuckDBPyConnection, current_season: str):
    ids = [r[0] for r in con.execute(
        "SELECT player_id FROM player_box GROUP BY 1 ORDER BY max(season) DESC, 1").fetchall()]
    cur = {r[0] for r in con.execute(
        "SELECT DISTINCT player_id FROM player_box WHERE season = ?",
        [current_season]).fetchall()}
    return ids, cur


def main() -> None:
    from .load import CURRENT_SEASON, DB_PATH

    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh-current", action="store_true",
                    help=f"refetch current players' awards older than {REFRESH_DAYS} days")
    a = ap.parse_args()
    con = duckdb.connect(str(DB_PATH), read_only=True)
    ids, cur = player_ids_from(con, CURRENT_SEASON)
    con.close()
    fails = fetch(ids, cur, refresh_current=a.refresh_current)
    print(f"awards: {len(ids)} players, {len(fails)} failures")
    for f in fails[:20]:
        print("  ", f)


if __name__ == "__main__":
    main()
