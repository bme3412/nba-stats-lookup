"""Turn cdn.nba.com play-by-play actions into possessions.

One parser serves every season: the nba_data `cdnnba` bulk CSVs and the live feed from
nba_api (`nba_api.live.nba.endpoints.playbyplay`) have the same action fields.

Possession rules (keep in sync with CLAUDE.md)
-----------------------------------------------
A possession belongs to one offense and ends on:
  * a made field goal, unless the same team shoots free throws at the same game clock
    (and-one): it then ends with that trip;
  * the last free throw of a trip, if made. A missed last free throw is live: the possession
    ends on a defensive rebound or continues on an offensive one;
  * a defensive rebound (player or team);
  * a turnover;
  * the end of the period.

start_reason is how the possession began: 'made_fg', 'made_ft', 'def_rebound', 'turnover',
'period_start', or 'other' (held-ball jump balls, loose-ball fouls that give the other team
free throws, and resyncs where the feed shows the other team with the ball without an
explicit change event).

Free throws that do not change possession:
  * technical free throws never end a possession. Their points go to the shooting team's
    current possession if it has the ball, otherwise to its next possession (or, if the
    game ends first, its last one). No possession is created for them.
  * flagrant, clear-path, transition-take and away-from-play free throws: the fouled team
    keeps the ball afterwards, so the last one never ends the possession.

Offensive rebounds:
  * A rebound by the offense continues the possession. It counts toward n_off_rebounds,
    player or team. n_team_off_rebounds holds the team-rebound part, so player OREBs
    (what box scores count) = n_off_rebounds - n_team_off_rebounds.
  * Team/dead-ball rebounds after a missed free throw that is not live (not the last of a
    trip, or a keep-the-ball type) are placeholders and are ignored. A *player* rebound
    after such a miss is treated as live (the feed shows this for some away-from-play trips).
  * A rebound logged after a made basket is normally a feed oddity and ignored. Exception: a
    player rebound the feed labels offensive, by the team that just scored, is a putback's
    rebound logged late (common before 2020-21) and counts for the scoring possession.
  * An offensive rebound (feed label) for a team that lost the ball at most 3 seconds
    earlier by a turnover or the opponent's rebound was logged after the play that followed
    it: it counts for that team's just-finished possession; boundaries are unchanged.
  * Held ball on a missed shot won by the defense: when a jump ball hands the ball to the
    other team and the feed then labels that team's rebound defensive (same clock), it is
    the defensive rebound that ends the shooting team's possession, not an offensive one.
  * `heave` actions (end-of-period heaves, logged separately from 2025-26 and not counted
    as FGA) are not shots, but show which team has the ball.

Shot counts (fg2m ... corner3m, ftm, fta) include every attempt in the possession,
including those after offensive rebounds. corner3m uses the feed's `area`
('Left/Right Corner 3') when present; the 2026-27 live feed dropped `area`, so it then
falls back to legacy coordinates: |xLegacy| >= 220 and yLegacy <= 92 (agrees with `area`
on 99.4% of 2024-25 three-point attempts).

Scores: off_score_start/def_score_start and off_score_end/def_score_end are the scoreboard
(offense's and defense's points so far in the game) when the possession opens and when it is
closed. The parser keeps its own running score from every scoring action in feed order
(made shots, made free throws, technical free throws included), so it never reads the
feed's scoreHome/scoreAway (the live feed has out-of-order actions with stale scores). The
scoreboard is real time: a technical free throw moves it when it is shot, even though its
points are credited to a possession later, so off_score_end - off_score_start can differ
from `points`. A free throw shot at the same clock as a made basket that ends the possession
(an opponent's technical) is counted in that possession's end score, and the last possession
of a period always ends on the period's final score, including free throws shot after it
closed. Scores *inside* a possession are not stored:
a free-throw trip that goes 19-6, 20-6, 21-6 shows only 19-6 at the start and 21-6 at the end.
The game's final possession ends on the final score.

Shots: every field-goal attempt is also returned as a row of `GameResult.shots` (the `shots`
table): shooter, made, points, area/corner/distance, assister, blocker, the feed's own tags
(2ndchance, fastbreak, fromturnover, pointsinthepaint) and its link to an offensive rebound.
oreb_player_id is the player whose offensive rebound most recently preceded the shot in the same
possession (NULL after a team rebound or with no offensive rebound); seconds_since_oreb is the
game-clock time between them; shots_since_oreb counts earlier attempts since that rebound
(0 = the first shot after it, "off the rebound"). Heaves are not shots (they are not FGA).

Lineups are the five players on court for each team at the possession's first live
action (so substitutions made in the dead ball before an inbound count). Period starters
are inferred from who appears in the period before being subbed in, topped up from the
previous period's closing lineup; see `infer_starters`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

FT_RE = re.compile(r"(\d) of (\d)")
KEEP_BALL_RE = re.compile(r"flagrant|clear[- ]path|transition take|away-from-play", re.I)
TECH_RE = re.compile(r"technical", re.I)

# Actions that show which team has the ball.
SHOT_TYPES = {"2pt", "3pt"}

TEAM_ALIASES = {"BRK": "BKN", "PHO": "PHX", "CHO": "CHA", "GS": "GSW", "NO": "NOP",
                "NY": "NYK", "SA": "SAS", "UTAH": "UTA", "WSH": "WAS"}


def norm_team(t: str | None) -> str | None:
    if not t:
        return None
    return TEAM_ALIASES.get(t, t)


def clock_seconds(clock: str) -> float:
    # 'PT11M43.00S'
    m = re.match(r"PT(\d+)M([\d.]+)S", clock or "")
    return int(m.group(1)) * 60 + float(m.group(2)) if m else 0.0


def period_length(period: int) -> float:
    return 720.0 if period <= 4 else 300.0


def is_corner3(a: dict) -> bool:
    area = a.get("area")
    if isinstance(area, str) and area:
        return "Corner 3" in area
    x, y = a.get("xLegacy"), a.get("yLegacy")
    if x is None or y is None or x != x or y != y:  # missing / NaN
        return False
    return abs(x) >= 220 and y <= 92


def _pid(v) -> int | None:
    return int(v) if v and v == v else None  # None / NaN / 0 -> None


def shot_row(a: dict, team: str, at: str, made: bool, clock: float, p: "Poss") -> dict:
    """One field-goal attempt, linked to the possession's latest offensive rebound."""
    quals = str(a.get("qualifiers") or "")
    tagged = a.get("_source") != "v3"  # the v3 feed has no 2ndchance/fastbreak/... tags
    lo = p.last_oreb
    dist = a.get("shotDistance")
    return {
        "period": int(a["period"]),
        "clock_seconds": clock,
        "action_number": int(a["actionNumber"]),
        "team": team,
        "opponent": p.defense,
        "player_id": _pid(a.get("personId")),
        "shot_type": at,
        "sub_type": a.get("subType") or None,
        "made": made,
        "points": (2 if at == "2pt" else 3) * made,
        "area": a.get("area") or None,
        # unknown (NULL) for an old-feed three with neither a shotdetail zone nor coordinates
        "corner3": (None if at == "3pt" and not a.get("area") and not a.get("xLegacy")
                    and not a.get("yLegacy") and a.get("_source") == "v3"
                    else at == "3pt" and is_corner3(a)),
        "distance_ft": float(dist) if dist is not None and dist == dist else None,
        "x_legacy": a.get("xLegacy") if a.get("xLegacy") == a.get("xLegacy") else None,
        "y_legacy": a.get("yLegacy") if a.get("yLegacy") == a.get("yLegacy") else None,
        "assist_player_id": _pid(a.get("assistPersonId")) if made else None,
        "block_player_id": None if made else _pid(a.get("blockPersonId")),
        "second_chance": ("2ndchance" in quals) if tagged else None,
        "fastbreak": ("fastbreak" in quals) if tagged else None,
        "from_turnover": ("fromturnover" in quals) if tagged else None,
        "in_paint": ("pointsinthepaint" in quals) if tagged else None,
        "after_oreb": lo is not None,
        "oreb_player_id": lo[0] if lo else None,
        "seconds_since_oreb": round(lo[1] - clock, 2) if lo else None,
        "shots_since_oreb": p.shots_since_oreb if lo else None,
    }


def ft_info(a: dict) -> tuple[int, int, bool, bool]:
    """(k, n, technical, keep_ball) for a free-throw action."""
    m = FT_RE.search(a.get("subType") or "")
    k, n = (int(m.group(1)), int(m.group(2))) if m else (1, 1)
    desc = a.get("description") or ""
    return k, n, bool(TECH_RE.search(desc)), bool(KEEP_BALL_RE.search(desc))


@dataclass
class Poss:
    offense: str
    defense: str
    period: int
    start_reason: str
    start_clock: float
    end_clock: float = 0.0
    had_off_rebound: bool = False
    n_off_rebounds: int = 0
    n_team_off_rebounds: int = 0
    points: int = 0
    fg2m: int = 0
    fg2a: int = 0
    fg3m: int = 0
    fg3a: int = 0
    corner3m: int = 0
    ftm: int = 0
    fta: int = 0
    turnovers: int = 0
    lineup_off: list[int] | None = None
    lineup_def: list[int] | None = None
    end_reason: str = ""
    last_oreb: tuple[int | None, float] | None = None  # (rebounder or None for team, clock)
    shots_since_oreb: int = 0
    off_score_start: int = 0
    def_score_start: int = 0
    off_score_end: int = 0
    def_score_end: int = 0


@dataclass
class GameResult:
    possessions: list[dict]
    resyncs: int = 0
    # Player rebounds the feed labels 'offensive' that the possession logic counts as
    # defensive (the rebounder's team did not have the ball), by team. The official box
    # inherits the feed label, so these explain OREB differences vs team_box.
    oreb_label_conflicts: dict = field(default_factory=dict)
    lineup_problems: list[str] = field(default_factory=list)
    shots: list[dict] = field(default_factory=list)
    # Player rebounds the feed labels 'defensive' that the possession logic counts as
    # offensive (the rebounder's team had the ball): actionNumbers, for diagnosis.
    dreb_label_conflicts: list[int] = field(default_factory=list)
    oreb_actions: list[int] = field(default_factory=list)  # player OREBs counted (diagnosis)


# ---------------------------------------------------------------- lineups

def is_tech_foul(a: dict) -> bool:
    return a.get("actionType") == "foul" and a.get("subType") == "technical"


def person_teams(actions: list[dict]) -> dict[int, str]:
    actions = [a for a in actions if not is_tech_foul(a) and a.get("actionType") != "ejection"]
    teams = sorted({norm_team(a.get("teamTricode")) for a in actions if a.get("teamTricode")})
    other = {t: next((u for u in teams if u != t), None) for t in teams}
    pt: dict[int, str] = {}

    def put(pid, team):
        if pid and pid == pid and team and int(pid) not in pt:
            pt[int(pid)] = team

    for a in actions:
        t = norm_team(a.get("teamTricode"))
        if not t:
            continue
        if a.get("personId") and a.get("actionType") not in ("jumpball",):
            put(a["personId"], t)
    # Second pass: people who only appear as secondary participants.
    for a in actions:
        t = norm_team(a.get("teamTricode"))
        if not t:
            continue
        put(a.get("assistPersonId"), t)
        put(a.get("blockPersonId"), other.get(t))
        put(a.get("stealPersonId"), other.get(t))
        put(a.get("foulDrawnPersonId"), other.get(t))
    return pt


def participants(a: dict) -> list[int]:
    out = []
    for k in ("personId", "assistPersonId", "blockPersonId", "stealPersonId",
              "foulDrawnPersonId", "jumpBallWonPersonId", "jumpBallLostPersonId",
              "jumpBallRecoverdPersonId"):
        v = a.get(k)
        if v and v == v:
            out.append(int(v))
    return out


def infer_starters(period_actions: list[dict], pt: dict[int, str], teams: list[str],
                   prev_end: dict[str, set[int]] | None) -> dict[str, set[int]]:
    """Players on court at the start of a period.

    A player is a starter if their first appearance in the period is anything other than
    being subbed in. Players who are subbed in first are not starters. If a team still has
    fewer than five, fill from the previous period's closing lineup with players not seen
    being subbed in (they likely played the whole stretch without an event).
    """
    seen: set[int] = set()
    starters = {t: set() for t in teams}
    subbed_in_first: set[int] = set()
    first_clock: dict[int, str] = {}
    sub_in_clocks: dict[int, set[str]] = {}
    for a in period_actions:
        if a.get("actionType") == "substitution":
            pid = int(a.get("personId") or 0)
            if a.get("subType") == "in":
                sub_in_clocks.setdefault(pid, set()).add(a.get("clock"))
            if pid and pid not in seen:
                seen.add(pid)
                if a.get("subType") == "in":
                    subbed_in_first.add(pid)
                else:
                    starters[pt.get(pid, norm_team(a.get("teamTricode")))].add(pid)
            continue
        # Technical fouls can name coaches or bench players; ejections can be bench players.
        if a.get("actionType") == "ejection" or is_tech_foul(a):
            continue
        for pid in participants(a):
            if pid in seen or pid not in pt:
                continue
            seen.add(pid)
            first_clock[pid] = a.get("clock")
            starters[pt[pid]].add(pid)
    # A player subbed in at a dead ball sometimes appears (e.g. as the fouled player) in an
    # event logged just before their substitution at the same clock: not a starter.
    for t in teams:
        if len(starters[t]) > 5:
            for pid in sorted(starters[t]):
                if first_clock.get(pid) in sub_in_clocks.get(pid, ()):
                    starters[t].discard(pid)
                    subbed_in_first.add(pid)
    if prev_end:
        for t in teams:
            for pid in sorted(prev_end.get(t, ())):
                if len(starters[t]) >= 5:
                    break
                if pid not in seen and pid not in subbed_in_first:
                    starters[t].add(pid)
    return starters


# ---------------------------------------------------------------- main parser

def parse_game(actions: list[dict], game_id: str) -> GameResult:
    """Parse one game's actions (already sorted by orderNumber) into possession dicts."""
    actions = [a for a in actions if a.get("actionType")]
    teams = sorted({norm_team(a.get("teamTricode")) for a in actions if a.get("teamTricode")})
    if len(teams) != 2:
        raise ValueError(f"{game_id}: expected 2 teams, got {teams}")
    other = {teams[0]: teams[1], teams[1]: teams[0]}
    pt = person_teams(actions)

    out: list[Poss] = []
    res = GameResult(possessions=[])
    carry: dict[str, list[tuple[int, int]]] = {t: [] for t in teams}  # tech FT (made, att)
    score = {t: 0 for t in teams}  # running scoreboard, in feed order
    shots: list[tuple[Poss, dict]] = []

    by_period: dict[int, list[dict]] = {}
    for a in actions:
        by_period.setdefault(int(a["period"]), []).append(a)

    prev_end: dict[str, set[int]] | None = None
    for period in sorted(by_period):
        pas = by_period[period]
        on = infer_starters(pas, pt, teams, prev_end)
        for t in teams:
            if len(on[t]) != 5:
                res.lineup_problems.append(f"{game_id} P{period} {t}: {len(on[t])} starters")

        cur: Poss | None = None
        pending: tuple[str, float] | None = None  # (next start_reason, clock) after a score
        next_reason = "period_start"
        last_clock = period_length(period)
        dead_ft_miss = False  # last event was a missed FT that is not live
        # (clock, possession closed, possession opened) when a jump ball just changed hands
        jump_switch: tuple[float, Poss, Poss] | None = None

        def open_poss(team: str, reason: str, clock: float) -> Poss:
            p = Poss(offense=team, defense=other[team], period=period,
                     start_reason=reason, start_clock=clock,
                     off_score_start=score[team], def_score_start=score[other[team]])
            for made, att in carry[team]:
                p.ftm += made
                p.fta += att
                p.points += made
            carry[team].clear()
            out.append(p)
            return p

        def close(p: Poss, clock: float, why: str) -> None:
            p.end_clock = clock
            p.end_reason = why
            p.off_score_end = score[p.offense]
            p.def_score_end = score[p.defense]

        def snap_lineup(p: Poss) -> None:
            if p.lineup_off is None:
                p.lineup_off = sorted(on[p.offense])
                p.lineup_def = sorted(on[p.defense])

        def resolve_pending() -> None:
            nonlocal cur, pending, next_reason, last_clock
            if pending and cur:
                close(cur, pending[1], pending[0])
                next_reason, last_clock = pending[0], pending[1]
                cur = None
            pending = None

        def ensure(team: str, clock: float) -> Poss:
            """Make sure `team` has the ball; open or resync as needed."""
            nonlocal cur, next_reason, last_clock
            if cur is not None and cur.offense == team:
                return cur
            if cur is not None:  # feed shows the other team with the ball
                res.resyncs += 1
                close(cur, clock, "resync")
                next_reason, last_clock = "other", clock
            cur = open_poss(team, next_reason, last_clock)
            return cur

        for a in pas:
            at = a.get("actionType")
            st = a.get("subType")
            team = norm_team(a.get("teamTricode"))
            clock = clock_seconds(a.get("clock"))

            if at == "substitution":
                pid = int(a.get("personId") or 0)
                tm = pt.get(pid, team)
                if tm not in on:  # a substitution we cannot place on a team: skip it
                    continue
                if st == "out":
                    on[tm].discard(pid)
                elif st == "in":
                    on[tm].add(pid)
                continue

            if at == "freethrow" and team:
                k, n, tech, keep = ft_info(a)
                made = a.get("shotResult") == "Made"
                if tech:
                    score[team] += made
                    if cur is not None and cur.offense == team:
                        cur.ftm += made
                        cur.fta += 1
                        cur.points += made
                    else:
                        carry[team].append((int(made), 1))
                    continue
                if pending and cur and cur.offense == team and clock == pending[1]:
                    pending = None  # and-one: same possession continues
                else:
                    resolve_pending()
                    if cur is None or cur.offense != team:
                        if cur is not None:  # e.g. loose-ball foul: other team gets FTs
                            close(cur, clock, "ft_other_team")
                            next_reason, last_clock = "other", clock
                            cur = None
                        cur = open_poss(team, next_reason, last_clock)
                snap_lineup(cur)
                cur.fta += 1
                cur.ftm += made
                cur.points += made
                score[team] += made
                last_trip_ft = k == n
                dead_ft_miss = (not made) and (not last_trip_ft or keep)
                if last_trip_ft and made and not keep:
                    pending = ("made_ft", clock)
                continue

            if at in SHOT_TYPES and team:
                resolve_pending()
                p = ensure(team, clock)
                snap_lineup(p)
                made = a.get("shotResult") == "Made"
                shots.append((p, shot_row(a, team, at, made, clock, p)))
                if p.last_oreb is not None:
                    p.shots_since_oreb += 1
                score[team] += (2 if at == "2pt" else 3) * made
                if at == "2pt":
                    p.fg2a += 1
                    p.fg2m += made
                    p.points += 2 * made
                else:
                    p.fg3a += 1
                    p.fg3m += made
                    p.points += 3 * made
                    p.corner3m += made and is_corner3(a)
                if made:
                    pending = ("made_fg", clock)
                dead_ft_miss = False
                continue

            if at == "heave" and team:
                # End-of-period heave (logged separately since 2025-26; not an FGA in the
                # box). It shows the team has the ball, so a following rebound is live.
                resolve_pending()
                snap_lineup(ensure(team, clock))
                dead_ft_miss = False
                continue

            if at == "rebound" and team:
                if dead_ft_miss:
                    dead_ft_miss = False
                    quals = str(a.get("qualifiers") or "")
                    # Team/dead-ball rebounds after a non-live FT are placeholders. A player
                    # rebound means the ball was in fact live (e.g. some away-from-play trips).
                    if "deadball" in quals or not a.get("personId"):
                        continue
                if pending:
                    # A rebound after a made basket. If the feed labels it offensive and it
                    # is the scoring team's, it is a putback's rebound logged late (common
                    # in the older feed): it belongs to the possession that just scored.
                    if (st == "offensive" and a.get("personId") and cur is not None
                            and team == cur.offense):
                        res.oreb_actions.append(int(a["actionNumber"]))
                        cur.had_off_rebound = True
                        cur.n_off_rebounds += 1
                    continue  # otherwise a feed oddity: treat as dead
                if (jump_switch is not None and cur is jump_switch[2] and clock == jump_switch[0]
                        and team == cur.offense and st == "defensive" and a.get("personId")):
                    # Held ball on a missed shot, won by the defense: the official scorer
                    # credits a defensive rebound, which ends the shooting team's possession.
                    jump_switch[1].end_reason = "def_rebound"
                    cur.start_reason = "def_rebound"
                    jump_switch = None
                    continue
                if (st == "offensive" and a.get("personId")
                        and (cur is None or team != cur.offense)):
                    # An offensive rebound for a team that has just lost the ball: logged
                    # after the play that followed it (a turnover, the opponent's rebound).
                    # Credit it to that team's just-finished possession, where it happened.
                    late = next((q for q in reversed(out) if q is not cur), None)
                    if (late is not None and late.offense == team and late.period == period
                            and late.end_reason in ("turnover", "def_rebound")
                            and 0 <= late.end_clock - clock <= 3.0):
                        res.oreb_actions.append(int(a["actionNumber"]))
                        late.had_off_rebound = True
                        late.n_off_rebounds += 1
                        continue
                if cur is None:
                    cur = open_poss(team, next_reason, last_clock)
                    snap_lineup(cur)
                    continue
                if team != cur.offense and st == "offensive" and a.get("personId"):
                    res.oreb_label_conflicts[team] = res.oreb_label_conflicts.get(team, 0) + 1
                if team == cur.offense and st == "defensive" and a.get("personId"):
                    res.dreb_label_conflicts.append(int(a["actionNumber"]))
                if team == cur.offense:
                    if a.get("personId"):
                        res.oreb_actions.append(int(a["actionNumber"]))
                    cur.had_off_rebound = True
                    cur.n_off_rebounds += 1
                    if not a.get("personId"):
                        cur.n_team_off_rebounds += 1
                    pid = a.get("personId")
                    cur.last_oreb = (int(pid) if pid and pid == pid else None, clock)
                    cur.shots_since_oreb = 0
                else:
                    close(cur, clock, "def_rebound")
                    next_reason, last_clock = "def_rebound", clock
                    cur = None
                continue

            if at == "turnover" and team:
                resolve_pending()
                p = ensure(team, clock)
                snap_lineup(p)
                p.turnovers += 1
                close(p, clock, "turnover")
                next_reason, last_clock = "turnover", clock
                cur = None
                dead_ft_miss = False
                continue

            if at == "jumpball" and team:
                resolve_pending()
                if cur is None:
                    reason = "period_start" if next_reason == "period_start" else "other"
                    cur = open_poss(team, reason, last_clock)
                elif cur.offense != team:
                    prev = cur
                    close(cur, clock, "jumpball")
                    next_reason, last_clock = "other", clock
                    cur = open_poss(team, "other", clock)
                    jump_switch = (clock, prev, cur)
                continue

            if at == "period" and st == "end":
                resolve_pending()
                if cur is not None:
                    close(cur, clock, "period_end")
                    cur = None
                continue
            # fouls, timeouts, violations, steals, blocks, ejections: no possession change

        resolve_pending()
        if cur is not None:
            close(cur, 0.0, "period_end")
        # Free throws after the period's last possession closed (a technical after a
        # turnover, say) still belong on the period's final score.
        if out and out[-1].period == period:
            out[-1].off_score_end = score[out[-1].offense]
            out[-1].def_score_end = score[out[-1].defense]
        prev_end = {t: set(on[t]) for t in teams}

    # Technical FTs with no later possession for that team: attach to its last one.
    for t, items in carry.items():
        if items:
            last = next((p for p in reversed(out) if p.offense == t), None)
            if last:
                for made, att in items:
                    last.ftm += made
                    last.fta += att
                    last.points += made

    num = {id(p): i + 1 for i, p in enumerate(out)}
    for p, row in shots:
        row["game_id"] = game_id
        row["possession_num"] = num[id(p)]
        res.shots.append(row)

    for i, p in enumerate(out):
        res.possessions.append({
            "game_id": game_id,
            "possession_num": i + 1,
            "offense_team": p.offense,
            "defense_team": p.defense,
            "period": p.period,
            "start_reason": p.start_reason,
            "end_reason": p.end_reason,
            "had_off_rebound": p.had_off_rebound,
            "n_off_rebounds": p.n_off_rebounds,
            "n_team_off_rebounds": p.n_team_off_rebounds,
            "points": p.points,
            "fg2m": p.fg2m, "fg2a": p.fg2a, "fg3m": p.fg3m, "fg3a": p.fg3a,
            "corner3m": int(p.corner3m),
            "ftm": p.ftm, "fta": p.fta,
            "turnovers": p.turnovers,
            "lineup_off": p.lineup_off or [],
            "lineup_def": p.lineup_def or [],
            "seconds": round(max(p.start_clock - p.end_clock, 0.0), 2),
            "off_score_start": p.off_score_start,
            "def_score_start": p.def_score_start,
            "off_score_end": p.off_score_end,
            "def_score_end": p.def_score_end,
        })
    return res
