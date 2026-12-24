"""SQL guardrails for the agent's run_sql tool.

Every query goes through `prepare()` then `execute()`:
  1. Metric macros are expanded from metrics.yaml: {{name}}, {{name:opponent}},
     {{name:per_game|per_100_possessions|total}}, {{name:opponent:per_game}}.
  2. sqlglot checks: one statement, a query (SELECT/UNION/WITH...), no DDL/DML/PRAGMA/
     ATTACH/COPY/SET anywhere, only allowlisted tables (CTE names allowed), no table
     functions (read_csv, read_parquet, ...) and no quoted file paths.
  3. A LIMIT is added (or capped) at MAX_ROWS.
  4. Execution on a read-only DuckDB connection with external access disabled and the
     configuration locked, interrupted after TIMEOUT_S seconds.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field

import duckdb
import sqlglot
from sqlglot import exp

from src.etl.load import DB_PATH
from src.metrics.registry import Metric, load_metrics

ALLOWED_TABLES = {"possessions", "team_possessions", "games", "teams", "players", "team_box",
                  "player_box", "shots", "awards"}
MAX_ROWS = 200
TIMEOUT_S = 20.0

FORBIDDEN_NODES = tuple(getattr(exp, n) for n in (
    "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "Command", "Pragma",
    "Attach", "Detach", "Copy", "Set", "Use", "Transaction", "Commit", "Rollback", "Describe",
    "Summarize", "Grant", "LoadData", "Kill",
) if hasattr(exp, n))

MACRO_RE = re.compile(r"\{\{\s*([a-z0-9_]+)((?:\s*:\s*[a-z0-9_]+)*)\s*\}\}")


class GuardError(ValueError):
    """The query was rejected before running. The message is shown to the model."""


@dataclass
class Prepared:
    sql: str                      # what actually runs (macros expanded, LIMIT applied)
    metrics_used: list[str] = field(default_factory=list)
    limit_applied: int | None = None
    filters_season: bool = False  # WHERE mentions season / game_date / game_id
    tables: list[str] = field(default_factory=list)  # allowlisted tables read (no CTE names)


def expand_macros(sql: str, metrics: dict[str, Metric]) -> tuple[str, list[str]]:
    used: list[str] = []

    def sub(m: re.Match) -> str:
        name = m.group(1)
        opts = [o.strip() for o in m.group(2).split(":") if o.strip()]
        if name not in metrics:
            raise GuardError(f"unknown metric {{{{{name}}}}}. Call list_metrics for the "
                             f"available names.")
        perspective, normalize = "team", None
        for o in opts:
            if o == "opponent":
                perspective = "opponent"
            elif o in ("per_game", "per_100_possessions", "total"):
                normalize = o
            else:
                raise GuardError(f"unknown macro option {o!r} in {m.group(0)}; use "
                                 f"opponent, per_game, per_100_possessions or total")
        metric = metrics[name]
        if perspective == "opponent" and metric.source != "team_possessions":
            raise GuardError(f"{name} comes from {metric.source} and has no :opponent version; "
                             f"filter {metric.source} by opponent instead")
        if normalize and metric.normalize_by == "none" and normalize != "total":
            raise GuardError(f"{name} is already a rate; it can't be normalized {normalize}")
        if name not in used:
            used.append(name)
        return f"({metric.normalized_expr(perspective, normalize)})"

    return MACRO_RE.sub(sub, sql), used


def prepare(sql: str, metrics: dict[str, Metric] | None = None,
            max_rows: int = MAX_ROWS) -> Prepared:
    metrics = metrics or load_metrics()
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        raise GuardError("empty query")
    expanded, used = expand_macros(sql, metrics)
    if "{{" in expanded or "}}" in expanded:
        raise GuardError("malformed metric macro; use {{metric_name}} or "
                         "{{metric_name:opponent:per_game}}")

    try:
        statements = sqlglot.parse(expanded, read="duckdb")
    except sqlglot.errors.ParseError as e:
        raise GuardError(f"SQL does not parse: {e}") from None
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise GuardError("exactly one statement is allowed")
    tree = statements[0]
    if not isinstance(tree, exp.Query):
        raise GuardError(f"only SELECT queries are allowed (got {type(tree).__name__})")
    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise GuardError(f"{type(node).__name__} is not allowed")

    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    tables: set[str] = set()
    for t in tree.find_all(exp.Table):
        if not isinstance(t.this, exp.Identifier):
            raise GuardError("table functions (read_csv, read_parquet, ...) are not allowed; "
                             f"query the tables: {sorted(ALLOWED_TABLES)}")
        name = t.name.lower()
        if t.args.get("db") or t.args.get("catalog"):
            raise GuardError(f"qualified table names are not allowed ({t.sql()})")
        if name not in ALLOWED_TABLES and name not in cte_names:
            raise GuardError(f"table {t.name!r} is not allowed; use one of "
                             f"{sorted(ALLOWED_TABLES)}")
        if name in ALLOWED_TABLES:
            tables.add(name)

    # LIMIT: add one, or cap an existing one.
    limit_applied = None
    existing = tree.args.get("limit")
    n = None
    if existing is not None:
        lit = existing.expression if isinstance(existing, exp.Limit) else None
        n = int(lit.name) if isinstance(lit, exp.Literal) and lit.is_int else None
    if n is None or n > max_rows:
        tree = tree.limit(max_rows, copy=False) if existing is None else _replace_limit(tree, max_rows)
        limit_applied = max_rows

    where_cols = {c.name.lower() for w in tree.find_all(exp.Where) for c in w.find_all(exp.Column)}
    return Prepared(sql=tree.sql(dialect="duckdb", pretty=True), metrics_used=used,
                    limit_applied=limit_applied,
                    filters_season=bool(where_cols & {"season", "game_date", "game_id"}),
                    tables=sorted(tables))


def _replace_limit(tree: exp.Query, n: int) -> exp.Query:
    tree.set("limit", exp.Limit(expression=exp.Literal.number(n)))
    return tree


# ---------------------------------------------------------------- execution

def connect(path=None) -> duckdb.DuckDBPyConnection:
    """Read-only, no file/network access from SQL, settings locked.

    Settings go in the connect config, not SET afterwards: connections to one file in a
    process share a database instance, so a later SET would hit the earlier lock (the API
    holds one connection per session). The progress bar is already off in Python.
    """
    return duckdb.connect(str(path or DB_PATH), read_only=True,
                          config={"enable_external_access": False, "lock_configuration": True})


@dataclass
class Result:
    columns: list[str]
    rows: list[tuple]
    truncated: bool
    elapsed_s: float


def execute(con: duckdb.DuckDBPyConnection, prepared: Prepared,
            timeout_s: float = TIMEOUT_S) -> Result:
    timer = threading.Timer(timeout_s, con.interrupt)
    t0 = time.time()
    timer.start()
    try:
        cur = con.execute(prepared.sql)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
    except duckdb.InterruptException:
        raise GuardError(f"query timed out after {timeout_s:.0f}s; aggregate more or "
                         f"filter to fewer seasons") from None
    finally:
        timer.cancel()
    truncated = prepared.limit_applied is not None and len(rows) >= prepared.limit_applied
    return Result(columns=cols, rows=rows, truncated=truncated, elapsed_s=time.time() - t0)
