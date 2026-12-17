"""NBA stats agent: Claude + three local tools (get_schema, list_metrics, run_sql).

    from src.agent.agent import Agent
    a = Agent()
    ans = a.ask("Who led the league in second-chance threes per game?")
    ans.text, ans.final, ans.metrics, ans.notes

Follow-ups reuse the same Agent: a.ask("and on defense?") continues the conversation.
"""
from __future__ import annotations

import json
import re
from typing import Callable
from dataclasses import dataclass, field

import anthropic

from src.etl.load import CURRENT_SEASON
from src.metrics.registry import Metric, load_metrics

from .guard import connect
from .tools import TOOLS, QueryRecord, get_schema, list_metrics, run_sql

MODEL = "claude-opus-5-5"
EFFORT = "medium"
MAX_TOOL_ROUNDS = 12
FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM = f"""You answer NBA questions by querying a local DuckDB warehouse of possession-level \
data (2021-22 through {CURRENT_SEASON}, regular season and playoffs).

How to work:
- Call get_schema and list_metrics before your first query in a conversation.
- Answer only from rows returned by run_sql. Never state a number you did not query.
- Any metric that exists in list_metrics must come from its macro ({{{{name}}}}, \
{{{{name:opponent}}}}, {{{{name:per_game}}}}, ...). Do not write your own formula for it. \
Plain column totals (for example sum(fg3m)) are fine for simple counts. If a question needs a \
rate or ratio that is not a named metric, say it is not in metrics.yaml rather than inventing \
one.
- Defaults: if the question names no season, use season = '{CURRENT_SEASON}' (the current \
season); if it names no season type, use 'Regular Season'. Say which defaults you applied in \
your answer.
- Players: find ids in the players table, then filter possessions with list_contains(lineup, id) \
on team_possessions (on court for his team). Shots are not attributed to players, so you cannot \
answer "how many threes did X make"; say so and offer the on-court team numbers instead.
- Rank questions: ORDER BY the metric and LIMIT to a sensible number. Include \
sample_possessions or games so the reader can judge sample size, and warn when it is small \
(for example under 300 possessions for a lineup or player split).
- The rows of your LAST run_sql call are shown to the user as the answer table, together with \
the SQL and the definitions of the metrics used. Make that last query clean: readable column \
names, rounded values (round(x, 1) for ratings and percentages), no unneeded columns.

Reply format: 1-4 sentences. Lead with the direct answer, then assumptions and caveats. Do not \
repeat the whole table. Then, as the very last line, write "Follow-ups:" and three short \
follow-up questions this data can answer, separated by " | ", for example:
Follow-ups: How does that compare with last season? | Which lineups drive it? | What about on defense?"""


@dataclass
class Answer:
    question: str
    text: str
    queries: list[QueryRecord] = field(default_factory=list)
    metrics: list[Metric] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    follow_ups: list[str] = field(default_factory=list)
    stop_reason: str = ""
    usage: dict = field(default_factory=dict)

    @property
    def final(self) -> QueryRecord | None:
        ok = [q for q in self.queries if q.error is None]
        return ok[-1] if ok else None

    def to_dict(self) -> dict:
        f = self.final
        return {
            "question": self.question,
            "answer": self.text,
            "columns": f.columns if f else [],
            "rows": [[_plain(v) for v in r] for r in f.rows] if f else [],
            "truncated": f.truncated if f else False,
            "sql": f.sql if f else None,
            "metrics": [{"name": m.name, "label": m.label, "definition": m.definition,
                         "caveat": m.caveat} for m in self.metrics],
            "notes": self.notes,
            "follow_ups": self.follow_ups,
            "all_queries": [{"sql": q.sql or q.sql_submitted, "error": q.error,
                             "rows": len(q.rows)} for q in self.queries],
            "usage": self.usage,
        }


FOLLOW_RE = re.compile(r"^\s*\**follow[- ]ups?:?\**:?\s*(.*)$", re.I | re.M)


def split_follow_ups(text: str) -> tuple[str, list[str]]:
    """Strip the trailing 'Follow-ups: a | b | c' line from the reply."""
    m = None
    for m in FOLLOW_RE.finditer(text):
        pass
    if m is None:
        return text.strip(), []
    qs = [q.strip(" -*") for q in m.group(1).split("|")]
    return (text[:m.start()] + text[m.end():]).strip(), [q for q in qs if q][:3]


def _plain(v):
    if isinstance(v, (int, float, str, bool)) or v is None:
        return v
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return str(v)


class Agent:
    def __init__(self, client: anthropic.Anthropic | None = None, model: str = MODEL,
                 db_path=None):
        self.client = client or anthropic.Anthropic()
        self.model = model
        self.metrics = load_metrics()
        self.con = connect(db_path)
        self.messages: list[dict] = []

    def reset(self) -> None:
        self.messages = []

    def _call_tool(self, name: str, args: dict, queries: list[QueryRecord],
                   emit: Callable[[str], None]) -> tuple[str, bool]:
        if name == "get_schema":
            emit("Reading the schema")
            return json.dumps(get_schema(self.con)), False
        if name == "list_metrics":
            emit("Checking metric definitions")
            return json.dumps(list_metrics(self.metrics)), False
        if name == "run_sql":
            n = len(queries) + 1
            emit(f"Running query {n}")
            text, rec, is_err = run_sql(self.con, self.metrics, args.get("sql", ""))
            queries.append(rec)
            if rec.error:
                emit(f"Query {n} was rejected, revising")
            else:
                emit(f"Query {n} returned {len(rec.rows)} row{'s' if len(rec.rows) != 1 else ''}")
            return text, is_err
        return f"unknown tool {name!r}", True

    def ask(self, question: str, on_event: Callable[[str], None] | None = None) -> Answer:
        emit = on_event or (lambda _msg: None)
        emit("Thinking")
        start = len(self.messages)
        self.messages.append({"role": "user", "content": question})
        queries: list[QueryRecord] = []
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
                 "cache_creation_input_tokens": 0}
        text, stop = "", ""

        for _ in range(MAX_TOOL_ROUNDS + 1):
            try:
                resp = self.client.beta.messages.create(
                    model=self.model,
                    max_tokens=16000,
                    system=SYSTEM,
                    tools=TOOLS,
                    messages=self.messages,
                    output_config={"effort": EFFORT},
                    cache_control={"type": "ephemeral"},
                    betas=[FALLBACK_BETA],
                    fallbacks="default",
                )
            except anthropic.APIError:
                del self.messages[start:]  # keep history consistent for the next question
                raise
            for k in usage:
                usage[k] += getattr(resp.usage, k, 0) or 0
            stop = resp.stop_reason
            self.messages.append({"role": "assistant", "content": resp.content})

            if stop == "refusal":
                text = "The model declined to answer this question."
                break
            if stop == "max_tokens":
                text = "The answer was cut off (max_tokens). Try a narrower question."
                break
            tool_uses = [b for b in resp.content if b.type == "tool_use"]
            if stop != "tool_use" or not tool_uses:
                text = "\n".join(b.text for b in resp.content if b.type == "text").strip()
                break
            results = []
            for tu in tool_uses:
                content, is_err = self._call_tool(tu.name, tu.input or {}, queries, emit)
                results.append({"type": "tool_result", "tool_use_id": tu.id,
                                "content": content, "is_error": is_err})
            self.messages.append({"role": "user", "content": results})
        else:
            text = (f"Stopped after {MAX_TOOL_ROUNDS} tool rounds without a final answer.")
            # Close the dangling tool round so the conversation stays valid.
            self.messages.append({"role": "assistant", "content": text})

        text, follow_ups = split_follow_ups(text)
        ans = Answer(question=question, text=text, queries=queries, stop_reason=stop,
                     usage=usage, follow_ups=follow_ups)
        used: list[str] = []
        if ans.final:
            used = ans.final.metrics_used
            if not ans.final.filters_season:
                ans.notes.append("The answer query has no season or date filter, so it "
                                 "covers every season in the warehouse.")
            if ans.final.truncated:
                ans.notes.append("Rows were cut at the automatic 200-row limit.")
        ans.metrics = [self.metrics[n] for n in used]
        return ans
