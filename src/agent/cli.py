"""Ask the NBA stats agent from the terminal.

    uv run python -m src.agent.cli "Which teams allow the most second-chance threes?"
    uv run python -m src.agent.cli -i            # interactive; follow-ups keep context
    uv run python -m src.agent.cli --json "..."  # machine-readable answer
"""
from __future__ import annotations

import argparse
import json
import sys

import anthropic

from .agent import Agent, Answer

DIM, BOLD, RESET = "\033[2m", "\033[1m", "\033[0m"


def fmt(v) -> str:
    if isinstance(v, float):
        s = f"{v:.1f}" if abs(v) >= 100 else f"{v:.3f}".rstrip("0")
        return s + "0" if s.endswith(".") else s
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(map(str, v)) + "]"
    return "" if v is None else str(v)


def table(cols: list[str], rows: list[tuple], max_rows: int = 40) -> str:
    body = [[fmt(v) for v in r] for r in rows[:max_rows]]
    widths = [max(len(c), *(len(r[i]) for r in body)) if body else len(c)
              for i, c in enumerate(cols)]
    num = [all(isinstance(r[i], (int, float)) for r in rows[:max_rows] if r[i] is not None)
           for i in range(len(cols))]
    line = lambda vals: "  ".join(v.rjust(w) if n else v.ljust(w)
                                  for v, w, n in zip(vals, widths, num))
    out = [line(cols), line(["-" * w for w in widths])] + [line(r) for r in body]
    if len(rows) > max_rows:
        out.append(f"... {len(rows) - max_rows} more rows (use --json for all)")
    return "\n".join(out)


def render(ans: Answer, show_all: bool = False) -> str:
    out = [ans.text, ""]
    f = ans.final
    if f and f.rows:
        out += [table(f.columns, f.rows), ""]
    for n in ans.notes:
        out.append(f"Note: {n}")
    if ans.metrics:
        out.append(f"{BOLD}Metrics{RESET}")
        for m in ans.metrics:
            out.append(f"  {m.label} ({m.name}): {m.definition}")
            out.append(f"{DIM}    Caveat: {m.caveat}{RESET}")
        out.append("")
    qs = ans.queries if show_all else ([f] if f else [])
    for q in qs:
        out.append(f"{BOLD}SQL{RESET}" + (f" (error: {q.error})" if q.error else ""))
        out.append(DIM + (q.sql or q.sql_submitted) + RESET)
    if ans.sources:
        page = "play-by-play" if ans.sources_kind == "play_by_play" else "box scores"
        out.append(f"{BOLD}Sources{RESET} ({ans.sources_total} game"
                   f"{'s' if ans.sources_total != 1 else ''}, NBA.com {page})")
        for g in ans.sources:
            out.append(f"  {g['date']}  {g['away_team']} {g['away_pts']} @ {g['home_team']} "
                       f"{g['home_pts']}  {DIM}{g['url']}{RESET}")
        if ans.sources_total > len(ans.sources):
            out.append(f"{DIM}  … and {ans.sources_total - len(ans.sources)} more{RESET}")
    u = ans.usage
    out.append(f"{DIM}{len(ans.queries)} queries; tokens in {u.get('input_tokens', 0)} "
               f"(+{u.get('cache_read_input_tokens', 0)} cached), out "
               f"{u.get('output_tokens', 0)}{RESET}")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description="NBA stats agent")
    ap.add_argument("question", nargs="*")
    ap.add_argument("-i", "--interactive", action="store_true")
    ap.add_argument("--json", action="store_true", help="print the answer as JSON")
    ap.add_argument("--all-queries", action="store_true", help="show every query run")
    a = ap.parse_args()

    agent = Agent()

    def one(q: str) -> None:
        try:
            ans = agent.ask(q)
        except anthropic.APIError as e:
            print(f"API error: {e}", file=sys.stderr)
            return
        if a.json:
            print(json.dumps(ans.to_dict(), indent=2, default=str))
        else:
            print(render(ans, a.all_queries))

    if a.question:
        one(" ".join(a.question))
    if a.interactive or not a.question:
        print(f"{DIM}Ask about NBA stats. 'new' starts a fresh conversation, Ctrl-D quits.{RESET}")
        while True:
            try:
                q = input("\n> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if q in ("new", "reset"):
                agent.reset()
                continue
            if q:
                one(q)


if __name__ == "__main__":
    main()
