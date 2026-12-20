"""Question pages (pages.yaml, src/pages/build.py) and the API that serves them.

The definition checks need no data. The full build runs only where data/warehouse.duckdb
exists (it reads the current season).
"""
import datetime as dt
import json
import string

import pytest
import sqlglot
from fastapi.testclient import TestClient

from src.agent.guard import prepare
from src.api import server
from src.etl.load import CURRENT_SEASON, DB_PATH
from src.pages import build as B

TEAMS = [("BOS", "Boston Celtics"), ("SAS", "San Antonio Spurs")]
THROUGH = dt.date(2026, 12, 19)


def all_defs() -> list[B.PageDef]:
    _, defs = B.load_defs()
    return [p for key, d in defs.items() for p in B.expand(key, d, TEAMS)]


def test_definitions_load_and_slugs_are_url_safe():
    pages = all_defs()
    assert len(pages) >= 18
    slugs = [p.slug for p in pages]
    assert len(set(slugs)) == len(slugs)
    assert all(server.SLUG_RE.fullmatch(s) for s in slugs)
    assert "on-off-bos" in slugs and not any("{" in p.question for p in pages)


@pytest.mark.parametrize("p", all_defs(), ids=lambda p: p.slug)
def test_query_passes_the_guard_and_matches_its_templates(p):
    """Every query is one the agent's guard accepts, filters the season, and returns the
    columns that `lead`, `columns` and the answer templates name."""
    sql = p.sql.replace("$season", CURRENT_SEASON).replace("$team", p.team or "")
    assert "$" not in sql
    prepared = prepare(sql, max_rows=B.MAX_ROWS)
    assert prepared.filters_season
    cols = sqlglot.parse_one(prepared.sql, read="duckdb").named_selects
    assert not p.lead or p.lead in cols
    assert set(p.columns) <= set(cols)
    assert not isinstance(p.chart, list) or set(p.chart) <= set(cols)
    for template in filter(None, [p.answer, p.answer_tied]):
        for _, name, _, _ in string.Formatter().parse(template):
            if name and "." in name:
                assert name.rsplit(".", 1)[1] in cols, name
    assert "{season}" in p.answer and "{through}" in p.answer   # the sentence stands alone


def page(**kw) -> B.PageDef:
    base = dict(slug="x", group="swings", question="Q?", sql="", how="h", lead="wins",
                answer="Through {through}, the {r1.team} lead {season} with {r1.wins}; "
                       "{by[B].wins} for B.",
                answer_tied="{leaders} are tied with {r1.wins} ({n_leaders}).")
    return B.PageDef(**{**base, **kw})


def test_answer_names_the_leader_or_the_tie():
    cols = ["team", "wins"]
    one = B.render_answer(page(), cols, [["A", 5], ["B", 3]], THROUGH)
    assert one == f"Through December 19, 2026, the A lead {CURRENT_SEASON} with 5; 3 for B."
    tied = B.render_answer(page(), cols, [["A", 5], ["B", 5], ["C", 1]], THROUGH)
    assert tied == "The A and the B are tied with 5 (2)."
    # no answer_tied: row 1 leads (a tie on a rounded rate is a display accident)
    assert B.render_answer(page(answer_tied=None), cols, [["A", 5], ["B", 5]], THROUGH
                           ).startswith("Through December 19, 2026, the A lead")
    with pytest.raises(B.PageError):
        B.render_answer(page(answer="{r1.nope}"), cols, [["A", 5], ["B", 3]], THROUGH)


def test_join_names():
    assert B.join_names(["A"]) == "A"
    assert B.join_names(["A", "B"]) == "A and B"
    assert B.join_names(["A", "B", "C"]) == "A, B and C"
    assert B.join_names(list("ABCDEFG")) == "A, B, C and 4 others"


def test_api_serves_built_pages_without_a_code(tmp_path, monkeypatch):
    (tmp_path / "index.json").write_text(json.dumps({"pages": [{"slug": "best-net-rating"}]}))
    (tmp_path / "best-net-rating.json").write_text(json.dumps({"slug": "best-net-rating"}))
    monkeypatch.setattr(server, "PAGES_DIR", tmp_path)
    monkeypatch.setattr(server, "ACCESS", server.Access(codes={"12345678": "a"}))  # gate on
    c = TestClient(server.app)
    assert c.get("/api/meta").status_code == 401
    assert c.get("/api/pages").json()["pages"][0]["slug"] == "best-net-rating"
    assert c.get("/api/pages/best-net-rating").json() == {"slug": "best-net-rating"}
    for bad in ("index", "nope", "..%2Findex", "Best-Net", "a.json"):
        assert c.get(f"/api/pages/{bad}").status_code == 404


@pytest.mark.skipif(not DB_PATH.exists(), reason="needs data/warehouse.duckdb")
def test_full_build_on_the_warehouse(tmp_path):
    pages, errors = B.build_all(out_dir=tmp_path / "pages")
    assert not errors
    index = json.loads((tmp_path / "pages" / "index.json").read_text())
    assert len(index["pages"]) == len(pages) >= 48
    assert not (tmp_path / "pages.building").exists()
    for p in pages:
        assert p["rows"] and p["answer"].endswith(".") and "{" not in p["answer"]
        assert len(p["labels"]) == len(p["columns"]) == len(p["rows"][0])
        assert CURRENT_SEASON in p["sql"]
