"""FastAPI backend for the NBA stats UI.

    uv run uvicorn src.api.server:app --host 127.0.0.1 --port 8000     (or: make api)

Locally there is no gate. Deployed (deploy/), ACCESS_CODES turns on access codes: every
endpoint but /api/health needs an X-Access-Code header, and questions are capped per code
and per day (src/api/access.py). CORS_ORIGINS lists extra browser origins (comma-separated;
not needed when the UI is served from the same origin, as in deploy/).

GET  /api/health        liveness, no code needed
GET  /api/access        who the code belongs to and questions left today

GET  /api/meta          coverage, current season, metrics, teams
GET  /api/entities?q=&kind=team|player
                        teams (all 30, filtered by q) or players matching q, for tagging:
                        @ tags a team, # tags a player (accent-insensitive)
POST /api/ask           {question, session_id?, mentions?} -> answer JSON (Answer.to_dict +
                        session_id); mentions = [{kind: team|player, id, name}] tagged with @
POST /api/ask/stream    same input; Server-Sent Events:
                          event: session  {"session_id"}
                          event: step     {"label"}         progress while the agent works
                          event: answer   {...answer JSON}
                          event: error    {"message"}
POST /api/session/reset {session_id}

GET  /api/pages         the question pages (/q/<slug> in the UI): every page's slug, question
                        and answer sentence, plus all metric definitions. No code needed:
                        these are the public, indexable pages, and reading one costs nothing.
GET  /api/pages/{slug}  one page: answer, rows, SQL, definitions (built by src/pages/build.py)
"""
from __future__ import annotations

import json
import queue
import re
import threading
import time
import uuid

from typing import Literal

import os

import anthropic
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src.agent.agent import Agent
from src.agent.guard import connect
from src.api.access import Access, AccessDenied, LimitReached
from src.etl.load import CURRENT_SEASON
from src.metrics.registry import load_metrics
from src.pages.build import PAGES_DIR

app = FastAPI(title="NBA stats agent")
_origins = ["http://localhost:3000", "http://127.0.0.1:3000"] + [
    o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["content-type", "x-access-code"],
)

ACCESS = Access.from_env()


def who(x_access_code: str | None = Header(default=None)) -> str:
    """The caller's name from their access code (401 if wrong; 'local' with no codes set)."""
    try:
        return ACCESS.identify(x_access_code)
    except AccessDenied as e:
        raise HTTPException(401, str(e)) from None


def charge(name: str, question: str) -> None:
    """Count a question before any work (429 when a daily cap is used up)."""
    try:
        ACCESS.charge(name, question)
    except LimitReached as e:
        raise HTTPException(429, str(e)) from None


ANSWER_LOG_CHARS = 4000


def log_answer(name: str, sid: str, question: str, started: float, ans=None,
               error: str | None = None) -> None:
    """Write the outcome of one question to the usage log (see Access.record)."""
    fields: dict = {"session_id": sid, "seconds": round(time.time() - started, 1)}
    if ans is None:
        fields.update(status="error", error=(error or "")[:500])
    else:
        d = ans.to_dict()
        status = ans.stop_reason if ans.stop_reason in ("refusal", "max_tokens") else (
            "ok" if d["sql"] else "no_table")
        fields.update(status=status, answer=d["answer"][:ANSWER_LOG_CHARS], sql=d["sql"],
                      rows=len(d["rows"]), queries=len(d["all_queries"]),
                      failed_queries=sum(1 for q in d["all_queries"] if q["error"]),
                      usage=d["usage"])
    ACCESS.record(name, question, **fields)


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@app.get("/api/access")
def access(name: str = Depends(who)) -> dict:
    return {"required": ACCESS.enabled, **ACCESS.status(name)}

SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _page_file(name: str) -> dict:
    try:
        return json.loads((PAGES_DIR / f"{name}.json").read_text())
    except (OSError, ValueError):
        raise HTTPException(404, "no such page") from None


@app.get("/api/pages")
def pages_index() -> dict:
    return _page_file("index")


@app.get("/api/pages/{slug}")
def page(slug: str) -> dict:
    if slug == "index" or not SLUG_RE.fullmatch(slug):
        raise HTTPException(404, "no such page")
    return _page_file(slug)


SESSION_TTL_S = 6 * 3600
MAX_SESSIONS = 50


class Session:
    def __init__(self) -> None:
        self.agent = Agent()
        self.lock = threading.Lock()
        self.last_used = time.time()


_sessions: dict[str, Session] = {}
_sessions_lock = threading.Lock()


def get_session(session_id: str | None) -> tuple[str, Session]:
    with _sessions_lock:
        now = time.time()
        for sid in [k for k, s in _sessions.items() if now - s.last_used > SESSION_TTL_S]:
            _sessions.pop(sid).agent.con.close()
        if session_id and session_id in _sessions:
            s = _sessions[session_id]
        else:
            if len(_sessions) >= MAX_SESSIONS:
                oldest = min(_sessions, key=lambda k: _sessions[k].last_used)
                _sessions.pop(oldest).agent.con.close()
            session_id = uuid.uuid4().hex
            s = _sessions[session_id] = Session()
        s.last_used = now
        return session_id, s


class Mention(BaseModel):
    kind: Literal["team", "player"]
    id: str = Field(min_length=1, max_length=20)   # tricode or player_id
    name: str = Field(min_length=1, max_length=80)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    session_id: str | None = None
    mentions: list[Mention] = Field(default_factory=list, max_length=10)


class ResetRequest(BaseModel):
    session_id: str


@app.get("/api/meta", dependencies=[Depends(who)])
def meta() -> dict:
    con = connect()
    try:
        cov = con.execute("""SELECT season, season_type, count(*) AS games,
                                    max(game_date)::VARCHAR AS through
                             FROM games GROUP BY ALL ORDER BY season, season_type""").fetchall()
        teams = con.execute("SELECT team, full_name, city, nickname FROM teams WHERE is_current "
                            "ORDER BY team").fetchall()
        sizes = con.execute("""SELECT (SELECT count(*) FROM possessions),
                                      (SELECT count(*) FROM shots),
                                      (SELECT count(*) FROM games),
                                      (SELECT count(DISTINCT season) FROM games)""").fetchone()
    finally:
        con.close()
    return {
        "current_season": CURRENT_SEASON,
        "sizes": {"possessions": sizes[0], "shots": sizes[1], "games": sizes[2],
                  "seasons": sizes[3]},
        "coverage": [{"season": s, "season_type": t, "games": g, "through": d}
                     for s, t, g, d in cov],
        "teams": [{"team": tm, "full_name": f, "city": c, "nickname": n} for tm, f, c, n in teams],
        "metrics": [{"name": m.name, "label": m.label, "definition": m.definition}
                    for m in load_metrics().values()],
    }


def search_entities(con, q: str, kind: str | None = None, limit: int | None = None) -> list[dict]:
    """Teams and/or players whose names match q (case- and accent-insensitive).

    kind='team': every team when q is empty (30), else the matching teams.
    kind='player': matching players (none for an empty q), at most 12.
    Prefix matches first, then current players before past ones.
    """
    q = q.strip()
    if limit is None:
        limit = 30 if kind == "team" else 12
    if not q:
        if kind == "player":
            return []
        return [{"kind": "team", "id": t, "name": n, "detail": t}
                for t, n in con.execute("SELECT team, full_name FROM teams WHERE is_current "
                                        "ORDER BY full_name")
                .fetchall()][:limit]
    rows = con.execute("""
        WITH k AS (SELECT strip_accents(lower(?)) AS k),
        t AS (
          SELECT 'team' AS kind, team AS id, full_name AS name, team AS detail,
                 CASE WHEN lower(team) = k OR strip_accents(lower(full_name)) LIKE k || '%'
                        OR strip_accents(lower(nickname)) LIKE k || '%'
                        OR strip_accents(lower(city)) LIKE k || '%' THEN 0 ELSE 1 END AS pre,
                 0 AS past
          FROM teams, k
          WHERE is_current AND (strip_accents(lower(full_name)) LIKE '%' || k || '%'
                                OR lower(team) = k)),
        p AS (
          SELECT 'player' AS kind, p.player_id::VARCHAR AS id, p.player_name AS name,
                 coalesce(b.team, '') || ' · ' || p.first_season || ' to ' || p.last_season
                   AS detail,
                 CASE WHEN strip_accents(lower(p.player_name)) LIKE k || '%'
                        OR strip_accents(lower(p.player_name)) LIKE '% ' || k || '%'
                      THEN 0 ELSE 1 END AS pre,
                 CASE WHEN p.last_season = (SELECT max(last_season) FROM players) THEN 0
                      ELSE 1 END AS past
          FROM players p CROSS JOIN k
          LEFT JOIN (SELECT player_id, arg_max(team, game_date) AS team FROM player_box
                     GROUP BY player_id) b USING (player_id)
          WHERE strip_accents(lower(p.player_name)) LIKE '%' || k || '%')
        SELECT kind, id, name, detail FROM (SELECT * FROM t UNION ALL SELECT * FROM p)
        WHERE ? IS NULL OR kind = ?
        ORDER BY pre, past, kind DESC, name
        LIMIT ?""", [q, kind, kind, limit]).fetchall()
    return [{"kind": k, "id": i, "name": n, "detail": d} for k, i, n, d in rows]


@app.get("/api/entities", dependencies=[Depends(who)])
def entities(q: str = Query("", max_length=40),
             kind: Literal["team", "player"] | None = None) -> list[dict]:
    con = connect()
    try:
        return search_entities(con, q, kind)
    finally:
        con.close()


@app.post("/api/ask")
def ask(req: AskRequest, name: str = Depends(who)) -> dict:
    charge(name, req.question)
    sid, s = get_session(req.session_id)
    started = time.time()
    with s.lock:
        try:
            ans = s.agent.ask(req.question.strip(), mentions=_mentions(req))
        except anthropic.APIError as e:
            log_answer(name, sid, req.question, started, error=f"Claude API error: {e}")
            raise HTTPException(502, f"Claude API error: {e}") from None
    log_answer(name, sid, req.question, started, ans)
    return {"session_id": sid, **ans.to_dict()}


def _mentions(req: AskRequest) -> list[dict]:
    return [m.model_dump() for m in req.mentions]


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@app.post("/api/ask/stream")
def ask_stream(req: AskRequest, name: str = Depends(who)) -> StreamingResponse:
    charge(name, req.question)
    sid, s = get_session(req.session_id)
    q: queue.Queue = queue.Queue()
    started = time.time()

    def work() -> None:
        with s.lock:
            try:
                ans = s.agent.ask(req.question.strip(), mentions=_mentions(req),
                                  on_event=lambda label: q.put(("step", {"label": label})))
                q.put(("answer", {"session_id": sid, **ans.to_dict()}))
                log_answer(name, sid, req.question, started, ans)
            except anthropic.APIError as e:
                q.put(("error", {"message": f"Claude API error: {e}"}))
                log_answer(name, sid, req.question, started, error=f"Claude API error: {e}")
            except Exception as e:  # surface anything else to the UI instead of hanging
                q.put(("error", {"message": f"{type(e).__name__}: {e}"}))
                log_answer(name, sid, req.question, started, error=f"{type(e).__name__}: {e}")
            finally:
                q.put(None)

    threading.Thread(target=work, daemon=True).start()

    def events():
        yield _sse("session", {"session_id": sid})
        while True:
            try:
                item = q.get(timeout=15)
            except queue.Empty:
                yield ": keep-alive\n\n"
                continue
            if item is None:
                break
            yield _sse(*item)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/session/reset", dependencies=[Depends(who)])
def reset(req: ResetRequest) -> dict:
    with _sessions_lock:
        s = _sessions.pop(req.session_id, None)
    if s:
        s.agent.con.close()
    return {"ok": True}
