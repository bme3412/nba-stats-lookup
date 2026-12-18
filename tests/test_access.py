"""Access codes and daily caps (src/api/access.py) and how the API enforces them."""
import json

import pytest
from fastapi.testclient import TestClient

from src.api import access as A
from src.api import server

DAY1 = 1_766_000_000.0          # 2025-12-17 in US Eastern
DAY2 = DAY1 + 86_400


def make(tmp_path, clock=lambda: DAY1, per_code=2, total=3):
    return A.Access(codes=A.parse_codes("alice:alice-code-1,bob:bob-code-22"),
                    per_code=per_code, total=total, log_path=tmp_path / "usage.jsonl", clock=clock)


def test_parse_codes_rejects_short_or_malformed():
    assert A.parse_codes("a:12345678, b:abcdefgh") == {"12345678": "a", "abcdefgh": "b"}
    assert A.parse_codes("") == {}
    for bad in ("nocolon", "a:short", ":12345678"):
        with pytest.raises(ValueError):
            A.parse_codes(bad)


def test_identify(tmp_path):
    a = make(tmp_path)
    assert a.identify("alice-code-1") == "alice"
    for bad in (None, "", "alice-code-2"):
        with pytest.raises(A.AccessDenied):
            a.identify(bad)
    assert A.Access(codes={}).identify(None) == "local"   # no codes: no gate


def test_open_mode_needs_no_code_but_keeps_the_cap(tmp_path):
    a = A.Access(codes={}, open=True, per_code=2, total=2, log_path=tmp_path / "u.jsonl",
                 clock=lambda: DAY1)
    assert not a.enabled
    name = a.identify(None)
    assert name == "public"
    a.charge(name, "q1")
    assert a.charge(name, "q2")["remaining_today"] == 0
    with pytest.raises(A.LimitReached):
        a.charge(name, "q3")


def test_caps_per_code_and_total_and_reset_next_day(tmp_path):
    now = [DAY1]
    a = make(tmp_path, clock=lambda: now[0])
    a.charge("alice", "q1")
    assert a.charge("alice", "q2")["remaining_today"] == 0
    with pytest.raises(A.LimitReached, match="all 2 questions"):
        a.charge("alice", "q3")
    a.charge("bob", "q4")                                  # total now 3
    with pytest.raises(A.LimitReached, match="daily question limit"):
        a.charge("bob", "q5")
    now[0] = DAY2
    assert a.status("alice")["remaining_today"] == 2       # a new day


def test_counts_survive_a_restart(tmp_path):
    a = make(tmp_path)
    a.charge("alice", "q1")
    lines = (tmp_path / "usage.jsonl").read_text().splitlines()
    assert json.loads(lines[0])["name"] == "alice"
    b = make(tmp_path)
    b._load_today()
    assert b.status("alice")["used_today"] == 1


def test_api_requires_a_code_and_enforces_the_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "ACCESS", make(tmp_path, per_code=1, total=5))
    c = TestClient(server.app)
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/access").status_code == 401
    assert c.get("/api/entities", params={"q": "bos"}).status_code == 401
    r = c.get("/api/access", headers={"x-access-code": "alice-code-1"})
    assert r.status_code == 200 and r.json()["remaining_today"] == 1
    server.ACCESS.charge("alice", "used up")
    r = c.post("/api/ask/stream", json={"question": "anything"},
               headers={"x-access-code": "alice-code-1"})
    assert r.status_code == 429 and "questions for today" in r.json()["detail"]
