"""Run the eval set: ask the agent every case, grade it against the re-run reference query.

    uv run python -m evals.run                  # all cases (or: make evals)
    uv run python -m evals.run --only cur_best_ortg player_td_leader
    uv run python -m evals.run --workers 2

Each case gets a fresh Agent (no conversation carried over). Reference SQL may use metric
macros; it goes through the same guard as the agent's queries and is re-run now, so
current-season references match today's warehouse.

Writes evals/results/<timestamp>.json (every answer, SQL, grade, tokens, time) and prints a
summary. Costs one agent run per case.
"""
from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import yaml

from src.agent.agent import MODEL, Agent
from src.agent.guard import connect, execute, prepare
from src.metrics.registry import load_metrics

from .grade import grade_case

HERE = Path(__file__).parent
RESULTS = HERE / "results"


def reference(case: dict, metrics) -> tuple[list[str], list[list]] | None:
    if not case.get("reference_sql"):
        return None
    con = connect()
    try:
        r = execute(con, prepare(case["reference_sql"], metrics))
    finally:
        con.close()
    return r.columns, [list(row) for row in r.rows]


def run_case(case: dict, metrics) -> dict:
    t0 = time.time()
    out = {"id": case["id"], "category": case["tags"][0], "question": case["question"]}
    try:
        ref = reference(case, metrics)
        out["reference"] = ref and {"columns": ref[0], "rows": ref[1][:10]}
    except Exception as e:  # a broken reference is a broken case, not an agent failure
        out.update(passed=False, why=f"reference query failed: {e}", error="reference")
        return out
    agent = Agent()
    try:
        ans = agent.ask(case["question"])
        d = ans.to_dict()
        passed, why = grade_case(case, ref, d)
        out.update(
            passed=passed, why=why, answer=d["answer"], columns=d["columns"],
            rows=d["rows"][:10], sql=d["sql"], notes=d["notes"],
            queries=len(ans.queries), rejected=sum(q.error is not None for q in ans.queries),
            sources=d["sources"]["total"], stop_reason=ans.stop_reason, usage=ans.usage,
        )
    except Exception as e:
        out.update(passed=False, why=f"{type(e).__name__}: {e}", error="agent")
    finally:
        agent.con.close()
    out["seconds"] = round(time.time() - t0, 1)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", help="case ids to run")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()

    cases = yaml.safe_load((HERE / "cases.yaml").read_text())["cases"]
    if a.only:
        cases = [c for c in cases if c["id"] in set(a.only)]
    metrics = load_metrics()
    order = {c["id"]: i for i, c in enumerate(cases)}
    results = []
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(run_case, c, metrics): c for c in cases}
        for f in as_completed(futs):
            r = f.result()
            results.append(r)
            mark = "PASS" if r["passed"] else "FAIL"
            print(f"  {mark}  {r['id']:28} {r.get('seconds', 0):5.1f}s  {r['why'][:90]}", flush=True)
    results.sort(key=lambda r: order[r["id"]])

    n = len(results)
    ok = sum(r["passed"] for r in results)
    by_cat: dict[str, list[int]] = {}
    for r in results:
        by_cat.setdefault(r["category"], [0, 0])
        by_cat[r["category"]][0] += r["passed"]
        by_cat[r["category"]][1] += 1
    tokens = {k: sum(r.get("usage", {}).get(k, 0) for r in results)
              for k in ("input_tokens", "cache_read_input_tokens",
                        "cache_creation_input_tokens", "output_tokens")}
    summary = {
        "run_at": datetime.now().isoformat(timespec="seconds"), "model": MODEL,
        "passed": ok, "total": n, "pass_rate": round(100 * ok / n, 1) if n else 0,
        "by_category": {k: f"{v[0]}/{v[1]}" for k, v in by_cat.items()},
        "tokens": tokens,
        "median_seconds": sorted(r.get("seconds", 0) for r in results)[n // 2] if n else 0,
    }
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps({"summary": summary, "results": results}, indent=2,
                               ensure_ascii=False, default=str))
    print(f"\n{ok}/{n} passed ({summary['pass_rate']}%)")
    for k, v in summary["by_category"].items():
        print(f"  {k:24} {v}")
    print(f"tokens: {tokens}")
    print(f"results: {path}")


if __name__ == "__main__":
    main()
