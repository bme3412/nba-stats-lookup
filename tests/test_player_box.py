"""player_box loader: column mapping, the double/triple-double rule, the team-total check."""
import pandas as pd

from src.etl import load

HEADERS = ['SEASON_ID', 'PLAYER_ID', 'PLAYER_NAME', 'TEAM_ID', 'TEAM_ABBREVIATION', 'TEAM_NAME',
           'GAME_ID', 'GAME_DATE', 'MATCHUP', 'WL', 'MIN', 'FGM', 'FGA', 'FG_PCT', 'FG3M', 'FG3A',
           'FG3_PCT', 'FTM', 'FTA', 'FT_PCT', 'OREB', 'DREB', 'REB', 'AST', 'STL', 'BLK', 'TOV',
           'PF', 'PTS', 'PLUS_MINUS', 'FANTASY_PTS', 'VIDEO_AVAILABLE']


def row(pid, name, team, gid, matchup, pts, reb, ast, stl=0, blk=0, fgm=0):
    return ['22025', pid, name, 1, team, team, gid, '2025-10-21', matchup, 'W', 36,
            fgm, 10, 0.5, 0, 0, 0.0, 0, 0, 0.0, 0, reb, reb, ast, stl, blk, 0, 0, pts, 5, 0, 1]


def test_player_box_frame(monkeypatch):
    rows = [
        row(1, "Triple Pts", "BKN", "0022500001", "BKN vs. NYK", 25, 11, 10),
        row(2, "Defensive Triple", "BKN", "0022500001", "BKN vs. NYK", 10, 4, 2, stl=10, blk=10),
        row(3, "Almost", "NYK", "0022500001", "NYK @ BKN", 30, 12, 9),
        row(4, "Play-in", "NYK", "0052500001", "NYK @ MIA", 40, 15, 15),  # dropped
    ]

    def fake_log(season, st, current, players=False):
        assert players
        return {"resultSets": [{"headers": HEADERS,
                                "rowSet": rows if st == "Regular Season" else []}]}

    monkeypatch.setattr(load.api, "game_log", fake_log)
    df = load.player_box_frame("2025-26").set_index("player_id")
    assert list(df.index) == [1, 2, 3]
    assert df.loc[1, "triple_double"] and df.loc[2, "triple_double"]
    assert df.loc[3, "double_double"] and not df.loc[3, "triple_double"]
    assert df.loc[3, "opponent"] == "BKN" and not df.loc[3, "is_home"]
    assert df.loc[1, "season_type"] == "Regular Season"


def test_player_box_check_flags_team_mismatch():
    cols = ["pts", "fgm", "fg3m", "ftm", "oreb", "dreb", "ast", "stl", "blk", "tov"]
    players = pd.DataFrame([dict(game_id="g", team="BOS", **{c: 1 for c in cols}),
                            dict(game_id="g", team="BOS", **{c: 2 for c in cols})])
    box_ok = pd.DataFrame([dict(game_id="g", team="BOS", **{c: 3 for c in cols})])
    box_bad = box_ok.assign(pts=4)
    assert load.player_box_check(players, box_ok).empty
    assert len(load.player_box_check(players, box_bad)) == 1
    # team turnovers: the team may have more turnovers than its players, never fewer
    assert load.player_box_check(players, box_ok.assign(tov=5)).empty
    assert len(load.player_box_check(players, box_ok.assign(tov=2))) == 1
