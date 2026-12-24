"""NBA stats agent: Claude + three local tools (get_schema, list_metrics, run_sql).

    from src.agent.agent import Agent
    a = Agent()
    ans = a.ask("Who led the league in second-chance threes per game?")
    ans.text, ans.final, ans.metrics, ans.notes

Follow-ups reuse the same Agent: a.ask("and on defense?") continues the conversation.
"""
from __future__ import annotations

import json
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
MAX_SOURCES = 25
FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM = f"""You answer NBA questions by querying a local DuckDB warehouse of possession-level \
play-by-play plus official team and player box scores (1996-97, the start of NBA \
play-by-play, through {CURRENT_SEASON}; regular season and playoffs).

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
- Players: box-score stats (points, rebounds, assists, threes, triple-doubles, minutes) come \
from player_box, one row per player per game. On-court team numbers (a team's offensive rating \
with a player on the floor) come from team_possessions with list_contains(lineup, player_id); \
take ids from players or player_box. Match names with ILIKE and strip_accents (Jokić is stored \
with the accent). For "per game" player numbers, average over the player's games and show \
games played; for leaders, say how many games the leader has played.
- Awards (MVP, All-NBA, All-Defensive, All-Rookie, All-Star, champions, players of the week/month) come from awards, 1996-97 on; match award names exactly from award_names in get_schema, and use all_team_number for First/Second/Third Team. Ages, height and draft position come from players. Award vote shares and anything before 1996-97 are not available: say so instead of guessing.
- Shot locations: when the question is about where shots come from or shooting by location or \
zone, also run a query with purpose 'shot_chart' returning one row per shot: x_legacy AS x, \
y_legacy AS y, made, and, when comparing players or teams, a series column (their names, up to \
3). It is drawn as a half-court shot chart with zone totals; you get the zone summary back to \
write from. Keep your answer table to the numbers the chart does not show.
- Plays: who took a shot, who assisted it, who grabbed the offensive rebound before it, shot \
location and putbacks come from shots (one row per field-goal attempt). For "off an offensive \
rebound" use shots_since_oreb = 0 (the first shot after the rebound) and say so.
- Teams across eras: team is the tricode a team played under (SEA, VAN, NJN, CHH, NOH, NOK \
before relocations or renames). teams.franchise maps every tricode to today's franchise \
(SEA -> OKC), so "the Thunder franchise since 1996" means team IN (SELECT team FROM teams \
WHERE franchise = 'OKC'); "the Thunder" alone means team = 'OKC' (2008-09 on). Say which you \
used when it matters.
- Older seasons (before 2020-21) come from an older feed: shots there have no \
second_chance / fastbreak / from_turnover / in_paint tags (NULL). When comparing eras, mention \
rule changes that matter (the 3-point line was shorter in 1994-95 to 1996-97).
- Tags: a question may end with "[Tagged by the user, exact ids: ...]". @Name is a team (exact \
tricode) and #Name is a player (exact player_id): filter on them directly instead of matching \
names.
- Rank questions: ORDER BY the metric and LIMIT to a sensible number. Include \
sample_possessions or games so the reader can judge sample size, and warn when it is small \
(for example under 300 possessions for a lineup or player split).
- The rows of your LAST run_sql call with purpose 'answer' are shown to the user as the answer \
table, together with the SQL and the definitions of the metrics used. Make that query clean: \
readable column names, rounded values (round(x, 1) for ratings and percentages), no unneeded \
columns.
- Sources: when the answer rests on specific games, at most about {MAX_SOURCES} (a player's \
triple-doubles, one game, a record night, a team's last few games), also run a query with \
purpose 'sources' that returns one row per game with its game_id (date and opponent help you, \
too). Those games are cited with links to their NBA.com box scores. Skip it for season-wide \
numbers built from hundreds of games. If the answer table itself lists games with game_id, \
they are cited without a separate query.

Reply format: 1-4 sentences. Lead with the direct answer, then assumptions and caveats. Do not \
repeat the whole table."""


@dataclass
class Answer:
    question: str
    text: str
    queries: list[QueryRecord] = field(default_factory=list)
    metrics: list[Metric] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    stop_reason: str = ""
    usage: dict = field(default_factory=dict)
    sources: list[dict] = field(default_factory=list)  # first MAX_SOURCES cited games
    sources_total: int = 0                             # all distinct games cited
    sources_kind: str = "box_score"                    # or "play_by_play"

    @property
    def final(self) -> QueryRecord | None:
        ok = [q for q in self.queries if q.error is None and q.purpose == "answer"]
        return ok[-1] if ok else None

    def cited_game_ids(self) -> list[str]:
        """Distinct game_ids, in order, from every successful query's game_id column."""
        seen: dict[str, None] = {}
        for q in self.queries:
            if q.error is not None:
                continue
            idx = [j for j, c in enumerate(q.columns) if c.lower() == "game_id"]
            for r in q.rows:
                for j in idx:
                    if isinstance(r[j], str) and len(r[j]) == 10 and r[j].isdigit():
                        seen.setdefault(r[j], None)
        return list(seen)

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
            "sources": {"kind": self.sources_kind, "total": self.sources_total,
                        "games": self.sources},
            "shot_chart": next((q.chart for q in reversed(self.queries)
                                if q.error is None and q.purpose == "shot_chart"), None),
            "all_queries": [{"sql": q.sql or q.sql_submitted, "error": q.error,
                             "rows": len(q.rows), "purpose": q.purpose} for q in self.queries],
            "usage": self.usage,
        }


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
            purpose = args.get("purpose", "answer")
            emit(f"Listing source games (query {n})" if purpose == "sources"
                 else f"Drawing the shot chart (query {n})" if purpose == "shot_chart"
                 else f"Running query {n}")
            text, rec, is_err = run_sql(self.con, self.metrics, args.get("sql", ""), purpose)
            queries.append(rec)
            if rec.error:
                emit(f"Query {n} was rejected, revising")
            else:
                emit(f"Query {n} returned {len(rec.rows)} row{'s' if len(rec.rows) != 1 else ''}")
            return text, is_err
        return f"unknown tool {name!r}", True

    def ask(self, question: str, on_event: Callable[[str], None] | None = None,
            mentions: list[dict] | None = None) -> Answer:
        """mentions: teams (@) and players (#) the user tagged ({kind, id, name}); passed to
        the model as exact ids so it does not have to resolve names."""
        emit = on_event or (lambda _msg: None)
        emit("Thinking")
        start = len(self.messages)
        content = question
        if mentions:
            tags = "; ".join(
                f"@{m['name']} = team '{m['id']}'" if m["kind"] == "team"
                else f"#{m['name']} = player_id {int(m['id'])}" for m in mentions)
            content = f"{question}\n\n[Tagged by the user, exact ids: {tags}]"
        self.messages.append({"role": "user", "content": content})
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

        ans = Answer(question=question, text=text.strip(), queries=queries, stop_reason=stop,
                     usage=usage)
        used: list[str] = []
        if ans.final:
            used = ans.final.metrics_used
            if not ans.final.filters_season:
                ans.notes.append("The answer query has no season or date filter, so it "
                                 "covers every season in the warehouse.")
            if ans.final.truncated:
                ans.notes.append("Rows were cut at the automatic 200-row limit.")
        ans.metrics = [self.metrics[n] for n in used]
        self._attach_sources(ans)
        return ans

    def _attach_sources(self, ans: Answer) -> None:
        """Cite the games the answer's queries returned, with NBA.com links.

        Possession-based numbers (offensive rating, pace, ...) are not on a box score, so their
        games link to the play-by-play page; box-score numbers link to the box score.
        """
        ids = ans.cited_game_ids()
        ans.sources_total = len(ids)
        f = ans.final
        pbp = bool(f and set(f.tables) & {"possessions", "team_possessions"})
        ans.sources_kind = "play_by_play" if pbp else "box_score"
        if not ids:
            return
        keep = ids[:MAX_SOURCES]
        rows = self.con.execute(
            """SELECT game_id, game_date::VARCHAR, season, season_type, home_team, away_team,
                      home_pts, away_pts
               FROM games WHERE list_contains(?, game_id)""", [keep]).fetchall()
        by_id = {r[0]: r for r in rows}
        page = "play-by-play" if pbp else "box-score"
        for gid in keep:
            r = by_id.get(gid)
            if r is None:
                continue
            ans.sources.append({
                "game_id": gid, "date": r[1], "season": r[2], "season_type": r[3],
                "home_team": r[4], "away_team": r[5], "home_pts": r[6], "away_pts": r[7],
                "url": f"https://www.nba.com/game/{gid}/{page}",
            })
