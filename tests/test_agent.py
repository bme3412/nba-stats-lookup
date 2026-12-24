"""Agent tests: SQL guardrails and the tool loop (scripted fake client, no API calls).

A small warehouse is built in a temp file from the parser fixture games, so these tests
don't need data/warehouse.duckdb or network access.
"""
import json
from pathlib import Path
from types import SimpleNamespace as NS

import duckdb
import pandas as pd
import pytest

from src.agent.agent import Agent
from src.agent.guard import GuardError, connect, execute, prepare
from src.etl.parse_possessions import parse_game

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("wh") / "test.duckdb"
    rows = []
    for gid, date in [("0022400001", "2024-10-22"), ("0022400223", "2024-11-12")]:
        for p in parse_game(json.loads((FIX / f"{gid}.json").read_text()), gid).possessions:
            p.update(season="2024-25", season_type="Regular Season", game_date=date)
            rows.append(p)
    c = duckdb.connect(str(path))
    c.execute((ROOT / "src" / "db" / "schema.sql").read_text())
    c.register("df", pd.DataFrame(rows))
    c.execute("INSERT INTO possessions BY NAME SELECT * FROM df")
    c.execute("INSERT INTO games VALUES ('0022400001','2024-25','Regular Season','2024-10-22',"
              "'BOS','ATL',116,117,'cdnnba')")
    c.close()
    return path


# ------------------------------------------------------------------ guard

@pytest.mark.parametrize("sql,msg", [
    ("DROP TABLE possessions", "only SELECT"),
    ("DELETE FROM games", "only SELECT"),
    ("SELECT 1; DROP TABLE games", "one statement"),
    ("PRAGMA database_list", "only SELECT"),
    ("ATTACH 'x.db' AS x", "only SELECT"),
    ("COPY games TO 'out.csv'", "only SELECT"),
    ("SET threads = 1", "only SELECT"),
    ("SELECT * FROM read_csv('reports/validation_summary.csv')", "table functions"),
    ("SELECT * FROM '/etc/passwd'", "not allowed"),
    ("SELECT * FROM information_schema.tables", "not allowed"),
    ("SELECT * FROM duckdb_settings()", "table functions"),
    ("SELECT {{true_shooting}} FROM team_possessions", "unknown metric"),
    ("SELECT {{offensive_rating:per_game}} FROM team_possessions", "already a rate"),
    ("SELECT {{points:sideways}} FROM team_possessions", "unknown macro option"),
    ("SELECT {{true_shooting_pct:opponent}} FROM player_box", "no :opponent"),
])
def test_guard_rejects(sql, msg):
    with pytest.raises(GuardError, match=msg):
        prepare(sql)


def test_guard_allows_ctes_and_applies_limit():
    p = prepare("WITH x AS (SELECT * FROM games) SELECT count(*) FROM x")
    assert p.limit_applied == 200 and "LIMIT 200" in p.sql
    assert prepare("SELECT * FROM games LIMIT 5").limit_applied is None
    assert prepare("SELECT * FROM games LIMIT 5000").limit_applied == 200


def test_macros_expand_and_are_recorded():
    p = prepare("SELECT team, {{offensive_rating}}, {{points:opponent:per_game}} "
                "FROM team_possessions WHERE season = '2024-25' GROUP BY team")
    assert p.metrics_used == ["offensive_rating", "points"]
    assert "{{" not in p.sql and p.filters_season
    assert "side = 'defense'" in p.sql  # opponent points
    assert not prepare("SELECT count(*) FROM games").filters_season


def test_connection_is_read_only_and_sandboxed(db):
    con = connect(db)
    with pytest.raises(duckdb.Error):
        con.execute("CREATE TABLE t (x INT)")
    with pytest.raises(duckdb.Error):
        con.execute("SELECT * FROM read_csv('pyproject.toml')")
    with pytest.raises(duckdb.Error):
        con.execute("SET enable_external_access = true")


def test_timeout_interrupts(db):
    con = connect(db)
    p = prepare("SELECT count(*) FROM possessions a, possessions b, possessions c, "
                "possessions d")
    with pytest.raises(GuardError, match="timed out"):
        execute(con, p, timeout_s=0.5)


# ------------------------------------------------------------------ agent loop

def block(type_, **kw):
    return NS(type=type_, **kw)


def message(stop, *blocks):
    return NS(stop_reason=stop, content=list(blocks),
              usage=NS(input_tokens=10, output_tokens=5, cache_read_input_tokens=0,
                       cache_creation_input_tokens=0))


class FakeClient:
    """Replays scripted responses and records every request."""

    def __init__(self, script):
        self.script, self.requests = list(script), []
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kw):
        self.requests.append({**kw, "messages": list(kw["messages"])})
        return self.script.pop(0)


def test_agent_loop_runs_tools_and_builds_answer(db):
    client = FakeClient([
        message("tool_use", block("tool_use", id="t1", name="list_metrics", input={})),
        message("tool_use",
                block("tool_use", id="t2", name="run_sql", input={"sql": "DROP TABLE games"}),
                block("tool_use", id="t3", name="run_sql", input={
                    "sql": "SELECT team, round({{offensive_rating}}, 1) AS ortg, "
                           "{{second_chance_3pm:total}} AS sc3 FROM team_possessions "
                           "WHERE season = '2024-25' GROUP BY team ORDER BY ortg DESC"})),
        message("end_turn", block("text", text="MIL led. Assumed 2024-25 regular season.")),
    ])
    agent = Agent(client=client, db_path=db)
    ans = agent.ask("Best offense?")

    assert ans.text.startswith("MIL led")
    assert [q.error is None for q in ans.queries] == [False, True]
    assert ans.final.columns == ["team", "ortg", "sc3"] and len(ans.final.rows) == 4
    assert [m.name for m in ans.metrics] == ["offensive_rating", "second_chance_3pm"]
    assert ans.notes == []

    # Both tool results went back in ONE user message, the rejected one flagged as an error.
    third = client.requests[2]["messages"]
    results = third[-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["t2", "t3"]
    assert results[0]["is_error"] and not results[1]["is_error"]
    # Request settings
    req = client.requests[0]
    assert req["model"] == "claude-opus-5-5" and req["fallbacks"] == "default"
    assert req["cache_control"] == {"type": "ephemeral"}
    assert all(t["strict"] for t in req["tools"])


def test_follow_up_keeps_history_and_notes_unfiltered_queries(db):
    client = FakeClient([
        message("end_turn", block("text", text="first")),
        message("tool_use", block("tool_use", id="t1", name="run_sql",
                                  input={"sql": "SELECT count(*) AS n FROM possessions"})),
        message("end_turn", block("text", text="second")),
    ])
    agent = Agent(client=client, db_path=db)
    agent.ask("q1")
    ans = agent.ask("q2")
    sent = client.requests[1]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert any("every season" in n for n in ans.notes)


def test_refusal_is_reported(db):
    agent = Agent(client=FakeClient([message("refusal")]), db_path=db)
    ans = agent.ask("...")
    assert "declined" in ans.text and ans.final is None


def test_progress_events(db):
    events = []
    agent = Agent(client=FakeClient([
        message("tool_use", block("tool_use", id="t1", name="run_sql",
                                  input={"sql": "SELECT count(*) AS n FROM games"})),
        message("end_turn", block("text", text="One game.\n")),
    ]), db_path=db)
    ans = agent.ask("q", on_event=events.append)
    assert ans.text == "One game."
    assert events == ["Thinking", "Running query 1", "Query 1 returned 1 row"]


def test_connections_can_coexist_and_stay_locked(db):
    # The API keeps one connection per session open; a second connect() must still work.
    a, b = connect(db), connect(db)
    assert b.execute("SELECT count(*) FROM games").fetchone()[0] >= 1
    for sql in ("SET lock_configuration = false", "SET enable_external_access = true"):
        with pytest.raises(duckdb.Error):
            b.execute(sql)
    a.close()
    b.close()


def test_sources_query_is_cited_not_shown(db):
    events = []
    agent = Agent(client=FakeClient([
        message("tool_use", block("tool_use", id="t1", name="run_sql", input={
            "sql": "SELECT game_id, game_date FROM games", "purpose": "sources"})),
        message("tool_use", block("tool_use", id="t2", name="run_sql", input={
            "sql": "SELECT count(*) AS n FROM games", "purpose": "answer"})),
        message("end_turn", block("text", text="One game.")),
    ]), db_path=db)
    ans = agent.ask("q", on_event=events.append)
    assert ans.final.columns == ["n"]                 # the sources query is not the answer table
    assert ans.sources_total == 1 and ans.sources_kind == "box_score"
    g = ans.sources[0]
    assert g["game_id"] == "0022400001" and g["home_team"] == "BOS"
    assert g["url"] == "https://www.nba.com/game/0022400001/box-score"
    assert "Listing source games (query 1)" in events
    assert ans.to_dict()["sources"]["games"][0]["url"] == g["url"]


def test_possession_answers_cite_play_by_play(db):
    agent = Agent(client=FakeClient([
        message("tool_use", block("tool_use", id="t1", name="run_sql", input={
            "sql": "SELECT game_id, sum(points) AS pts FROM possessions GROUP BY 1",
            "purpose": "answer"})),
        message("end_turn", block("text", text="Points.")),
    ]), db_path=db)
    ans = agent.ask("q")
    assert ans.sources_kind == "play_by_play"
    assert ans.sources and ans.sources[0]["url"].endswith("/play-by-play")


def test_mentions_are_passed_as_exact_ids(db):
    client = FakeClient([message("end_turn", block("text", text="ok"))])
    agent = Agent(client=client, db_path=db)
    agent.ask("How is #Nikola Jokić doing vs @Boston Celtics?", mentions=[
        {"kind": "player", "id": "203999", "name": "Nikola Jokić"},
        {"kind": "team", "id": "BOS", "name": "Boston Celtics"}])
    sent = agent.messages[0]["content"]
    assert sent.startswith("How is #Nikola Jokić")
    assert "#Nikola Jokić = player_id 203999" in sent and "@Boston Celtics = team 'BOS'" in sent


def test_entity_search(tmp_path):
    from src.api.server import search_entities
    con = duckdb.connect(str(tmp_path / "e.duckdb"))
    con.execute((ROOT / "src" / "db" / "schema.sql").read_text())
    con.execute("INSERT INTO teams VALUES "
                "('DEN',1,'Denver Nuggets','Denver','Nuggets','DEN','2021-22','2026-27',true),"
                "('BOS',2,'Boston Celtics','Boston','Celtics','BOS','2021-22','2026-27',true),"
                "('SEA',3,'Seattle SuperSonics','Seattle','SuperSonics','OKC','1996-97','2007-08',false)")
    con.execute("INSERT INTO players (player_id, player_name, first_season, last_season) VALUES (203999,'Nikola Jokić','2021-22','2026-27'),"
                "(1,'Nikola Vučević','2021-22','2026-27'),(2,'Old Jokic','2021-22','2022-23')")
    names = [e["name"] for e in search_entities(con, "jokic", "player")]
    assert names == ["Nikola Jokić", "Old Jokic"]          # accents ignored, current first
    assert search_entities(con, "nug", "team") == [{"kind": "team", "id": "DEN",
                                                    "name": "Denver Nuggets", "detail": "DEN"}]
    assert {e["id"] for e in search_entities(con, "", "team")} == {"DEN", "BOS"}  # all teams
    assert search_entities(con, "", "player") == []
    assert search_entities(con, "bos", "player") == []                # kind filters
    assert [e["kind"] for e in search_entities(con, "nikola")] == ["player", "player"]


def test_shot_chart_bins_shots_and_returns_a_zone_summary():
    from src.agent.shotchart import build, zone
    assert zone(0, 10) == "Restricted area" and zone(-230, 20) == "Corner 3"
    assert zone(0, 250) == "Above the break 3" and zone(60, 100) == "Paint"
    assert zone(150, 150) == "Mid-range"
    rows = [(0, 5, True, "A"), (2, 6, False, "A"), (-230, 10, True, "B"), (0, 900, False, "B")]
    c = build(["x", "y", "made", "series"], rows)
    a, b = c["series"]
    assert (a["att"], a["made"], len(a["hexes"])) == (2, 1, 1)       # same hexagon
    assert b["att"] == 1 and c["excluded"] == 1                      # the 900 is past half court
    assert {z["zone"]: z["att"] for z in b["zones"]}["Corner 3"] == 1
    # a threes chart: the (0, 0) "three" is a missing location, not drawn
    threes = [(-230, 10, True, "C")] * 20 + [(0, 0, False, "C")]
    t = build(["x", "y", "made", "series"], threes)
    assert t["series"][0]["att"] == 20 and t["excluded"] == 1


def test_shot_chart_query_is_kept_off_the_answer_table(db):
    agent = Agent(client=FakeClient([
        message("tool_use", block("tool_use", id="t1", name="run_sql", input={
            "sql": "SELECT 0.0 AS x, 10.0 AS y, true AS made FROM games", "purpose": "shot_chart"})),
        message("tool_use", block("tool_use", id="t2", name="run_sql", input={
            "sql": "SELECT count(*) AS n FROM games", "purpose": "answer"})),
        message("end_turn", block("text", text="One shot.")),
    ]), db_path=db)
    d = agent.ask("q").to_dict()
    assert d["columns"] == ["n"] and d["shot_chart"]["series"][0]["att"] == 1
    bad = Agent(client=FakeClient([
        message("tool_use", block("tool_use", id="t1", name="run_sql", input={
            "sql": "SELECT 1 AS x FROM games", "purpose": "shot_chart"})),
        message("end_turn", block("text", text="x")),
    ]), db_path=db)
    assert bad.ask("q").queries[0].error.startswith("a shot_chart query needs")
