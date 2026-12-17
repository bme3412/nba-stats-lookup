"""Shot charts: bin shot locations into hexagons and court zones for the UI.

A run_sql query with purpose 'shot_chart' returns one row per shot with columns x, y (the
shots table's x_legacy, y_legacy: tenths of a foot, hoop at (0, 0), baseline at y = -47.5,
half court at y = 422.5), made, and optionally series (e.g. player name; up to 3 series).
Nothing raw goes to the model or the browser: the model gets a zone summary, the UI gets
hexagons (attempts and makes per ~1.5 ft cell) and the same zone totals.

Zones come from the coordinates, the same way for every season:
  Restricted area   within 4 ft of the hoop
  Paint             inside the 16-ft lane, out to the free-throw line (19 ft from the baseline)
  Mid-range         every other two
  Corner 3          beyond 22 ft along the sidelines, below the break (y <= 92.5)
  Above the break 3 beyond 23.75 ft
Shots outside the half court (heaves, bad coordinates in some old seasons) are counted as
excluded and not drawn. In a threes-only series (90%+ of shots 22+ ft out), shots within 4 ft
of the hoop are placeholders for a missing location (older seasons log those at (0, 0)) and
are excluded too.
"""
from __future__ import annotations

import math

HEX_R = 15.0          # hexagon radius in legacy units (1.5 ft)
MAX_SERIES = 3
ZONES = ["Restricted area", "Paint", "Mid-range", "Corner 3", "Above the break 3"]


def zone(x: float, y: float) -> str:
    d = math.hypot(x, y)
    if abs(x) >= 220 and y <= 92.5:
        return "Corner 3"
    if d >= 237.5:
        return "Above the break 3"
    if d <= 40:
        return "Restricted area"
    if abs(x) <= 80 and y <= 142.5:
        return "Paint"
    return "Mid-range"


def in_half_court(x: float, y: float) -> bool:
    return -250 <= x <= 250 and -52.5 <= y <= 422.5


def _hex(x: float, y: float) -> tuple[int, int]:
    """Pointy-top axial hex coordinates for a point (cube rounding)."""
    q = (math.sqrt(3) / 3 * x - y / 3) / HEX_R
    r = (2 / 3 * y) / HEX_R
    cx, cz = q, r
    cy = -cx - cz
    rx, ry, rz = round(cx), round(cy), round(cz)
    dx, dy, dz = abs(rx - cx), abs(ry - cy), abs(rz - cz)
    if dx > dy and dx > dz:
        rx = -ry - rz
    elif dy > dz:
        ry = -rx - rz
    else:
        rz = -rx - ry
    return rx, rz


def _center(q: int, r: int) -> tuple[float, float]:
    return HEX_R * math.sqrt(3) * (q + r / 2), HEX_R * 1.5 * r


def build(columns: list[str], rows: list[tuple]) -> dict:
    """Rows of (x, y, made[, series]) -> hexagons and zone totals per series."""
    cols = [c.lower() for c in columns]
    missing = [c for c in ("x", "y", "made") if c not in cols]
    if missing:
        raise ValueError(f"a shot_chart query needs columns x, y, made (missing: {', '.join(missing)})")
    ix, iy, im = cols.index("x"), cols.index("y"), cols.index("made")
    iser = cols.index("series") if "series" in cols else None

    series: dict[str, dict] = {}
    excluded = 0
    for row in rows:
        x, y, made = row[ix], row[iy], row[im]
        if x is None or y is None:
            excluded += 1
            continue
        x, y = float(x), float(y)
        if not in_half_court(x, y):
            excluded += 1
            continue
        name = str(row[iser]) if iser is not None else "Shots"
        s = series.get(name)
        if s is None:
            if len(series) >= MAX_SERIES:
                excluded += 1
                continue
            s = series[name] = {"name": name, "att": 0, "made": 0, "hex": {},
                                "zones": {z: [0, 0] for z in ZONES}}
        hit = bool(made)
        s["att"] += 1
        s["made"] += hit
        h = s["hex"].setdefault(_hex(x, y), [0, 0])
        h[0] += 1
        h[1] += hit
        zz = s["zones"][zone(x, y)]
        zz[0] += 1
        zz[1] += hit

    for s in series.values():  # threes-only series: near-rim "threes" have no real location
        near = [k for k in s["hex"] if math.hypot(*_center(*k)) < 40]
        far = sum(v[0] for k, v in s["hex"].items() if math.hypot(*_center(*k)) >= 220)
        if near and far >= 0.9 * s["att"]:
            for k in near:
                att, mk = s["hex"].pop(k)
                s["att"] -= att
                s["made"] -= mk
                s["zones"]["Restricted area"][0] -= att
                s["zones"]["Restricted area"][1] -= mk
                excluded += att

    out = []
    for s in series.values():
        hexes = []
        for (q, r), (att, mk) in s["hex"].items():
            cx, cy = _center(q, r)
            hexes.append([round(cx, 1), round(cy, 1), att, mk])
        out.append({"name": s["name"], "att": s["att"], "made": s["made"], "hexes": hexes,
                    "zones": [{"zone": z, "att": a, "made": m}
                              for z, (a, m) in s["zones"].items()]})
    return {"hex_radius": HEX_R, "series": out, "excluded": excluded}


def summary(chart: dict) -> dict:
    """What the model sees instead of the raw shots."""
    def pct(m: int, a: int) -> float | None:
        return round(100 * m / a, 1) if a else None
    return {
        "series": [{"name": s["name"], "attempts": s["att"], "made": s["made"],
                    "fg_pct": pct(s["made"], s["att"]),
                    "zones": [{"zone": z["zone"], "attempts": z["att"], "made": z["made"],
                               "fg_pct": pct(z["made"], z["att"])} for z in s["zones"] if z["att"]]}
                   for s in chart["series"]],
        "excluded_outside_half_court": chart["excluded"],
        "note": "Drawn for the user as a half-court shot chart (hexagons sized by attempts, "
                "colored by FG%, with these zone totals). Zones are computed from coordinates.",
    }
