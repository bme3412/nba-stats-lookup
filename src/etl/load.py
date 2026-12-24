"""Build Parquet + data/warehouse.duckdb from raw files, then validate.

Per season:
  1. Game list + official team and player box scores from nba_api LeagueGameLog (cached).
  2. Play-by-play:
     - 2020-21 on: the nba_data cdnnba bulk CSVs; any game in the game log that is missing
       from them is fetched from the live cdn feed via nba_api (cached).
     - 1996-97 to 2019-20: nba_data nbastatsv3, translated by v3_adapter (rosters from the
       player box, shot zones from nba_data shotdetail). There is no live feed for them.
  3. Apply overrides/<game_id>.yaml, parse possessions, write data/parquet/.
Then rebuild the DuckDB tables from Parquet and write reports/validation_<season>.csv.

Usage: uv run python -m src.etl.load [--seasons 2024-25 ...]
"""
from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import duckdb
import pandas as pd
import yaml

from . import awards
from . import nba_api_client as api
from .download import CDN_SEASONS, HIST_SEASONS, ROOT, open_csv
from .parse_possessions import norm_team, parse_game
from .v3_adapter import adapt_season, shot_zones

CURRENT_SEASON = "2026-27"
ALL_SEASONS = HIST_SEASONS + CDN_SEASONS + [CURRENT_SEASON]
SEASON_TYPES = ["Regular Season", "Playoffs"]
PARQUET = ROOT / "data" / "parquet"
# NBA_DB_PATH: where the warehouse lives (the deployed API mounts it at /data).
DB_PATH = Path(os.environ.get("NBA_DB_PATH") or ROOT / "data" / "warehouse.duckdb")
OVERRIDES = ROOT / "overrides"
REPORTS = ROOT / "reports"


# ---------------------------------------------------------------- inputs

def season_type_of(game_id: str) -> str | None:
    return {"002": "Regular Season", "004": "Playoffs"}.get(game_id[:3])


def team_box_frame(season: str) -> pd.DataFrame:
    frames = []
    for st in SEASON_TYPES:
        d = api.game_log(season, st, current=season == CURRENT_SEASON)
        rs = d["resultSets"][0]
        df = pd.DataFrame(rs["rowSet"], columns=rs["headers"])
        frames.append(df)
    df = pd.concat(frames, ignore_index=True)
    df = df[df.GAME_ID.str[:3].isin(["002", "004"])]  # drops play-in / Cup final if present
    df["team"] = df.TEAM_ABBREVIATION.map(norm_team)
    df["is_home"] = df.MATCHUP.str.contains(" vs. ")
    df["opponent"] = df.MATCHUP.str.split(r" vs\. | @ ", regex=True).str[-1].map(norm_team)
    out = pd.DataFrame({
        "game_id": df.GAME_ID, "season": season,
        "season_type": df.GAME_ID.map(season_type_of),
        "game_date": pd.to_datetime(df.GAME_DATE).dt.date,
        "team": df.team, "opponent": df.opponent, "is_home": df.is_home, "wl": df.WL,
        "minutes": df.MIN,
    })
    for c in ["PTS", "FGM", "FGA", "FG3M", "FG3A", "FTM", "FTA", "OREB", "DREB", "REB",
              "AST", "STL", "BLK", "TOV", "PF", "PLUS_MINUS"]:
        out[c.lower()] = df[c]
    # Unfinished games can appear with null stats in a same-day log. Games that were never
    # played are listed with no result and zero minutes (BOS @ IND, 2013-04-16, cancelled
    # after the Boston Marathon bombing): drop them.
    out = out.dropna(subset=["pts"])
    never_played = out.wl.isna() & (out.minutes.fillna(0) == 0)
    return out[~never_played].reset_index(drop=True)


BOX_STATS = ["PTS", "FGM", "FGA", "FG3M", "FG3A", "FTM", "FTA", "OREB", "DREB", "REB",
             "AST", "STL", "BLK", "TOV", "PF", "PLUS_MINUS"]


def player_box_frame(season: str, game_ids: set[str] | None = None) -> pd.DataFrame:
    """Official player box scores (LeagueGameLog, player mode): one row per player per game.

    double_double / triple_double use the standard definition: 10+ in at least two / three
    of points, rebounds, assists, steals and blocks.
    """
    frames = []
    for st in SEASON_TYPES:
        d = api.game_log(season, st, current=season == CURRENT_SEASON, players=True)
        rs = d["resultSets"][0]
        frames.append(pd.DataFrame(rs["rowSet"], columns=rs["headers"]))
    df = pd.concat(frames, ignore_index=True)
    df = df[df.GAME_ID.str[:3].isin(["002", "004"])]
    if game_ids is not None:
        df = df[df.GAME_ID.isin(game_ids)]
    df = df.dropna(subset=["PTS"])
    out = pd.DataFrame({
        "game_id": df.GAME_ID, "season": season,
        "season_type": df.GAME_ID.map(season_type_of),
        "game_date": pd.to_datetime(df.GAME_DATE).dt.date,
        "player_id": df.PLAYER_ID.astype("int64"), "player_name": df.PLAYER_NAME,
        "team": df.TEAM_ABBREVIATION.map(norm_team),
        "opponent": df.MATCHUP.str.split(r" vs\. | @ ", regex=True).str[-1].map(norm_team),
        "is_home": df.MATCHUP.str.contains(" vs. "), "wl": df.WL,
        "minutes": df.MIN,
    })
    for c in BOX_STATS:
        out[c.lower()] = df[c].astype("int64")
    tens = sum((out[c] >= 10).astype(int) for c in ["pts", "reb", "ast", "stl", "blk"])
    out["double_double"] = tens >= 2
    out["triple_double"] = tens >= 3
    return out.reset_index(drop=True)


def shots_check(shots: pd.DataFrame, pbox: pd.DataFrame) -> pd.DataFrame:
    """Player-games where the shots table's FGA/FGM/3PA/3PM differ from the official box.

    Differences come from the feed (a shot later re-credited to another player, a stat
    correction that never reached the cdn feed); they are reported, not overridden.
    """
    s = shots.assign(fga=1, fgm=shots.made.astype(int),
                     fg3a=(shots.shot_type == "3pt").astype(int),
                     fg3m=((shots.shot_type == "3pt") & shots.made).astype(int))
    s = s.groupby(["game_id", "player_id"])[["fga", "fgm", "fg3a", "fg3m"]].sum().reset_index()
    b = pbox[["game_id", "player_id", "fga", "fgm", "fg3a", "fg3m"]]
    m = b.merge(s, on=["game_id", "player_id"], how="outer", suffixes=("", "_shots")).fillna(0)
    bad = pd.Series(False, index=m.index)
    for c in ["fga", "fgm", "fg3a", "fg3m"]:
        bad |= m[c] != m[f"{c}_shots"]
    return m[bad]


def player_box_check(pbox: pd.DataFrame, box: pd.DataFrame) -> pd.DataFrame:
    """Team-games where the players' totals differ from the official team box.

    Every stat must match exactly, except turnovers: the team's total also includes team
    turnovers (shot clock, 8-second, ...) credited to no player, so players <= team.
    """
    cols = ["pts", "fgm", "fg3m", "ftm", "oreb", "dreb", "ast", "stl", "blk", "tov"]
    s = pbox.groupby(["game_id", "team"])[cols].sum().reset_index()
    m = box[["game_id", "team"] + cols].merge(s, on=["game_id", "team"], how="left",
                                               suffixes=("", "_players"))
    bad = pd.Series(False, index=m.index)
    for c in cols:
        bad |= (m[f"{c}_players"] > m[c]) if c == "tov" else (m[c] != m[f"{c}_players"])
    return m[bad]


def bulk_actions(season: str) -> dict[str, list[dict]]:
    games: dict[str, list[dict]] = {}
    for playoffs in (False, True):
        f = open_csv("cdnnba", season, playoffs)
        if f is None:
            continue
        with f:
            df = pd.read_csv(f, low_memory=False)
        df = df.sort_values(["gameId", "orderNumber"])
        df = df.astype(object).where(df.notna(), None)
        for gid, g in df.groupby("gameId", sort=False):
            games[f"{int(gid):010d}"] = g.to_dict("records")
    return games


def v3_actions(season: str, pbox: pd.DataFrame,
               log_games: list[str] | None = None) -> tuple[dict[str, list[dict]], dict]:
    """nbastatsv3 play-by-play for a pre-2020-21 season, in the cdn action format.

    Games in the game log but not in the bulk file are fetched one by one from
    stats.nba.com PlayByPlayV3 (cached); those with no play-by-play there stay missing.
    """
    frames = []
    for playoffs in (False, True):
        f = open_csv("nbastatsv3", season, playoffs)
        if f is not None:
            with f:
                frames.append(pd.read_csv(f, low_memory=False))
    if not frames:
        return {}, {}
    zones: dict = {}
    for playoffs in (False, True):
        f = open_csv("shotdetail", season, playoffs)
        if f is not None:
            with f:
                zones.update(shot_zones(pd.read_csv(f, low_memory=False)))
    rosters: dict = {}
    for r in pbox[["game_id", "team", "player_id", "player_name"]].itertuples(index=False):
        rosters.setdefault(r.game_id, {}).setdefault(r.team, []).append(
            (int(r.player_id), r.player_name))
    df = pd.concat(frames, ignore_index=True)
    have = {f"{int(g):010d}" for g in df.gameId.unique()}
    extra = []
    for gid in sorted(set(log_games or []) - have):
        try:
            acts = api.play_by_play_v3(season, gid)["game"]["actions"]
        except Exception as e:
            print(f"    {gid}: no PlayByPlayV3 ({type(e).__name__})")
            continue
        extra.append(pd.DataFrame(acts).assign(gameId=int(gid)))
    if extra:
        print(f"  {season}: {len(extra)} games fetched from PlayByPlayV3")
        df = pd.concat([df] + extra, ignore_index=True)
    return adapt_season(df, rosters, zones)


def teams_seen(season: str) -> pd.DataFrame:
    """Tricodes used this season with their official team id and name (from the game log)."""
    rows = []
    for st in SEASON_TYPES:
        d = api.game_log(season, st, current=season == CURRENT_SEASON)["resultSets"][0]
        df = pd.DataFrame(d["rowSet"], columns=d["headers"])
        for r in df[["TEAM_ABBREVIATION", "TEAM_ID", "TEAM_NAME"]].drop_duplicates() \
                .itertuples(index=False):
            rows.append({"team": norm_team(r.TEAM_ABBREVIATION), "team_id": int(r.TEAM_ID),
                         "team_name": r.TEAM_NAME, "season": season})
    return pd.DataFrame(rows).drop_duplicates()


def live_actions(season: str, game_id: str) -> list[dict]:
    d = api.play_by_play(season, game_id)
    acts = d["game"]["actions"]
    return sorted(acts, key=lambda a: a.get("orderNumber", a["actionNumber"]))


def apply_overrides(game_id: str, actions: list[dict]) -> list[dict]:
    """overrides/<game_id>.yaml:
        note: why
        actions:
          - {actionNumber: 28, delete: true}
          - {actionNumber: 30, set: {teamTricode: BOS}}
          - {insert_after: 29, action: {actionType: rebound, ...}}
    """
    f = OVERRIDES / f"{game_id}.yaml"
    if not f.exists():
        return actions
    spec = yaml.safe_load(f.read_text())
    acts = [dict(a) for a in actions]
    for op in spec.get("actions", []):
        if "insert_after" in op:
            i = next(i for i, a in enumerate(acts) if a["actionNumber"] == op["insert_after"])
            acts.insert(i + 1, dict(op["action"]))
            continue
        i = next(i for i, a in enumerate(acts) if a["actionNumber"] == op["actionNumber"])
        if op.get("delete"):
            acts.pop(i)
        else:
            acts[i].update(op.get("set", {}))
    return acts


# ---------------------------------------------------------------- build

def raw_totals(game_id: str, actions: list[dict]) -> list[dict]:
    """Team totals counted straight from the feed's events, with no possession logic.
    Used to tell parser bugs (raw == box, possessions != box) from source errors
    (raw feed itself != box)."""
    t: dict[str, dict] = {}
    for a in actions:
        team = norm_team(a.get("teamTricode"))
        at = a.get("actionType")
        if not team:
            continue
        r = t.setdefault(team, {"game_id": game_id, "team": team, "pts": 0, "fgm": 0,
                                "fg3m": 0, "oreb": 0})
        made = a.get("shotResult") == "Made"
        if at in ("2pt", "3pt") and made:
            r["fgm"] += 1
            r["fg3m"] += at == "3pt"
            r["pts"] += 2 if at == "2pt" else 3
        elif at == "freethrow" and made:
            r["pts"] += 1
        elif at == "rebound" and a.get("subType") == "offensive" and a.get("personId"):
            r["oreb"] += 1
    return list(t.values())


def _parse_one(args):
    gid, acts = args
    acts = apply_overrides(gid, acts)
    r = parse_game(acts, gid)
    rt = raw_totals(gid, acts)
    for row in rt:
        row["oreb_label_conflicts"] = r.oreb_label_conflicts.get(row["team"], 0)
    return gid, r.possessions, r.resyncs, r.lineup_problems, rt, r.shots


def build_season(season: str, fetch_missing: bool = True) -> dict:
    box = team_box_frame(season)
    log_games = sorted(box.game_id.unique())
    pbox = player_box_frame(season, set(log_games))
    adapter_stats: dict = {}
    if season in HIST_SEASONS:
        bulk, adapter_stats = v3_actions(season, pbox, log_games)
        bulk_source = "nbastatsv3"
        fetch_missing = False  # no live feed exists for these games
    else:
        bulk, bulk_source = bulk_actions(season), "cdnnba"
    pbp: dict[str, list[dict]] = {}
    source: dict[str, str] = {}
    missing = [g for g in log_games if g not in bulk]
    for g in log_games:
        if g in bulk:
            pbp[g], source[g] = bulk[g], bulk_source
    if missing and season in HIST_SEASONS:
        print(f"  {season}: {len(missing)} games not in nbastatsv3 (no live feed for them)")
    elif missing:
        print(f"  {season}: {len(missing)} games not in bulk files -> nba_api live feed")
        for i, g in enumerate(missing):
            if not fetch_missing and not (api.API_DIR / season / "pbp" / f"{g}.json.gz").exists():
                continue
            try:
                pbp[g], source[g] = live_actions(season, g), "nba_api"
            except Exception as e:
                print(f"    {g}: could not fetch ({e})")
            if (i + 1) % 50 == 0:
                print(f"    fetched {i + 1}/{len(missing)}")

    rows, resyncs, lineup_problems, raw, shot_rows = [], Counter(), [], [], []
    with ProcessPoolExecutor() as ex:
        for gid, poss, rs, lp, rt, sh in ex.map(_parse_one, pbp.items(), chunksize=20):
            raw.extend(rt)
            rows.extend(poss)
            shot_rows.extend(sh)
            resyncs[gid] = rs
            lineup_problems.extend(lp)

    meta = box.drop_duplicates("game_id").set_index("game_id")
    pos = pd.DataFrame(rows)
    pos["season"] = season
    pos["season_type"] = pos.game_id.map(season_type_of)
    pos["game_date"] = pos.game_id.map(meta.game_date)

    # Neutral-site games list both teams as away; take the home team from the pbp score.
    n_home = box.groupby("game_id").is_home.transform("sum")
    for gid in box.game_id[n_home != 1].unique():
        h = home_from_pbp(pbp.get(gid, []))
        box.loc[box.game_id == gid, "is_home"] = box.loc[box.game_id == gid, "team"] == h
    home = box[box.is_home].set_index("game_id")
    away = box[~box.is_home].set_index("game_id")
    games = pd.DataFrame({"game_id": log_games})
    games["season"] = season
    games["season_type"] = games.game_id.map(season_type_of)
    games["game_date"] = games.game_id.map(meta.game_date)
    games["home_team"] = games.game_id.map(home.team)
    games["away_team"] = games.game_id.map(away.team)
    games["home_pts"] = games.game_id.map(home.pts)
    games["away_pts"] = games.game_id.map(away.pts)
    games["pbp_source"] = games.game_id.map(source)

    shots = pd.DataFrame(shot_rows)
    shots["season"] = season
    shots["season_type"] = shots.game_id.map(season_type_of)
    shots["game_date"] = shots.game_id.map(meta.game_date)

    players = player_rows(pbp, season)
    pbox_bad = player_box_check(pbox, box)
    shots_bad = shots_check(shots, pbox)

    PARQUET.mkdir(parents=True, exist_ok=True)
    for name, df in [("possessions", pos), ("games", games), ("team_box", box),
                     ("player_box", pbox), ("shots", shots),
                     ("teams_seen", teams_seen(season)),
                     ("players_seen", players),
                     ("pbp_raw_totals", pd.DataFrame(raw).assign(season=season))]:
        d = PARQUET / name
        d.mkdir(exist_ok=True)
        df.to_parquet(d / f"{season}.parquet", index=False)

    return {"season": season, "games_in_log": len(log_games), "games_parsed": len(pbp),
            "games_missing_pbp": sorted(set(log_games) - set(pbp)),
            "possessions": len(pos), "resyncs": sum(resyncs.values()),
            "lineup_problems": len(lineup_problems),
            "player_box_rows": len(pbox),
            "player_box_team_mismatches": sorted(pbox_bad.game_id.unique().tolist()),
            "shots": len(shots),
            "shots_vs_player_box_games": int(shots_bad.game_id.nunique()),
            "shots_vs_player_box_rows": int(len(shots_bad)),
            "pbp_source": bulk_source,
            "adapter": adapter_stats}


def home_from_pbp(actions: list[dict]) -> str | None:
    prev = 0
    for a in actions:
        sh = a.get("scoreHome")
        try:
            sh = int(sh)
        except (TypeError, ValueError):
            continue
        if sh > prev and a.get("teamTricode"):
            return norm_team(a["teamTricode"])
        prev = sh
    return None


def player_rows(pbp: dict[str, list[dict]], season: str) -> pd.DataFrame:
    names: dict[int, str] = {}
    for acts in pbp.values():
        for a in acts:
            pid = a.get("personId")
            if pid and a.get("playerNameI") and a.get("teamTricode"):
                names[int(pid)] = a["playerNameI"]
    return pd.DataFrame({"player_id": list(names), "pbp_name": list(names.values()),
                         "season": season})


# ---------------------------------------------------------------- warehouse

def build_warehouse() -> None:
    from nba_api.stats.static import teams as static_teams

    # Build into a new file and swap it in at the end, so a running API (which holds the
    # old file open read-only) never blocks a rebuild. Restart the API to pick up the new one.
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = DB_PATH.with_name(DB_PATH.stem + ".building.duckdb")
    tmp.unlink(missing_ok=True)
    con = duckdb.connect(str(tmp))
    con.execute((ROOT / "src" / "db" / "schema.sql").read_text())

    pq = lambda name: f"read_parquet('{PARQUET / name}/*.parquet', union_by_name=true)"

    # teams: today's 30 plus every historical tricode, linked to its franchise by team id
    cur = pd.DataFrame(static_teams.get_teams())
    con.register("cur", cur)
    con.execute(f"""
        INSERT INTO teams
        WITH seen AS (
          SELECT team, arg_max(team_id, season) AS team_id, arg_max(team_name, season) AS name,
                 min(season) AS first_season, max(season) AS last_season
          FROM {pq('teams_seen')} GROUP BY team)
        SELECT c.abbreviation, c.id, c.full_name, c.city, c.nickname, c.abbreviation,
               s.first_season, s.last_season, true
        FROM cur c LEFT JOIN seen s ON s.team = c.abbreviation
        UNION ALL
        SELECT s.team, s.team_id, s.name,
               regexp_replace(s.name, '\\s+\\S+$', ''), regexp_extract(s.name, '(\\S+)$', 1),
               coalesce(c.abbreviation, s.team), s.first_season, s.last_season, false
        FROM seen s LEFT JOIN cur c ON c.id = s.team_id
        WHERE s.team NOT IN (SELECT abbreviation FROM cur)""")

    con.execute(f"INSERT INTO games SELECT * FROM {pq('games')} ORDER BY game_id")
    con.execute(f"INSERT INTO team_box BY NAME SELECT * FROM {pq('team_box')}")
    con.execute(f"INSERT INTO player_box BY NAME SELECT * FROM {pq('player_box')}")
    con.execute(f"INSERT INTO shots BY NAME SELECT * FROM {pq('shots')} "
                "ORDER BY game_id, action_number")
    con.execute(f"INSERT INTO possessions BY NAME SELECT * FROM {pq('possessions')} "
                "ORDER BY game_id, possession_num")
    # The two big tables have no PRIMARY KEY (its index would be ~40% of the file), so check
    # their keys here instead: a duplicate fails the build, as the constraint would.
    for table, key in (("shots", "game_id, action_number"),
                       ("possessions", "game_id, possession_num")):
        dup = con.execute(f"SELECT {key}, count(*) FROM {table} GROUP BY ALL "
                          "HAVING count(*) > 1 LIMIT 5").fetchall()
        if dup:
            raise ValueError(f"duplicate {table} keys ({key}): {dup}")

    try:
        d = api.all_players()["resultSets"][0]
        cap = pd.DataFrame(d["rowSet"], columns=d["headers"])[["PERSON_ID", "DISPLAY_FIRST_LAST"]]
    except Exception as e:
        print(f"  CommonAllPlayers unavailable ({e}); using play-by-play names")
        cap = pd.DataFrame(columns=["PERSON_ID", "DISPLAY_FIRST_LAST"])
    con.register("cap", cap)
    con.execute(f"""
        INSERT INTO players (player_id, player_name, first_season, last_season)
        SELECT s.player_id,
               coalesce(any_value(cap.DISPLAY_FIRST_LAST), arg_max(s.pbp_name, s.season)),
               min(s.season), max(s.season)
        FROM {pq('players_seen')} s LEFT JOIN cap ON cap.PERSON_ID = s.player_id
        GROUP BY s.player_id
    """)
    load_awards(con)
    con.close()
    tmp.replace(DB_PATH)


def load_awards(con: duckdb.DuckDBPyConnection) -> None:
    """Player bio columns and the awards table, from the per-player cache (src/etl/awards.py;
    no network here: uncached players get NULLs / no awards)."""
    ids, _ = awards.player_ids_from(con, CURRENT_SEASON)
    info = awards.info_frame(ids)
    con.register("info", info)
    con.execute("""
        UPDATE players p SET birthdate = i.birthdate, height_in = i.height_in,
               weight_lb = i.weight_lb, position = i.position, country = i.country,
               school = i.school, draft_year = i.draft_year, draft_round = i.draft_round,
               draft_number = i.draft_number
        FROM info i WHERE i.player_id = p.player_id""")
    aw = awards.awards_frame(ids)
    con.register("aw", aw)
    # team: one of the teams the player has box-score lines for that season, matched on the
    # feed's team name: full name, then nickname ("LA Clippers" -> LAC), then city
    # ("Charlotte Bobcats" -> CHA, whose teams row carries today's name), then the player's
    # only team. NULL when the feed names none or nothing matches.
    con.execute("""
        INSERT INTO awards
        WITH cand AS (
          SELECT DISTINCT b.player_id, b.season, b.team, t.full_name, t.nickname, t.city
          FROM player_box b JOIN teams t USING (team)),
        n AS (SELECT player_id, season, count(*) n FROM cand GROUP BY ALL)
        SELECT a.player_id, a.season, a.award, a.kind, a.all_team_number,
               CASE WHEN a.team_name IS NOT NULL THEN coalesce(
                 (SELECT min(c.team) FROM cand c WHERE c.player_id = a.player_id
                    AND c.season = a.season AND c.full_name = a.team_name),
                 (SELECT min(c.team) FROM cand c WHERE c.player_id = a.player_id
                    AND c.season = a.season
                    AND c.nickname = regexp_extract(a.team_name, '(\\S+)$', 1)),
                 (SELECT min(c.team) FROM cand c WHERE c.player_id = a.player_id
                    AND c.season = a.season AND starts_with(a.team_name, c.city || ' ')),
                 (SELECT min(c.team) FROM cand c JOIN n USING (player_id, season)
                  WHERE c.player_id = a.player_id AND c.season = a.season AND n.n = 1
                    AND a.team_name NOT IN ('USA'))) END,
               a.team_name, a.conference, a.month, a.week
        FROM aw a
        -- a weekly/monthly honor needs games that season (the feed has Robert Parish, retired
        -- in 1997, as a 1998-99 Player of the Week)
        WHERE a.kind NOT IN ('weekly', 'monthly')
           OR EXISTS (SELECT 1 FROM n WHERE n.player_id = a.player_id AND n.season = a.season)
        ORDER BY a.season, a.award, a.all_team_number, a.player_id""")
    con.unregister("info"); con.unregister("aw")
    print(f"  awards: {len(aw)} rows; bio for {len(info)} of {len(ids)} players")


# ---------------------------------------------------------------- validation

VALIDATION_SQL = """
WITH p AS (
    SELECT game_id, offense_team AS team,
           sum(points) AS pts, sum(fg2m + fg3m) AS fgm, sum(fg3m) AS fg3m,
           sum(n_off_rebounds - n_team_off_rebounds) AS oreb
    FROM possessions WHERE season = $season GROUP BY ALL
)
SELECT b.game_id, b.game_date, b.team, g.pbp_source,
       b.pts, p.pts AS pbp_pts, r.pts AS raw_pts,
       b.fgm, p.fgm AS pbp_fgm, r.fgm AS raw_fgm,
       b.fg3m, p.fg3m AS pbp_fg3m, r.fg3m AS raw_fg3m,
       b.oreb, p.oreb AS pbp_oreb, r.oreb AS raw_oreb, r.oreb_label_conflicts
FROM team_box b
JOIN games g USING (game_id)
LEFT JOIN p ON p.game_id = b.game_id AND p.team = b.team
LEFT JOIN read_parquet('PARQUET_DIR/pbp_raw_totals/*.parquet') r
       ON r.game_id = b.game_id AND r.team = b.team
WHERE b.season = $season
"""


def validate(seasons: list[str]) -> pd.DataFrame:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    REPORTS.mkdir(exist_ok=True)
    summary = []
    for s in seasons:
        sql = VALIDATION_SQL.replace("PARQUET_DIR", str(PARQUET))
        df = con.execute(sql, {"season": s}).df()
        stats = ["pts", "fgm", "fg3m", "oreb"]
        for c in stats:
            df[f"d_{c}"] = df[f"pbp_{c}"] - df[c]
        df["ok"] = (df[[f"d_{c}" for c in stats]] == 0).all(axis=1)
        # cause: 'no_pbp' | 'source' (raw feed already disagrees with the box on every
        # differing stat) | 'feed_label' | 'feed_order' (pre-2020-21 only, see below) |
        # 'parser' (possession totals differ from the raw feed)
        raw_eq_box = pd.concat([(df[f"raw_{c}"] == df[c]) | (df[f"d_{c}"] == 0) for c in stats],
                               axis=1).all(axis=1)
        pbp_eq_raw = pd.concat([df[f"pbp_{c}"] == df[f"raw_{c}"] for c in stats],
                               axis=1).all(axis=1)
        df["cause"] = None
        df.loc[~df.ok & df.pbp_pts.isna(), "cause"] = "no_pbp"
        df.loc[~df.ok & df.pbp_pts.notna() & pbp_eq_raw & ~raw_eq_box, "cause"] = "source"
        # Feed labels a rebound 'offensive' though the team was on defense; box follows feed.
        relabel = ((df.pbp_oreb + df.oreb_label_conflicts == df.raw_oreb)
                   & (df.d_pts == 0) & (df.d_fgm == 0) & (df.d_fg3m == 0))
        df.loc[~df.ok & df.cause.isna() & relabel & (df.raw_oreb == df.oreb),
               "cause"] = "feed_label"
        df.loc[~df.ok & df.cause.isna() & relabel, "cause"] = "feed_label+source"
        # Older feed (before 2020-21): events are sometimes logged out of order, so the
        # possession logic can put an offensive rebound on the wrong side even though the
        # feed's own labels match the box. Accepted (decided 2026-12-17) only when OREB is
        # the sole difference and the feed's label count equals the box.
        if s in HIST_SEASONS:
            order = ((df.d_pts == 0) & (df.d_fgm == 0) & (df.d_fg3m == 0)
                     & (df.raw_oreb == df.oreb))
            df.loc[~df.ok & df.pbp_pts.notna() & df.cause.isna() & order, "cause"] = "feed_order"
        df.loc[~df.ok & df.pbp_pts.notna() & df.cause.isna(), "cause"] = "parser"
        games_ok = df.groupby("game_id").ok.all()
        bad = df[df.game_id.isin(games_ok[~games_ok].index)].sort_values(["game_id", "team"])
        bad.to_csv(REPORTS / f"validation_{s}.csv", index=False)
        summary.append({
            "season": s, "games": len(games_ok), "exact": int(games_ok.sum()),
            "match_rate": round(100 * games_ok.mean(), 2),
            "no_pbp": int(df.pbp_pts.isna().groupby(df.game_id).any().sum()),
            "source_err_games": int(df[df.cause == "source"].game_id.nunique()),
            "feed_label_games": int(df[df.cause.fillna("").str.startswith("feed_label")]
                                    .game_id.nunique()),
            "feed_order_games": int(df[df.cause == "feed_order"].game_id.nunique()),
            "parser_err_games": int(df[df.cause == "parser"].game_id.nunique()),
            "pts_off": int((df.d_pts.fillna(1) != 0).sum()),
            "fgm_off": int((df.d_fgm.fillna(1) != 0).sum()),
            "fg3m_off": int((df.d_fg3m.fillna(1) != 0).sum()),
            "oreb_off": int((df.d_oreb.fillna(1) != 0).sum()),
        })
    con.close()
    out = pd.DataFrame(summary)
    # Replace only the seasons validated here, so a nightly (current season only) keeps
    # the other seasons' rows.
    path = REPORTS / "validation_summary.csv"
    merged = out
    if path.exists():
        prev = pd.read_csv(path)
        merged = pd.concat([prev[~prev.season.isin(out.season)], out], ignore_index=True)
    merged.sort_values("season").to_csv(path, index=False)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", nargs="*", default=ALL_SEASONS)
    ap.add_argument("--no-fetch", action="store_true", help="only use cached nba_api pbp")
    a = ap.parse_args()
    stats = []
    for s in a.seasons:
        print(f"building {s}")
        st = build_season(s, fetch_missing=not a.no_fetch)
        print(f"  {st}")
        stats.append(st)
    (REPORTS).mkdir(exist_ok=True)
    (REPORTS / "build_stats.json").write_text(json.dumps(stats, indent=2, default=str))
    print("building warehouse")
    build_warehouse()
    print(validate(ALL_SEASONS if a.seasons == ALL_SEASONS else a.seasons).to_string(index=False))


if __name__ == "__main__":
    main()
