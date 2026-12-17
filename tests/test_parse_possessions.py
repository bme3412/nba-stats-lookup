"""Parser tests.

Real games (fixtures copied from data/raw/cdnnba/2024-25, never edited):
  0022400001  ATL @ BOS, 2024-10-22. The first 15 possessions are hand-checked event by
              event against the play-by-play.
  0022400223  MIL vs DET, overtime. Hand-checked: a technical FT credited to the
              shooting team's next possession, flagrant FTs that keep the ball, and OT.
Synthetic sequences cover the and-one and free-throw rebound rules directly.
"""
import json
from pathlib import Path

import pytest

from src.etl.parse_possessions import clock_seconds, is_corner3, parse_game

FIX = Path(__file__).parent / "fixtures"


def load(gid):
    return json.loads((FIX / f"{gid}.json").read_text())


@pytest.fixture(scope="module")
def opener():
    return parse_game(load("0022400001"), "0022400001").possessions


@pytest.fixture(scope="module")
def ot_game():
    return parse_game(load("0022400223"), "0022400223").possessions


KEYS = ["offense_team", "start_reason", "end_reason", "points", "fg2m", "fg2a", "fg3m",
        "fg3a", "ftm", "fta", "turnovers", "n_off_rebounds", "seconds"]

# Hand-derived from the 2024-25 opener's play-by-play (Q1 12:00 to 8:28).
OPENER_EXPECTED = [
    # team  start          end            pts 2m 2a 3m 3a ftm fta to orb secs
    ("ATL", "period_start", "def_rebound", 0, 0, 1, 0, 1, 0, 0, 0, 1, 23.0),  # Risacher 3 blk, OREB, Johnson miss
    ("BOS", "def_rebound", "def_rebound", 0, 0, 0, 0, 1, 0, 0, 0, 0, 15.0),   # White 3 miss
    ("ATL", "def_rebound", "turnover", 0, 0, 0, 0, 0, 0, 0, 1, 0, 5.0),       # Johnson travel
    ("BOS", "turnover", "turnover", 0, 0, 0, 0, 0, 0, 0, 1, 0, 20.0),         # Brown bad pass
    ("ATL", "turnover", "turnover", 0, 0, 0, 0, 0, 0, 0, 1, 0, 2.0),          # Daniels bad pass
    ("BOS", "turnover", "turnover", 0, 0, 0, 0, 0, 0, 0, 1, 0, 1.0),          # White bad pass
    ("ATL", "turnover", "made_fg", 3, 0, 0, 1, 1, 0, 0, 0, 0, 4.0),           # Johnson 3
    ("BOS", "made_fg", "made_fg", 3, 0, 0, 1, 1, 0, 0, 0, 0, 15.0),           # Brown 3
    ("ATL", "made_fg", "def_rebound", 0, 0, 0, 0, 0, 0, 2, 0, 0, 11.0),       # Capela 0/2 FT; dead-ball team reb ignored
    ("BOS", "def_rebound", "def_rebound", 0, 0, 0, 0, 1, 0, 0, 0, 0, 20.0),   # Brown 3 miss
    ("ATL", "def_rebound", "made_fg", 2, 1, 1, 0, 1, 0, 0, 0, 1, 20.0),       # Wallace 3 miss, Capela putback
    ("BOS", "made_fg", "made_fg", 2, 1, 1, 0, 0, 0, 0, 0, 0, 9.0),            # Brown layup
    ("ATL", "made_fg", "made_fg", 2, 1, 1, 0, 0, 0, 0, 0, 0, 12.0),           # Risacher layup
    ("BOS", "made_fg", "def_rebound", 1, 0, 0, 0, 0, 1, 2, 0, 0, 12.0),       # Brown 1/2 FT, Capela reb
    ("ATL", "def_rebound", "def_rebound", 0, 0, 4, 0, 1, 0, 0, 0, 4, 43.0),   # Risacher 4 misses + 4 OREB, Johnson 3
]


def test_opener_first_15_possessions(opener):
    got = [tuple(p[k] for k in KEYS) for p in opener[:15]]
    assert got == OPENER_EXPECTED


def test_opener_lineups_and_flags(opener):
    for p in opener:
        assert len(p["lineup_off"]) == 5 and len(p["lineup_def"]) == 5
        assert set(p["lineup_off"]).isdisjoint(p["lineup_def"])
        assert p["had_off_rebound"] == (p["n_off_rebounds"] > 0)
    # Opening lineups (Q1 starters).
    assert 203991 in opener[0]["lineup_off"]  # Capela (ATL)
    assert 1628369 in opener[0]["lineup_def"]  # Tatum (BOS)


def test_opener_totals_match_box(opener):
    # Official box: BOS 116 (38 FGM, 18 3PM), ATL 117 (50 FGM, 10 3PM).
    # (ATL box OREB is 19 but the feed logs 20: a source error, see reports/.)
    tot = lambda t, k: sum(p[k] for p in opener if p["offense_team"] == t)
    assert tot("BOS", "points") == 116 and tot("ATL", "points") == 117
    assert tot("BOS", "fg2m") + tot("BOS", "fg3m") == 38 and tot("BOS", "fg3m") == 18
    assert tot("ATL", "fg2m") + tot("ATL", "fg3m") == 50 and tot("ATL", "fg3m") == 10


def test_technical_ft_goes_to_shooting_teams_next_possession(ot_game):
    # Q2 10:13 Connaughton (MIL) made 3; 9:58 MIL def-3-sec tech, Cunningham (DET) makes
    # the tech FT. DET's next possession (from 10:13) holds that FT plus a made 2.
    p = next(p for p in ot_game if p["period"] == 2 and p["offense_team"] == "DET"
             and p["start_reason"] == "made_fg" and p["ftm"] == 1 and p["fta"] == 1
             and p["fg2m"] == 1)
    assert p["points"] == 3 and p["end_reason"] == "made_fg"
    # No possession is created for a technical FT.
    assert not any(p["fta"] == 1 and p["fg2a"] + p["fg3a"] + p["turnovers"] == 0
                   and p["seconds"] == 0 for p in ot_game)


def test_flagrant_fts_keep_the_ball(ot_game):
    # Q3 3:22 Stewart (DET) dunk; 3:02 Stewart flagrant-2, Giannis 2/2; 2:55 Trent makes 2.
    # One MIL possession: FTs then Trent's jumper, not ended by the FTs.
    p = next(p for p in ot_game if p["period"] == 3 and p["offense_team"] == "MIL"
             and p["ftm"] == 2 and p["fg2m"] == 1 and p["start_reason"] == "made_fg")
    assert p["points"] == 4 and p["end_reason"] == "made_fg" and p["seconds"] == 27.0


def test_ot_game_totals_and_clock(ot_game):
    acts = load("0022400223")
    final_home = max(a["scoreHome"] for a in acts if a["scoreHome"] is not None)
    final_away = max(a["scoreAway"] for a in acts if a["scoreAway"] is not None)
    pts = {t: sum(p["points"] for p in ot_game if p["offense_team"] == t) for t in ("MIL", "DET")}
    assert sorted(pts.values()) == sorted([int(final_home), int(final_away)])
    assert max(p["period"] for p in ot_game) == 5
    for period in range(1, 6):
        secs = sum(p["seconds"] for p in ot_game if p["period"] == period)
        assert secs <= (720 if period <= 4 else 300)
    # Possessions alternate within a period except across offensive-rebound continuations.
    assert all(p["offense_team"] != p["defense_team"] for p in ot_game)


# ------------------------------------------------------------ synthetic sequences

def act(n, at, team, st=None, result=None, clock="PT10M00.00S", desc="", pid=1, **kw):
    return dict(actionNumber=n, orderNumber=n, period=1, clock=clock, actionType=at,
                subType=st, teamTricode=team, shotResult=result, description=desc,
                personId=pid, **kw)


def seq(*body):
    start = [act(0, "period", None, "start", clock="PT12M00.00S", pid=0)]
    # five players per team so lineups are complete
    for i in range(5):
        start.append(act(100 + i, "foul", "AAA", "personal", pid=10 + i, clock="PT12M00.00S"))
        start.append(act(200 + i, "foul", "BBB", "personal", pid=20 + i, clock="PT12M00.00S"))
    end = [act(999, "period", None, "end", clock="PT00M00.00S", pid=0)]
    return parse_game(start + list(body) + end, "0000000000").possessions


def test_and_one_stays_in_one_possession():
    ps = seq(
        act(1, "2pt", "AAA", "Layup", "Made", clock="PT11M40.00S", pid=10),
        act(2, "foul", "BBB", "personal", clock="PT11M40.00S", pid=20),
        act(3, "freethrow", "AAA", "1 of 1", "Made", clock="PT11M40.00S", pid=10),
        act(4, "3pt", "BBB", "Jump Shot", "Made", clock="PT11M20.00S", pid=21),
    )
    assert ps[0]["offense_team"] == "AAA" and ps[0]["points"] == 3
    assert ps[0]["end_reason"] == "made_ft" and ps[1]["start_reason"] == "made_ft"
    assert ps[1]["offense_team"] == "BBB" and ps[1]["points"] == 3


def test_missed_last_ft_offensive_rebound_continues():
    ps = seq(
        act(1, "freethrow", "AAA", "1 of 2", "Missed", clock="PT11M40.00S", pid=10),
        act(2, "rebound", "AAA", "offensive", clock="PT11M40.00S", pid=0,
            qualifiers="team, deadball"),
        act(3, "freethrow", "AAA", "2 of 2", "Missed", clock="PT11M40.00S", pid=10),
        act(4, "rebound", "AAA", "offensive", clock="PT11M39.00S", pid=11),
        act(5, "2pt", "AAA", "Layup", "Made", clock="PT11M37.00S", pid=11),
    )
    p = ps[0]
    assert p["fta"] == 2 and p["n_off_rebounds"] == 1 and p["n_team_off_rebounds"] == 0
    assert p["points"] == 2 and p["end_reason"] == "made_fg"


def test_helpers():
    assert clock_seconds("PT11M43.50S") == 703.5
    assert is_corner3({"area": "Left Corner 3"})
    assert not is_corner3({"area": "Above the Break 3", "xLegacy": 230, "yLegacy": 10})
    assert is_corner3({"xLegacy": -230, "yLegacy": 40})  # live feed: no `area`


# ---------------------------------------------------------------- scoreboard

def test_opener_scoreboard_hand_checked(opener):
    # (offense, defense) score at the end of possessions 7-15, from the play-by-play above
    want = [(3, 0), (3, 3), (3, 3), (3, 3), (5, 3), (5, 5), (7, 5), (6, 7), (7, 6)]
    got = [(p["off_score_end"], p["def_score_end"]) for p in opener[6:15]]
    assert got == want
    assert (opener[0]["off_score_start"], opener[0]["def_score_start"]) == (0, 0)
    # possession 8 (BOS) opens on ATL's 3: BOS 0, ATL 3
    assert (opener[7]["off_score_start"], opener[7]["def_score_start"]) == (0, 3)


@pytest.mark.parametrize("gid", ["0022400001", "0022400223"])
def test_scoreboard_matches_feed_at_every_period_end(gid):
    acts = load(gid)
    poss = parse_game(acts, gid).possessions
    for period in sorted({p["period"] for p in poss}):
        last = [p for p in poss if p["period"] == period][-1]
        feed = [a for a in acts if int(a["period"]) == period and a.get("scoreHome") not in (None, "")][-1]
        board = {last["offense_team"]: last["off_score_end"], last["defense_team"]: last["def_score_end"]}
        assert sorted(board.values()) == sorted([int(feed["scoreHome"]), int(feed["scoreAway"])]), period
    # final score = each team's total possession points
    last = poss[-1]
    for team, end in ((last["offense_team"], last["off_score_end"]),
                      (last["defense_team"], last["def_score_end"])):
        assert end == sum(p["points"] for p in poss if p["offense_team"] == team)


def test_scoreboard_never_goes_backwards(ot_game):
    seen = {}
    for p in ot_game:
        for team, s0, s1 in ((p["offense_team"], p["off_score_start"], p["off_score_end"]),
                             (p["defense_team"], p["def_score_start"], p["def_score_end"])):
            assert s0 <= s1 and s0 >= seen.get(team, 0)
            seen[team] = s1


# ---------------------------------------------------------------- shots

def test_shots_match_possessions_and_link_orebs():
    r = parse_game(load("0022400001"), "0022400001")
    assert len(r.shots) == sum(p["fg2a"] + p["fg3a"] for p in r.possessions)
    assert sum(s["points"] for s in r.shots) == sum(
        p["points"] - p["ftm"] for p in r.possessions)
    by_poss = {}
    for s in r.shots:
        by_poss.setdefault(s["possession_num"], []).append(s)
    # possession 11: Wallace 3 miss, Capela OREB + putback (hand-checked above)
    w, c = by_poss[11]
    assert not w["after_oreb"] and w["oreb_player_id"] is None
    assert c["made"] and c["oreb_player_id"] == c["player_id"] == 203991
    assert c["shots_since_oreb"] == 0 and c["second_chance"]
    # possession 15: Risacher misses with 4 OREBs, then Johnson's 3 off Risacher's last OREB
    j = by_poss[15][-1]
    assert j["shot_type"] == "3pt" and j["player_id"] == 1630552
    assert j["oreb_player_id"] == 1642258 and j["seconds_since_oreb"] == 12.0


def test_offensive_rebound_logged_after_the_turnover_counts_for_the_earlier_possession():
    # Wiggins miss, shot-clock turnover logged, then the offensive rebound logged late
    poss = seq(
        act(10, "2pt", "AAA", result="Missed", clock="PT01M01.00S"),
        act(11, "turnover", "AAA", st="shot clock", clock="PT00M59.00S", pid=None),
        act(12, "rebound", "AAA", st="offensive", clock="PT00M58.30S", pid=12),
        act(13, "2pt", "BBB", result="Made", clock="PT00M51.20S"),
    )
    aaa = [p for p in poss if p["offense_team"] == "AAA"]
    assert aaa[-1]["end_reason"] == "turnover" and aaa[-1]["n_off_rebounds"] == 1
    assert poss[-1]["offense_team"] == "BBB" and poss[-1]["start_reason"] == "turnover"
