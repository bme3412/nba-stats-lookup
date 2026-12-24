"""nba_api calls with an on-disk cache, polite pacing and retry with backoff.

Every raw response is written (gzipped JSON, *.json.gz) to data/raw/nba_api/<season>/...
before it is used, so a rebuild never needs the network for data it has already seen.
"""
from __future__ import annotations

import gzip
import json
import time
from datetime import date
from pathlib import Path
from typing import Callable

from .download import RAW

API_DIR = RAW / "nba_api"
SLEEP = 1.0
_last_call = 0.0


def _call(fn: Callable[[], dict], retries: int = 5) -> dict:
    global _last_call
    for attempt in range(retries):
        wait = SLEEP - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.time()
        try:
            return fn()
        except Exception as e:  # nba_api raises a mix of requests/JSON errors
            if attempt == retries - 1:
                raise
            backoff = 2 ** (attempt + 1)
            print(f"    nba_api error ({type(e).__name__}: {e}); retry in {backoff}s")
            time.sleep(backoff)
    raise RuntimeError("unreachable")


def cached(path: Path, fn: Callable[[], dict], refresh: bool = False,
           valid: Callable[[dict], bool] | None = None) -> dict:
    """Return the cached response, or fetch it, check it with `valid`, and cache it."""
    path = path.with_name(path.name.removesuffix(".gz").removesuffix(".json") + ".json.gz")
    if path.exists() and not refresh:
        return json.loads(gzip.decompress(path.read_bytes()))
    data = _call(fn)
    if valid and not valid(data):
        raise ValueError(f"response failed validation, not cached: {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(data).encode()))
    tmp.rename(path)
    return data


def game_log(season: str, season_type: str, current: bool, players: bool = False) -> dict:
    """League game log: one row per team per game, or per player per game with players=True.

    Current season: one snapshot per day.
    """
    from nba_api.stats.endpoints import leaguegamelog

    slug = ("player_" if players else "") + season_type.lower().replace(" ", "_")
    name = f"leaguegamelog_{slug}" + (f"_{date.today():%Y%m%d}" if current else "") + ".json"
    return cached(
        API_DIR / season / name,
        lambda: leaguegamelog.LeagueGameLog(
            season=season, season_type_all_star=season_type,
            player_or_team_abbreviation="P" if players else "T", timeout=60).get_dict(),
    )


def play_by_play(season: str, game_id: str) -> dict:
    from nba_api.live.nba.endpoints import playbyplay

    def finished(d: dict) -> bool:  # never cache a game that is still in progress
        acts = d.get("game", {}).get("actions", [])
        return any(a.get("actionType") == "game" and a.get("subType") == "end" for a in acts)

    return cached(API_DIR / season / "pbp" / f"{game_id}.json",
                  lambda: playbyplay.PlayByPlay(game_id, timeout=60).get_dict(),
                  valid=finished)


def play_by_play_v3(season: str, game_id: str) -> dict:
    """stats.nba.com PlayByPlayV3 for one game (the source behind nba_data nbastatsv3), for
    pre-2020-21 games the bulk file lacks. Empty responses are not cached."""
    from nba_api.stats.endpoints import playbyplayv3

    return cached(API_DIR / season / "pbpv3" / f"{game_id}.json",
                  lambda: playbyplayv3.PlayByPlayV3(game_id=game_id, timeout=60).get_dict(),
                  valid=lambda d: bool(d.get("game", {}).get("actions")))


def all_players(refresh: bool = False) -> dict:
    from nba_api.stats.endpoints import commonallplayers

    return cached(API_DIR / "commonallplayers.json",
                  lambda: commonallplayers.CommonAllPlayers(
                      is_only_current_season=0, timeout=60).get_dict(),
                  refresh=refresh)


def player_awards(player_id: int, refresh: bool = False) -> dict:
    """Every award, All-NBA/All-Defensive/All-Rookie team, All-Star selection and monthly or
    weekly honor of one player (PlayerAwards), cached per player."""
    from nba_api.stats.endpoints import playerawards

    return cached(API_DIR / "players" / "awards" / f"{player_id}.json",
                  lambda: playerawards.PlayerAwards(player_id=player_id, timeout=60).get_dict(),
                  refresh=refresh,
                  valid=lambda d: d.get("resultSets", [{}])[0].get("name") == "PlayerAwards")


def player_info(player_id: int, refresh: bool = False) -> dict:
    """CommonPlayerInfo for one player (birthdate, height, position, draft), cached per player."""
    from nba_api.stats.endpoints import commonplayerinfo

    return cached(API_DIR / "players" / "info" / f"{player_id}.json",
                  lambda: commonplayerinfo.CommonPlayerInfo(player_id=player_id,
                                                            timeout=60).get_dict(),
                  refresh=refresh,
                  valid=lambda d: bool(d.get("resultSets", [{}])[0].get("rowSet")))
