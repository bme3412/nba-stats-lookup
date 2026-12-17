"""v3 adapter: the translations calibration showed matter (2024-25: 100% box match)."""
from src.etl.v3_adapter import adapt_game


def row(aid, at, team, pid, name, desc, st=None, clock="PT11M00.00S", nameI=None, team_id=None):
    return dict(actionId=aid, actionNumber=aid, clock=clock, period=1, teamTricode=team,
                teamId=team_id or {"NOP": 1610612740, "OKC": 1610612760}.get(team),
                personId=pid, playerName=name, playerNameI=nameI or (name and f"X. {name}"),
                actionType=at, subType=st, description=desc, xLegacy=0, yLegacy=0,
                shotDistance=0, shotResult=None)


ROSTER = {"OKC": [(1, "Jaylin Williams"), (2, "Jalen Williams"), (3, "Kenrich Williams"),
                  (4, "Luguentz Dort")],
          "NOP": [(10, "Yves Missi"), (11, "Trey Jemison III"), (12, "Moussa Diabaté")]}


def test_translations():
    rows = [
        row(1, "Jump Ball", "NOP", 10, "Missi", "Jump Ball Missi vs. Dort: Tip to Dort"),
        row(4, "Free Throw", "NOP", 10, "Missi", "Missi Free Throw 1 of 2 (1 PTS)", "Free Throw 1 of 2"),
        row(3, "Free Throw", "NOP", 10, "Missi", "MISS Missi Free Throw 2 of 2", "Free Throw 2 of 2"),
        row(2, "Free Throw", "OKC", 4, "Dort", "Dort Free Throw Technical (1 PTS)", "Free Throw Technical"),
        row(5, "Substitution", "NOP", 10, "Missi", "SUB: Jemison FOR Missi"),
        row(6, "Substitution", "OKC", 4, "Dort", "SUB: Jay. Williams FOR Dort"),
        row(7, "Substitution", "NOP", 11, "Jemison III", "SUB: Diabaté FOR Jemison III"),
        row(8, "Missed Shot", "OKC", 1, "Williams", "MISS Williams 26' 3PT Jump Shot", "Jump Shot",
            nameI="Jay. Williams"),
        row(9, "", "NOP", 12, "Diabate", "Diabate BLOCK (1 BLK)"),
        row(10, "Rebound", None, 1610612760, None, "Thunder Rebound", "Unknown"),
        row(11, "Made Shot", "OKC", 2, "Williams", "Williams 3' Layup (2 PTS) (Dort 1 AST)",
            "Layup Shot", nameI="Jal. Williams"),
    ]
    acts, st = adapt_game(rows, ROSTER)
    by = {a["actionNumber"]: a for a in acts if a.get("subType") != "in"}
    ins = [a for a in acts if a.get("subType") == "in"]

    assert [a["actionNumber"] for a in acts][:4] == [1, 2, 3, 4]        # actionId order
    assert by[1]["actionType"] == "jumpball" and by[1]["teamTricode"] == "OKC"  # tip winner
    assert by[4]["shotResult"] == "Made" and by[3]["shotResult"] == "Missed"    # "Missi" != MISS
    assert by[4]["subType"] == "1 of 2"
    assert "Technical" in by[2]["description"]                         # parser's tech rule
    assert [(a["teamTricode"], a["personId"]) for a in ins] == [("NOP", 11), ("OKC", 1), ("NOP", 12)]
    assert by[8]["actionType"] == "3pt" and by[8]["blockPersonId"] == 12
    assert by[10]["actionType"] == "rebound" and by[10]["teamTricode"] == "OKC"
    assert by[10]["personId"] is None                                  # team rebound
    assert by[11]["actionType"] == "2pt" and by[11]["assistPersonId"] == 4
    assert {k: st[k] for k in ("sub_unresolved", "tip_unresolved", "ast_unresolved")} == \
        {"sub_unresolved": 0, "tip_unresolved": 0, "ast_unresolved": 0}


def test_rebound_labels_from_running_counts_and_shot_zones():
    rows = [
        row(1, "Missed Shot", "OKC", 4, "Dort", "MISS Dort 25' 3PT Jump Shot", "Jump Shot"),
        row(2, "Rebound", "OKC", 1, "Williams", "Williams REBOUND (Off:1 Def:0)", "Unknown"),
        row(3, "Missed Shot", "OKC", 1, "Williams", "MISS Williams 2' Layup", "Layup Shot"),
        row(4, "Rebound", "NOP", 10, "Missi", "Missi REBOUND (Off:0 Def:1)", "Unknown"),
        row(5, "Rebound", "OKC", 1, "Williams", "Williams REBOUND (Off:1 Def:1)", "Unknown"),
    ]
    acts, st = adapt_game(rows, ROSTER, {1: ("Left Corner 3", -230.0, 10.0, 23.0)})
    by = {a["actionNumber"]: a for a in acts}
    assert [by[i]["subType"] for i in (2, 4, 5)] == ["offensive", "defensive", "defensive"]
    assert by[1]["area"] == "Left Corner 3" and by[3].get("area") is None
    assert st["shots"] == 2 and st["shots_with_zone"] == 1


def test_hard_names_resolve_against_the_box_roster():
    from src.etl.v3_adapter import _from_box
    box = {"PHX": [(1, "Markieff Morris"), (2, "Marcus Morris Sr."), (3, "Goran Dragic")],
           "BOS": [(4, "Grant Williams"), (5, "Robert Williams III")],
           "OKC": [(6, "Enes Freedom"), (7, "Steven Adams")],
           "LAL": [(8, "Sun Yue"), (9, "Kobe Bryant")]}
    assert _from_box(box, ["PHX"], "Mark Morris", None) == 1
    assert _from_box(box, ["PHX"], "Marc Morris", None) == 2
    assert _from_box(box, ["PHX"], "Morris Sr.", None) == 2
    assert _from_box(box, ["PHX"], "Morris", None) is None          # truly ambiguous
    assert _from_box(box, ["BOS"], "Williams III", None) == 5
    assert _from_box(box, ["BOS"], "Williams", None) is None        # no suffix: ambiguous
    assert _from_box(box, ["OKC"], "Kanter", None) == 6             # renamed
    assert _from_box(box, ["LAL"], "Yue", None) == 8                # family name first


def test_rebound_counts_that_run_backwards():
    # Some 1997-98 playoff games print totals remaining: Off:6 Def:5, then Def:4, ...
    rows = [row(1, "Rebound", "OKC", 1, "Williams", "Williams REBOUND (Off:2 Def:1)", "Unknown"),
            row(2, "Rebound", "OKC", 1, "Williams", "Williams REBOUND (Off:1 Def:1)", "Unknown"),
            row(3, "Rebound", "OKC", 1, "Williams", "Williams REBOUND (Off:1 Def:0)", "Unknown")]
    acts, _ = adapt_game(rows, ROSTER)
    assert [a["subType"] for a in acts] == ["offensive", "defensive", "offensive"]
