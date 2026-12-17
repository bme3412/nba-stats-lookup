"""FastAPI backend for the NBA stats UI. Personal use: binds to 127.0.0.1, no auth.

    uv run uvicorn src.api.server:app --host 127.0.0.1 --port 8000     (or: make api)

GET  /api/meta          coverage, current season, metrics
POST /api/ask           {question, session_id?} -> answer JSON (Answer.to_dict + session_id)
POST /api/ask/stream    same input; Server-Sent Events:
                          event: session  {"session_id"}
                          event: step     {"label"}         progress while the agent works
                          event: answer   {...answer JSON}
                          event: error    {"message"}
POST /api/session/reset {session_id}
"""
from __future__ import annotations

import json
import queue
import threading
import time
import uuid

import anthropic
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src.agent.agent import Agent
from src.agent.guard import connect
from src.etl.load import CURRENT_SEASON
from src.metrics.registry import load_metrics

app = FastAPI(title="NBA stats agent")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["GET", "POST"],
    allow_headers=["content-type"],
)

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


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    session_id: str | None = None


class ResetRequest(BaseModel):
    session_id: str


@app.get("/api/meta")
def meta() -> dict:
    con = connect()
    try:
        cov = con.execute("""SELECT season, season_type, count(*) AS games,
                                    max(game_date)::VARCHAR AS through
                             FROM games GROUP BY ALL ORDER BY season, season_type""").fetchall()
        teams = con.execute("SELECT team, full_name, city, nickname FROM teams ORDER BY team").fetchall()
    finally:
        con.close()
    return {
        "current_season": CURRENT_SEASON,
        "coverage": [{"season": s, "season_type": t, "games": g, "through": d}
                     for s, t, g, d in cov],
        "teams": [{"team": tm, "full_name": f, "city": c, "nickname": n} for tm, f, c, n in teams],
        "metrics": [{"name": m.name, "label": m.label, "definition": m.definition}
                    for m in load_metrics().values()],
    }


@app.post("/api/ask")
def ask(req: AskRequest) -> dict:
    sid, s = get_session(req.session_id)
    with s.lock:
        try:
            ans = s.agent.ask(req.question.strip())
        except anthropic.APIError as e:
            raise HTTPException(502, f"Claude API error: {e}") from None
    return {"session_id": sid, **ans.to_dict()}


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@app.post("/api/ask/stream")
def ask_stream(req: AskRequest) -> StreamingResponse:
    sid, s = get_session(req.session_id)
    q: queue.Queue = queue.Queue()

    def work() -> None:
        with s.lock:
            try:
                ans = s.agent.ask(req.question.strip(),
                                  on_event=lambda label: q.put(("step", {"label": label})))
                q.put(("answer", {"session_id": sid, **ans.to_dict()}))
            except anthropic.APIError as e:
                q.put(("error", {"message": f"Claude API error: {e}"}))
            except Exception as e:  # surface anything else to the UI instead of hanging
                q.put(("error", {"message": f"{type(e).__name__}: {e}"}))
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


@app.post("/api/session/reset")
def reset(req: ResetRequest) -> dict:
    with _sessions_lock:
        s = _sessions.pop(req.session_id, None)
    if s:
        s.agent.con.close()
    return {"ok": True}
