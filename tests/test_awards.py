import gzip
import json
from datetime import date

import pandas as pd

from src.agent.guard import ALLOWED_TABLES
from src.etl import awards

HEADERS = ["PERSON_ID", "FIRST_NAME", "LAST_NAME", "TEAM", "DESCRIPTION",
           "ALL_NBA_TEAM_NUMBER", "SEASON", "MONTH", "WEEK", "CONFERENCE", "TYPE",
           "SUBTYPE1", "SUBTYPE2", "SUBTYPE3"]


def _row(desc, season, team="Golden State Warriors", num=None, month=None, week=None,
         conf=None):
    return [1, "A", "B", team, desc, num, season, month, week, conf, "Award", None, None, None]


def _write(tmp_path, pid, rows):
    d = tmp_path / "awards"
    d.mkdir(exist_ok=True)
    body = {"resultSets": [{"name": "PlayerAwards", "headers": HEADERS, "rowSet": rows}]}
    (d / f"{pid}.json.gz").write_bytes(gzip.compress(json.dumps(body).encode()))
    return d


def test_kind():
    assert awards._kind("All-NBA") == "all_team"
    assert awards._kind("NBA Cup All-Tournament Team") == "all_team"
    assert awards._kind("NBA All-Star") == "all_star"
    assert awards._kind("NBA All-Star Most Valuable Player") == "season_award"
    assert awards._kind("NBA Defensive Player of the Month") == "monthly"
    assert awards._kind("NBA Player of the Week") == "weekly"
    assert awards._kind("NBA Clutch Player of the Year") == "season_award"


def test_awards_frame(tmp_path, monkeypatch):
    monkeypatch.setattr(awards, "OVERRIDES", tmp_path / "none.yaml")
    monkeypatch.setattr(awards, "AWARDS_DIR", _write(tmp_path, 7, [
        _row("All-NBA", "2014-15", num="1", conf="1610612744"),
        _row("NBA Champion", "2014-15", num=""),
        _row("NBA Champion", "2014-15"),                        # feed duplicate
        _row("Olympic Gold Medal", "2012", team="USA"),         # not an NBA season
        _row("NBA Most Valuable Player", "1993-94"),            # before the warehouse
        _row("NBA Player of the Month", "2012-13", month="4/1/2013", conf="West"),
        _row("NBA Player of the Week", "2014-15", week="2014-11-03T00:00:00", conf="West"),
    ]))
    df = awards.awards_frame([7, 8])  # 8 is not cached: skipped
    assert sorted(df.award) == ["All-NBA", "NBA Champion", "NBA Player of the Month",
                                "NBA Player of the Week"]
    alln = df[df.award == "All-NBA"].iloc[0]
    assert alln.all_team_number == 1 and pd.isna(alln.conference)  # team id, not a conference
    pom = df[df.kind == "monthly"].iloc[0]
    assert pom.month == date(2013, 4, 1) and pom.conference == "West"
    assert df[df.kind == "weekly"].iloc[0].week == date(2014, 11, 3)


def test_height():
    assert awards._height_in("6-6") == 78
    assert awards._height_in("") is None


def test_awards_allowlisted():
    assert "awards" in ALLOWED_TABLES


def test_valid_season():
    assert awards._valid_season("2006-07") and awards._valid_season("1999-00")
    assert not awards._valid_season("2006-06") and not awards._valid_season("2024")


def test_overrides(tmp_path):
    f = tmp_path / "awards.yaml"
    f.write_text("fixes:\n  - match: {player_id: 1, season: '2006-07', award: X}\n"
                 "    set: {player_id: 2}\n    note: test\n")
    df = pd.DataFrame({"player_id": [1, 1], "season": ["2006-07", "2007-08"],
                       "award": ["X", "X"]})
    out = awards.apply_overrides(df, f)
    assert out.player_id.tolist() == [2, 1]


def test_repo_overrides_have_notes():
    import yaml
    for fix in yaml.safe_load(awards.OVERRIDES.read_text())["fixes"]:
        assert fix["note"]
