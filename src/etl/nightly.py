"""Nightly current-season update.

1. Pull today's LeagueGameLog snapshot for 2026-27 (cached per day).
2. Fetch play-by-play for any finished game not yet cached (live cdn feed via nba_api;
   1s between requests, retry with backoff; unfinished games are never cached).
3. Rebuild the 2026-27 Parquet.
4. Fetch awards and bio for new players, and refetch current players' awards once a week
   (src/etl/awards.py; about 10 minutes on the weekly refresh).
5. Rebuild the DuckDB warehouse, validate 2026-27.

Usage: uv run python -m src.etl.nightly
"""
from __future__ import annotations

import duckdb

from . import awards
from . import nba_api_client as api
from .load import CURRENT_SEASON, DB_PATH, build_season, build_warehouse, validate


def main() -> None:
    print(f"nightly: {CURRENT_SEASON}")
    st = build_season(CURRENT_SEASON)
    print(f"  {st}")
    try:
        api.all_players(refresh=True)  # pick up new players' full names
    except Exception as e:
        print(f"  player list refresh failed ({e}); keeping cached copy")
    try:
        con = duckdb.connect(str(DB_PATH), read_only=True)
        ids, cur = awards.player_ids_from(con, CURRENT_SEASON)
        con.close()
        fails = awards.fetch(ids, cur, refresh_current=True)
        print(f"  awards: {len(fails)} failures" + (f", first: {fails[0]}" if fails else ""))
    except Exception as e:
        print(f"  awards refresh failed ({e}); keeping cached awards")
    build_warehouse()
    print(validate([CURRENT_SEASON]).to_string(index=False))


if __name__ == "__main__":
    main()
