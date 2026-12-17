"""Translate nba_data `nbastatsv3` play-by-play (stats.nba.com PlayByPlayV3, 1996-97 on) into
the cdn.nba.com action format that parse_possessions.parse_game reads.

What differs, and what this does about it:
  * order: actionNumber is not chronological in old seasons; actionId (file order) is.
    Rows are sorted by actionId and given orderNumber = actionId.
  * shots are 'Made Shot' / 'Missed Shot'; a three is marked only by "3PT" in the
    description -> actionType '2pt' / '3pt', shotResult Made / Missed.
  * free throws have no shotResult: made unless the description starts with "MISS". The FT
    kind (Technical, Flagrant 1 of 2, Clear Path) is in subType, so it is appended to the
    description, where the parser's technical / keep-the-ball rules look.
  * substitutions are one row ("SUB: Kukoc FOR Longley") carrying only the outgoing
    player's id -> an 'out' and an 'in' action; the incoming player is found by last name
    on that team's roster for the game (playerName = last name in this feed).
  * team rows (team rebounds, team turnovers, team violations) carry the team id in
    personId and no tricode -> teamTricode from the game's team ids, personId None.
  * steals and blocks are separate rows with no actionType -> 'steal' / 'block'; a block is
    also attached to the missed shot it follows (blockPersonId).
  * jump balls carry the first jumper's team, not the winner's: "Tip to Harper" is resolved
    to Harper's team; unresolved jump balls get no team (the parser then waits for the
    next live action).
  * assists are only in the description "(Longley 1 AST)" -> assistPersonId by last name.
  * no qualifiers (2ndchance, fastbreak, ...) and no shot area: left empty, `_source` = 'v3'
    so the shots table can store NULL instead of False for the tags.
  * rebounds are labelled 'Unknown'. Player rebounds carry running counts "(Off:1 Def:0)":
    the adapter labels a rebound offensive when that player's Off count goes up, so the raw
    feed's OREB (used by validation to tell source errors from parser bugs) is available.
    The parser still decides offense/defense from who has the ball, as it always has.
  * shot zone and coordinates come from nba_data shotdetail when given (shots argument),
    joined on (game_id, actionNumber = GAME_EVENT_ID): 'area' = SHOT_ZONE_BASIC, so corner
    threes use the official zone, as in the cdn feed.
"""
from __future__ import annotations

import re
import unicodedata

import pandas as pd

from .parse_possessions import norm_team

SUB_RE = re.compile(r"SUB:\s*(.+?)\s+FOR\s+(.+?)\s*$")
TIP_RE = re.compile(r"Tip to\s+(.+?)\s*$")
AST_RE = re.compile(r"\(([^()]+?)\s+\d+\s+AST\)")
REB_RE = re.compile(r"Off:\s*(\d+)\s+Def:\s*(\d+)")


def _clean(v):
    if v is None or (isinstance(v, float) and v != v):
        return None
    return v


# Players whose name in old descriptions differs from today's official name (box rosters use
# the current one). Keys: name as written, normalized; values: today's full name, normalized.
RENAMED = {
    "kanter": "enesfreedom",        # Enes Kanter -> Enes Freedom (2021)
    "pendergraph": "jeffayres",     # Jeff Pendergraph -> Jeff Ayres (2013)
    "mcclellan": "sheldonmac",      # Sheldon McClellan -> Sheldon Mac
    "artest": "mettaworldpeace",    # Ron Artest -> Metta World Peace (2011)
    # stats.nba.com game logs list some family-name-first players as "X X":
    "seungjin": "haha",             # Ha Seung-Jin, box name "Ha Ha"
    "yue": "sunsun",                # Sun Yue, box name "Sun Sun"
}

SUFFIX_RE = re.compile(r"[\s,]+(jr|sr|ii|iii|iv|v)\.?\s*$", re.I)
PREFIX_RE = re.compile(r"^\s*([A-Za-z]{1,4})\.\s*(.+)$")  # "H. Williams", "Jay. Williams"


def _last(name: str | None) -> str:
    """Comparable name key: suffix dropped (Jemison III = Jemison), accents stripped
    (Diabaté = Diabate), letters only, lowercase."""
    s = SUFFIX_RE.sub("", name or "")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z]", "", s.lower())


def _suffix(name: str) -> str:
    m = SUFFIX_RE.search(name or "")
    return m.group(1).lower() if m else ""


def _from_box(box_roster: dict, teams: list[str], name: str, exclude: int | None) -> int | None:
    """Resolve a written name against the official box roster for the game.

    Tries, in order, and returns the first unique match:
      1. a renamed player (RENAMED)
      2. full name ends with the written last name; a written prefix ("H.", "Jay.", or a
         first name without a period: "Marc Morris") must start the first name
      3. any single part of the full name equals the written name (family-name-first:
         Sun Yue written "Yue", Ha Seung-Jin written "Seung-Jin")
    Ties on the same last name are broken only by a suffix that is written: "Williams III"
    -> the player whose name ends in III. A bare "Williams" next to a "Williams III" stays
    unresolved: suffixes are added over time (Marcus Morris became "Sr." in 2019, so a bare
    "Morris" on the 2014 Suns is either twin), and a wrong player is worse than none.
    """
    roster = [(pid, full) for t in teams for pid, full in box_roster.get(t, [])
              if pid != exclude]
    if not roster:
        return None
    key = _last(name)
    suffix = _suffix(name)
    m = PREFIX_RE.match(name)
    if m:
        prefix, last = m.group(1).lower(), _last(m.group(2))
    else:
        parts = SUFFIX_RE.sub("", name).split()
        prefix, last = (None, key) if len(parts) < 2 else (_last(parts[0]), _last(" ".join(parts[1:])))

    def pick(c: list[tuple[int, str]]) -> int | None:
        if len(c) > 1 and suffix:  # same last name: a written suffix decides
            c = [x for x in c if _suffix(x[1]) == suffix] or c
        return c[0][0] if len({p for p, _ in c}) == 1 else None

    if key in RENAMED:
        hit = pick([x for x in roster if _last(x[1]) == RENAMED[key]])
        if hit:
            return hit
    first = lambda full: _last(full.split()[0]) if full.split() else ""
    c = [x for x in roster if _last(x[1]).endswith(last)
         and (prefix is None or first(x[1]).startswith(prefix))]
    if not c and prefix is not None:  # "Marc Morris" could also be a two-word last name
        c = [x for x in roster if _last(x[1]).endswith(key)]
    hit = pick(c)
    if hit:
        return hit
    parts_match = [x for x in roster
                   if key and key in {_last(p) for p in SUFFIX_RE.sub("", x[1]).split()}]
    return pick(parts_match)


def adapt_game(rows: list[dict],
               box_roster: dict[str, list[tuple[int, str]]] | None = None,
               shots: dict[int, tuple] | None = None) -> tuple[list[dict], dict]:
    """One game's v3 rows -> (cdn-style actions, stats about what had to be resolved).

    box_roster: {team: [(player_id, full name)]} from the official player box for this game,
    used when a name in a description (sub, tip, assist) is not unique in the feed itself.
    shots: {actionNumber: (zone, loc_x, loc_y, distance)} from shotdetail for this game.
    """
    rows = sorted(rows, key=lambda r: r["actionId"])
    stats = {"sub_unresolved": 0, "tip_unresolved": 0, "ast_unresolved": 0,
             "shots": 0, "shots_with_zone": 0}

    # team ids -> tricode, and each team's roster by last name, from rows with both
    team_of_id: dict[int, str] = {}
    roster: dict[str, dict[str, set[int]]] = {}
    person_team: dict[int, str] = {}
    for r in rows:
        tri = _clean(r.get("teamTricode"))
        if tri is None:
            continue
        tri = norm_team(tri)
        tid = _clean(r.get("teamId"))
        if tid:
            team_of_id[int(tid)] = tri
        pid = _clean(r.get("personId"))
        if pid and int(pid) > 0 and not str(int(pid)).startswith("161061"):
            person_team[int(pid)] = tri
            nm = _last(_clean(r.get("playerName")))
            if nm:
                roster.setdefault(tri, {}).setdefault(nm, set()).add(int(pid))
            ni = _last(_clean(r.get("playerNameI")))  # "H. Williams" -> "hwilliams"
            if ni:
                roster.setdefault(tri, {}).setdefault(ni, set()).add(int(pid))
        # incoming substitutes may never appear elsewhere with their id; the description
        # is all there is (resolved below).

    def by_name(team: str | None, name: str, exclude: int | None = None) -> int | None:
        """A player id for a name as written in a description ("Kukoc", "H. Williams")."""
        teams = [team] if team else list(roster)
        key = _last(name)
        hits: set[int] = set()
        for t in teams:
            hits |= roster.get(t, {}).get(key, set())
        hits.discard(exclude)
        if len(hits) == 1:
            return next(iter(hits))
        return _from_box(box_roster or {}, teams, name, exclude)

    out: list[dict] = []
    for r in rows:
        at = (_clean(r.get("actionType")) or "").strip()
        st = (_clean(r.get("subType")) or "").strip()
        desc = (_clean(r.get("description")) or "").strip()
        pid = _clean(r.get("personId"))
        pid = int(pid) if pid is not None else None
        tri = _clean(r.get("teamTricode"))
        tri = norm_team(tri) if tri else None
        if pid and str(pid).startswith("161061"):  # a team row
            tri = tri or team_of_id.get(pid)
            pid = None
        if pid == 0:
            pid = None
        a = {
            "actionNumber": int(r["actionId"]), "orderNumber": int(r["actionId"]),
            "clock": r["clock"], "period": int(r["period"]),
            "teamTricode": tri, "personId": pid,
            "playerNameI": _clean(r.get("playerNameI")),
            "description": desc, "subType": st or None,
            "xLegacy": _clean(r.get("xLegacy")), "yLegacy": _clean(r.get("yLegacy")),
            "shotDistance": _clean(r.get("shotDistance")),
            "area": None, "qualifiers": None, "_source": "v3",
        }
        if at in ("Made Shot", "Missed Shot"):
            a["actionType"] = "3pt" if "3PT" in desc.upper() else "2pt"
            a["shotResult"] = "Made" if at == "Made Shot" else "Missed"
            stats["shots"] += 1
            sd = (shots or {}).get(int(r["actionNumber"]))
            if sd:
                stats["shots_with_zone"] += 1
                a["area"], a["xLegacy"], a["yLegacy"], a["shotDistance"] = sd
            if at == "Made Shot":
                m = AST_RE.search(desc)
                if m:
                    ast = by_name(tri, m.group(1), exclude=pid)
                    a["assistPersonId"] = ast
                    stats["ast_unresolved"] += ast is None
        elif at == "Free Throw":
            a["actionType"] = "freethrow"
            # "MISS Capela Free Throw 1 of 2"; a player named Missi must not read as a miss
            a["shotResult"] = "Missed" if re.match(r"MISS\b", desc) else "Made"
            a["description"] = f"{desc} {st}".strip()
            k = re.search(r"(\d) of (\d)", st)
            a["subType"] = f"{k.group(1)} of {k.group(2)}" if k else "1 of 1"
        elif at == "Rebound":
            a["actionType"] = "rebound"
            a["subType"] = None
            m = REB_RE.search(desc)
            if m and pid:
                a["_reb_counts"] = (int(m.group(1)), int(m.group(2)))  # labelled below
            if "dead ball" in st.lower():
                a["qualifiers"] = "deadball"
        elif at == "Substitution":
            if pid is None and not desc:
                continue  # empty row (seen once, 2000-01)
            m = SUB_RE.search(desc)
            a_out = {**a, "actionType": "substitution", "subType": "out"}
            out.append(a_out)
            if m:
                pin = by_name(tri, m.group(1), exclude=pid)
                if pin is None:
                    stats["sub_unresolved"] += 1
                    stats.setdefault("examples", []).append(f"{tri}: {desc}")
                else:
                    out.append({**a, "actionType": "substitution", "subType": "in",
                                "personId": pin})
            continue
        elif at == "Jump Ball":
            a["actionType"] = "jumpball"
            m = TIP_RE.search(desc)
            winner = by_name(None, m.group(1)) if m else None
            a["teamTricode"] = person_team.get(winner) if winner else None
            stats["tip_unresolved"] += a["teamTricode"] is None
            a["personId"] = winner
        elif at == "period":
            a["actionType"] = "period"
            a["subType"] = st.lower() or None
        elif at == "":
            kind = "steal" if "STEAL" in desc.upper() else "block" if "BLOCK" in desc.upper() else None
            if kind is None:
                continue
            a["actionType"] = kind
            if kind == "block":
                # attach to the missed shot just before it (other team, same clock)
                for prev in reversed(out[-3:]):
                    if prev.get("actionType") in ("2pt", "3pt") and prev.get("shotResult") == "Missed" \
                            and prev["clock"] == a["clock"] and prev.get("teamTricode") != tri:
                        prev["blockPersonId"] = pid
                        break
            elif kind == "steal":
                for prev in reversed(out[-3:]):
                    if prev.get("actionType") == "turnover" and prev["clock"] == a["clock"]:
                        prev["stealPersonId"] = pid
                        break
        else:
            a["actionType"] = at.lower()          # foul, turnover, timeout, violation, ejection
            a["subType"] = st.lower() or None     # 'technical' foul is what the parser checks
        out.append(a)
    _label_rebounds(out)
    return out, stats


def _label_rebounds(acts: list[dict]) -> None:
    """Label player rebounds offensive/defensive from the running counts "(Off:n Def:m)".

    Normally the counts are totals so far and go up: a rebound is offensive when Off rose
    since the player's previous rebound. In some games (seen in 1997 and 1998 playoff games)
    they are totals remaining and go down: a rebound is then offensive when Off falls at the
    player's next rebound (or, for the last one, when it shows Off:1).
    """
    by_player: dict[int, list[dict]] = {}
    for a in acts:
        if "_reb_counts" in a:
            by_player.setdefault(a["personId"], []).append(a)
    for rebs in by_player.values():
        counts = [a["_reb_counts"] for a in rebs]
        down = len(counts) > 1 and sum(counts[0]) > sum(counts[-1])
        for i, a in enumerate(rebs):
            off, dfn = counts[i]
            if down:
                n_off, n_def = counts[i + 1] if i + 1 < len(rebs) else (0, 0)
                a["subType"] = ("offensive" if off > n_off else
                                "defensive" if dfn > n_def else None)
            else:
                p_off, p_def = counts[i - 1] if i > 0 else (0, 0)
                a["subType"] = ("offensive" if off > p_off else
                                "defensive" if dfn > p_def else None)
            del a["_reb_counts"]


def shot_zones(df: pd.DataFrame) -> dict[str, dict[int, tuple]]:
    """nba_data shotdetail CSV -> {game_id: {GAME_EVENT_ID: (zone, loc_x, loc_y, distance)}}."""
    out: dict[str, dict[int, tuple]] = {}
    for r in df[["GAME_ID", "GAME_EVENT_ID", "SHOT_ZONE_BASIC", "LOC_X", "LOC_Y",
                 "SHOT_DISTANCE"]].itertuples(index=False):
        out.setdefault(f"{int(r.GAME_ID):010d}", {})[int(r.GAME_EVENT_ID)] = (
            r.SHOT_ZONE_BASIC, float(r.LOC_X), float(r.LOC_Y), float(r.SHOT_DISTANCE))
    return out


def adapt_season(df: pd.DataFrame,
                 rosters: dict[str, dict[str, list[tuple[int, str]]]] | None = None,
                 zones: dict[str, dict[int, tuple]] | None = None,
                 ) -> tuple[dict[str, list[dict]], dict]:
    """A season CSV (all games) -> {game_id: actions}, summed resolution stats.

    rosters: {game_id: {team: [(player_id, full name)]}} from player_box (optional).
    """
    df = df.astype(object).where(df.notna(), None)
    games: dict[str, list[dict]] = {}
    total = {"sub_unresolved": 0, "tip_unresolved": 0, "ast_unresolved": 0,
             "shots": 0, "shots_with_zone": 0}
    for gid, g in df.groupby("gameId", sort=False):
        key = f"{int(gid):010d}"
        acts, st = adapt_game(g.to_dict("records"), (rosters or {}).get(key),
                              (zones or {}).get(key))
        games[key] = acts
        for k in total:
            total[k] += st[k]
    return games, total
