"""Build the question pages (/q/<slug>) from pages.yaml.

    uv run python -m src.pages.build            (or: make pages)
    uv run python -m src.pages.build --strict   exit 1 if any page fails

Each page in pages.yaml is one question with a fixed query. This runs every query against the
warehouse through the agent's SQL guard (same allowlist, metric macros expanded from
metrics.yaml verbatim), fills the answer sentence from the result rows, and writes

    data/pages/<slug>.json   one page: question, answer, rows, SQL, metric definitions
    data/pages/index.json    every page (slug, question, answer, group) + all metric definitions

The API serves these files (src/api/server.py, /api/pages); the UI renders them. No Claude
calls. A page whose query fails or returns no rows is left out (and reported); the others
are still written. The directory is built aside and swapped in, so readers never see half
of it.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import string
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import yaml

from src.agent.guard import GuardError, connect, execute, prepare
from src.etl.load import CURRENT_SEASON, ROOT
from src.metrics.registry import Metric, load_metrics

PAGES_YAML = ROOT / "pages.yaml"
# NBA_PAGES_DIR: where the built pages live (the deployed API mounts them under /data).
PAGES_DIR = Path(os.environ.get("NBA_PAGES_DIR") or ROOT / "data" / "pages")
SEASON_TYPE = "Regular Season"
MAX_ROWS = 60
TIMEOUT_S = 120.0
REQUIRED = ("group", "question", "sql", "answer", "how")
OPTIONAL = ("lead", "answer_tied", "caveat", "columns", "ask", "for_each", "chart")


class PageError(ValueError):
    """A page definition or its result is unusable. The message names the page."""


@dataclass
class PageDef:
    slug: str
    group: str
    question: str
    sql: str
    answer: str
    how: str
    lead: str | None = None
    answer_tied: str | None = None
    caveat: str | None = None
    columns: dict[str, str] = field(default_factory=dict)
    ask: str | None = None
    chart: bool | list[str] = True  # False: table only; a list: the columns to chart
    team: str | None = None        # tricode on a for_each: team page
    team_name: str | None = None


def load_defs(path: Path = PAGES_YAML) -> tuple[dict[str, str], dict[str, dict]]:
    """(groups, raw page definitions by key), with the fields checked."""
    doc = yaml.safe_load(path.read_text())
    groups, pages = doc.get("groups") or {}, doc.get("pages") or {}
    for key, d in pages.items():
        missing = [f for f in REQUIRED if not d.get(f)]
        unknown = [f for f in d if f not in REQUIRED + OPTIONAL]
        if missing or unknown:
            raise PageError(f"{key}: missing {missing}, unknown {unknown}")
        if d["group"] not in groups:
            raise PageError(f"{key}: unknown group {d['group']!r}")
        if d.get("for_each") not in (None, "team"):
            raise PageError(f"{key}: for_each must be 'team'")
        if (d.get("for_each") == "team") != ("{team}" in key):
            raise PageError(f"{key}: a for_each: team page needs {{team}} in its key (only then)")
    return groups, pages


def expand(key: str, d: dict, teams: list[tuple[str, str]]) -> list[PageDef]:
    """One PageDef, or one per current team for a for_each: team page."""
    base = {k: d.get(k) for k in REQUIRED + OPTIONAL if k != "for_each"}
    base["columns"] = dict(d.get("columns") or {})
    base["chart"] = d.get("chart", True)
    if not isinstance(base["chart"], (bool, list)):
        raise PageError(f"{key}: chart must be false or a list of columns")
    if d.get("for_each") != "team":
        return [PageDef(slug=key, **base)]
    out = []
    for code, name in teams:
        p = PageDef(slug=key.replace("{team}", code.lower()), team=code, team_name=name, **base)
        p.question = p.question.replace("{team_name}", name)
        if p.ask:
            p.ask = p.ask.replace("{team_name}", name)
        out.append(p)
    return out


def _jsonable(v):
    if isinstance(v, float):
        return round(v, 4)
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return v


def long_date(d: dt.date) -> str:
    return f"{d:%B} {d.day}, {d.year}"


def join_names(names: list[str], most: int = 4) -> str:
    """'A', 'A and B', 'A, B and C'; past `most`: 'A, B, C and 5 others'."""
    names = [str(n) for n in names]
    if len(names) > most:
        return f"{', '.join(names[:most - 1])} and {len(names) - most + 1} others"
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def render_answer(p: PageDef, columns: list[str], rows: list[list], through: dt.date) -> str:
    """Fill the answer sentence from the rows (the tied version when row 1 is not alone)."""
    ns = [SimpleNamespace(**dict(zip(columns, r))) for r in rows]
    ctx = {"season": CURRENT_SEASON, "through": long_date(through), "n": len(rows),
           "team_name": p.team_name, "by": {str(r[0]): n for r, n in zip(rows, ns)}}
    ctx.update({f"r{i + 1}": n for i, n in enumerate(ns[:3])})
    template = p.answer
    if p.lead:
        if p.lead not in columns:
            raise PageError(f"{p.slug}: lead column {p.lead!r} is not in the result")
        j = columns.index(p.lead)
        leaders = [r[0] for r in rows if r[j] == rows[0][j]]
        # Without answer_tied (rounded rates, where a tie is a display accident) row 1 leads.
        if len(leaders) > 1 and p.answer_tied:
            template = p.answer_tied
            # team names read "the Atlanta Hawks" mid-sentence; player names stand alone
            the = "the " if columns[0] in ("team",) else ""
            ctx.update(leaders=join_names([the + str(x) for x in leaders]),
                       n_leaders=len(leaders))
    try:
        text = string.Formatter().vformat(template, (), ctx)
    except (KeyError, AttributeError, IndexError, ValueError, TypeError) as e:
        raise PageError(f"{p.slug}: answer template failed: {type(e).__name__}: {e}") from None
    text = " ".join(text.split())
    return text[0].upper() + text[1:]


def build_page(con, p: PageDef, metrics: dict[str, Metric], through: dt.date,
               built_at: str) -> dict:
    sql = p.sql.replace("$season", CURRENT_SEASON).replace("$team", p.team or "")
    try:
        prepared = prepare(sql, metrics, max_rows=MAX_ROWS)
        result = execute(con, prepared, timeout_s=TIMEOUT_S)
    except GuardError as e:
        raise PageError(f"{p.slug}: query rejected: {e}") from None
    rows = [[_jsonable(v) for v in r] for r in result.rows]
    if not rows:
        raise PageError(f"{p.slug}: the query returned no rows")
    chart_cols = p.chart if isinstance(p.chart, list) else []
    unknown = [c for c in [*p.columns, *chart_cols] if c not in result.columns]
    if unknown:
        raise PageError(f"{p.slug}: labels or chart name unknown columns {unknown}")
    return {
        "slug": p.slug,
        "group": p.group,
        "question": p.question,
        "answer": render_answer(p, result.columns, rows, through),
        "how": " ".join(p.how.split()),
        "caveat": " ".join(p.caveat.split()) if p.caveat else None,
        "season": CURRENT_SEASON,
        "season_type": SEASON_TYPE,
        "through": through.isoformat(),
        "built_at": built_at,
        "team": p.team,
        "columns": result.columns,
        "labels": [p.columns.get(c) or c.replace("_", " ") for c in result.columns],
        "rows": rows,
        "sql": prepared.sql,
        "metrics": [{"name": m, "label": metrics[m].label, "definition": metrics[m].definition,
                     "caveat": metrics[m].caveat} for m in prepared.metrics_used],
        "ask": p.ask,
        # the columns to chart (label first), or None for no chart
        "chart": (chart_cols or result.columns) if p.chart else None,
    }


def build_all(out_dir: Path = PAGES_DIR, con=None, only: list[str] | None = None
              ) -> tuple[list[dict], list[str]]:
    """Build every page into out_dir. Returns (pages written, error messages)."""
    groups, defs = load_defs()
    metrics = load_metrics()
    own = con is None
    con = con or connect()
    try:
        through = con.execute("SELECT max(game_date) FROM games WHERE season = ? AND "
                              "season_type = ?", [CURRENT_SEASON, SEASON_TYPE]).fetchone()[0]
        if through is None:
            raise PageError(f"no {CURRENT_SEASON} {SEASON_TYPE} games in the warehouse")
        teams = con.execute("SELECT team, full_name FROM teams WHERE is_current "
                            "ORDER BY team").fetchall()
        built_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
        pages, errors = [], []
        for key, d in defs.items():
            for p in expand(key, d, teams):
                if only and p.slug not in only:
                    continue
                try:
                    pages.append(build_page(con, p, metrics, through, built_at))
                except PageError as e:
                    errors.append(str(e))
    finally:
        if own:
            con.close()

    tmp = out_dir.with_name(out_dir.name + ".building")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for page in pages:
        (tmp / f"{page['slug']}.json").write_text(json.dumps(page, ensure_ascii=False))
    index = {
        "season": CURRENT_SEASON, "season_type": SEASON_TYPE, "through": through.isoformat(),
        "built_at": built_at,
        "groups": [{"key": k, "label": v} for k, v in groups.items()],
        "pages": [{k: page[k] for k in ("slug", "group", "question", "answer", "team")}
                  for page in pages],
        "metrics": [{"name": m.name, "label": m.label, "definition": m.definition,
                     "caveat": m.caveat} for m in metrics.values()],
    }
    (tmp / "index.json").write_text(json.dumps(index, ensure_ascii=False))
    old = out_dir.with_name(out_dir.name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    if out_dir.exists():
        out_dir.rename(old)
    tmp.rename(out_dir)
    shutil.rmtree(old, ignore_errors=True)
    return pages, errors


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--strict", action="store_true", help="exit 1 if any page fails")
    ap.add_argument("--show", action="store_true", help="print each page's answer sentence")
    args = ap.parse_args()
    pages, errors = build_all()
    print(f"pages: {len(pages)} written to {PAGES_DIR}")
    if args.show:
        for page in pages:
            print(f"  /q/{page['slug']}\n      {page['answer']}")
    for e in errors:
        print(f"  FAILED {e}", file=sys.stderr)
    if errors and (args.strict or not pages):
        sys.exit(1)


if __name__ == "__main__":
    main()
