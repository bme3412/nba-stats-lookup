"""Programmatic grader: compare the agent's final result table to the reference query.

grade_case(case, ref, answer) -> (passed: bool, explanation: str)
  ref     reference result as (columns, rows), or None for decline cases
  answer  dict in the Answer.to_dict() shape: answer (text), columns, rows
"""
from __future__ import annotations

import math
import re
from functools import lru_cache

ABS_TOL = 0.051
REL_TOL = 0.005


@lru_cache(maxsize=1)
def team_aliases() -> dict[str, str]:
    """lowercase full name / city / nickname / tricode -> tricode."""
    from nba_api.stats.static import teams

    out = {}
    for t in teams.get_teams():
        ab = t["abbreviation"]
        for k in (ab, t["full_name"], t["nickname"], t["city"],
                  f"{t['city']} {t['nickname']}"):
            out[k.lower()] = ab
    # Cities shared by two teams are ambiguous; keep only full names for them.
    for city in ("los angeles", "new york"):
        out.pop(city, None)
    out.update({"la clippers": "LAC", "brooklyn": "BKN", "okc": "OKC", "sixers": "PHI",
                "76ers": "PHI", "cavs": "CLE", "mavs": "DAL", "wolves": "MIN"})
    return out


def norm_text(v) -> str:
    s = str(v).strip().lower()
    return team_aliases().get(s, s).lower()


def is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and not (
        isinstance(v, float) and math.isnan(v))


def num_eq(a, b) -> bool:
    """b is the reference. Accept rounding, and percent-vs-fraction."""
    for cand in (a, a * 100, a / 100):
        if abs(cand - b) <= max(ABS_TOL, REL_TOL * abs(b)):
            return True
    return False


def cell_eq(a, b) -> bool:
    if is_num(b):
        if is_num(a):
            return num_eq(float(a), float(b))
        try:
            return num_eq(float(str(a).replace("%", "").replace("+", "")), float(b))
        except ValueError:
            return False
    return norm_text(a) == norm_text(b)


def _match_columns(ref_cols, ref_rows, ag_cols, ag_rows, want, ordered):
    """For each wanted reference column, find an agent column whose values match."""
    n = len(ref_rows)
    if ordered:
        if len(ag_rows) < n:
            return None, f"agent returned {len(ag_rows)} rows, expected at least {n}"
        pairs = _pair_ordered(ref_rows, ag_rows[:n], ref_cols.index(want[-1]))
        if pairs is None:
            return None, "rows are not in the reference order"
    else:
        key = ref_cols.index(want[0])
        # find the agent column that holds the reference keys
        best = None
        for j in range(len(ag_cols)):
            idx = {norm_text(r[j]): r for r in ag_rows}
            if all(norm_text(rr[key]) in idx for rr in ref_rows):
                best = j
                break
        if best is None:
            return None, f"no agent column contains all reference keys ({want[0]})"
        idx = {norm_text(r[best]): r for r in ag_rows}
        pairs = [(rr, idx[norm_text(rr[key])]) for rr in ref_rows]

    mapping = {}
    for c in want:
        i = ref_cols.index(c)
        hit = next((j for j in range(len(ag_cols))
                    if all(cell_eq(ar[j], rr[i]) for rr, ar in pairs)), None)
        if hit is None:
            expected = [rr[i] for rr, _ in pairs]
            return None, f"no agent column matches reference {c!r} = {expected[:5]}"
        mapping[c] = ag_cols[hit]
    return mapping, "ok"


def _pair_ordered(ref_rows, ag_rows, sort_i):
    """Pair rows in order, but let rows whose sort values tie (within tolerance) swap.

    Reference rows are split into tie groups on the sort column (the last checked column).
    Within a group, each reference row is paired with whichever agent row in that block of
    positions matches it on every cell that can be compared, so a coin-flip order between
    106.987 and 106.988 doesn't fail the case.
    """
    groups, start = [], 0
    for i in range(1, len(ref_rows) + 1):
        if i == len(ref_rows) or not (is_num(ref_rows[i][sort_i]) and is_num(ref_rows[start][sort_i])
                                      and num_eq(float(ref_rows[i][sort_i]),
                                                 float(ref_rows[start][sort_i]))):
            groups.append((start, i))
            start = i
    pairs = []
    for a, b in groups:
        block = list(ag_rows[a:b])
        for rr in ref_rows[a:b]:
            hit = next((ar for ar in block
                        if any(cell_eq(v, rr[0]) for v in ar)), None)
            if hit is None:
                return None
            block.remove(hit)
            pairs.append((rr, hit))
    return pairs


def mentions(text: str, value) -> bool:
    """The answer text names this value: any alias of a team, or the text itself."""
    target = norm_text(value)
    names = {k for k, v in team_aliases().items() if v.lower() == target} | {str(value).lower()}
    return any(re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", text, re.I) for n in names)


NUM_RE = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?")


def grade_case(case: dict, ref, answer: dict) -> tuple[bool, str]:
    chk = case["check"]
    text = answer.get("answer") or ""
    ag_cols, ag_rows = answer.get("columns") or [], answer.get("rows") or []

    if chk["type"] == "decline":
        declined = re.search(chk["pattern"], text, re.I) is not None
        return declined, ("answer says the data can't answer this" if declined
                          else "answer does not say the question can't be answered")

    ref_cols, ref_rows = ref
    if not ref_rows:
        return False, "reference query returned no rows (fix the case)"

    if chk["type"] == "value":
        # every reference row (usually one) must be found: values in the table or the text
        cells = [v for r in ag_rows for v in r]
        text_nums = [float(x.replace(",", "")) for x in NUM_RE.findall(text)]
        misses = []
        for rr in ref_rows[:10]:
            for c in chk["columns"]:
                b = rr[ref_cols.index(c)]
                if any(cell_eq(a, b) for a in cells):
                    continue
                if is_num(b) and any(num_eq(x, float(b)) for x in text_nums):
                    continue
                if not is_num(b) and mentions(text, b):
                    continue
                misses.append(f"{c}={b}")
        return (not misses), ("all values found" if not misses
                              else "missing " + ", ".join(misses))

    if chk["type"] == "rows":
        if not ag_rows:
            return False, "agent returned no rows"
        mapping, why = _match_columns(ref_cols, ref_rows, ag_cols, ag_rows,
                                      chk["columns"], chk.get("ordered", True))
        return mapping is not None, (f"matched {mapping}" if mapping else why)

    raise ValueError(f"unknown check type {chk['type']}")
