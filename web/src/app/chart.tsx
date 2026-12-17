"use client";

// Picks a chart for an answer's result table and draws it as SVG.
//   seasons/dates down the rows          -> line (one line per team for up to 4 teams)
//   one row per category                 -> ranked horizontal bars from zero
//   ... values in a narrow positive band -> dot plot on a non-zero axis (bars would hide the gaps)
//   ... positive and negative values     -> bars either side of zero, two colors
//   one row, no number, or too many rows -> no chart (the table carries it)
// Colors validated on the page surface #f5f1e8 (dataviz validate_palette.js).

import { useEffect, useRef, useState } from "react";
import s from "./chart.module.css";

type Cell = string | number | boolean | null;

const ACCENT = "#c2491b";
const POS = "#257de0"; // diverging: above zero
const NEG = "#c2491b"; //            below zero
const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]; // fixed order, never cycled
const MAX_CATEGORIES = 30;

type LineSpec = {
  kind: "line";
  metric: string;
  xName: string;
  x: string[];
  series: { name: string; values: (number | null)[] }[];
};
type BarSpec = {
  kind: "bar" | "dot";
  metric: string;
  labelName: string;
  labels: string[];
  values: number[];
};
type Spec = LineSpec | BarSpec;

const ID_RE = /(^|_)id$|^possession_num$/i;
const SAMPLE_RE = /^(n|gp|games?|games_played|count|poss|possessions)$|sample/i;
const TIME_NAME_RE = /^(season|game_date|date|month|year)$/i;
const TIME_VALUE_RE = /^\d{4}-\d{2}(-\d{2})?/;

const isNum = (v: Cell): v is number => typeof v === "number" && Number.isFinite(v);

export function pickChart(columns: string[], rows: Cell[][]): Spec | null {
  if (rows.length < 2 || !columns.length) return null;
  const col = (j: number) => rows.map((r) => r[j]);
  const distinct = (j: number) => new Set(col(j).map((v) => String(v))).size;
  const idx = columns.map((_, j) => j);
  const numeric = idx.filter(
    (j) => col(j).every((v) => v === null || isNum(v)) && col(j).some(isNum),
  );
  const varying = (j: number) => distinct(j) > 1;
  const metrics = numeric.filter((j) => varying(j) && !ID_RE.test(columns[j]));
  if (!metrics.length) return null;
  const m = metrics.find((j) => !SAMPLE_RE.test(columns[j])) ?? metrics[0];
  const text = idx.filter((j) => !numeric.includes(j) && varying(j));

  const time = text.find(
    (j) =>
      TIME_NAME_RE.test(columns[j]) ||
      col(j).every((v) => typeof v === "string" && TIME_VALUE_RE.test(v)),
  );
  if (time !== undefined) {
    const others = text.filter((j) => j !== time);
    const xs = [...new Set(col(time).map(String))].sort();
    const key = (r: Cell[], sj?: number) => `${r[time]}|${sj === undefined ? "" : r[sj]}`;
    const unique = (sj?: number) => new Set(rows.map((r) => key(r, sj))).size === rows.length;
    let sj: number | undefined;
    if (!unique()) {
      sj = others.find((j) => distinct(j) <= SERIES.length && unique(j));
      if (sj === undefined) return null;
    }
    if (xs.length >= 3) {
      const names = sj === undefined ? [columns[m]] : [...new Set(col(sj).map(String))];
      const series = names.map((name) => ({
        name,
        values: xs.map((x) => {
          const r = rows.find((r) => String(r[time]) === x && (sj === undefined || String(r[sj]) === name));
          return r && isNum(r[m]) ? r[m] : null;
        }),
      }));
      return { kind: "line", metric: columns[m], xName: columns[time], x: xs, series };
    }
  }

  // categorical: the first text column that names each row once
  const label = text.find((j) => distinct(j) === rows.length && !ID_RE.test(columns[j]));
  if (label === undefined || rows.length > MAX_CATEGORIES) return null;
  const kept = rows.filter((r) => isNum(r[m]));
  if (kept.length < 2) return null;
  const values = kept.map((r) => r[m] as number);
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const narrow = lo > 0 && lo / hi > 0.5;
  return {
    kind: narrow ? "dot" : "bar",
    metric: columns[m],
    labelName: columns[label],
    labels: kept.map((r) => String(r[label])),
    values,
  };
}

// ---------------------------------------------------------------- helpers

const pretty = (c: string) => c.replace(/_/g, " ");

export function fmtNum(v: number): string {
  if (Number.isInteger(v)) return v.toLocaleString("en-US");
  return String(Number(v.toFixed(2)));
}

function niceTicks(lo: number, hi: number, count = 5): number[] {
  if (lo === hi) return [lo];
  const raw = (hi - lo) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((f) => f * mag).find((st) => st >= raw) ?? raw;
  const out: number[] = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi + step * 1e-9; t += step) {
    out.push(Number(t.toFixed(10)));
  }
  return out;
}

function niceDomain(lo: number, hi: number): [number, number] {
  const pad = (hi - lo || Math.abs(hi) || 1) * 0.08;
  const a = lo - pad;
  const b = hi + pad;
  const t = niceTicks(a, b);
  const step = t.length > 1 ? t[1] - t[0] : 1;
  return [Math.floor(a / step) * step, Math.ceil(b / step) * step];
}

/** Horizontal bar with a 4px rounded data end and a square end at the baseline. */
function barPath(x0: number, x1: number, y: number, h: number): string {
  const r = Math.min(4, Math.abs(x1 - x0), h / 2);
  if (x1 >= x0) {
    return `M${x0},${y}H${x1 - r}Q${x1},${y} ${x1},${y + r}V${y + h - r}Q${x1},${y + h} ${x1 - r},${y + h}H${x0}Z`;
  }
  return `M${x0},${y}H${x1 + r}Q${x1},${y} ${x1},${y + r}V${y + h - r}Q${x1},${y + h} ${x1 + r},${y + h}H${x0}Z`;
}

function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null);
  const [w, setW] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.floor(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

type Tip = { x: number; y: number; title: string; rows: { key?: string; value: string; name: string }[] };

function Tooltip({ tip }: { tip: Tip | null }) {
  if (!tip) return null;
  return (
    <div className={s.tip} style={{ left: tip.x, top: tip.y }} role="status">
      <div className={s.tipTitle}>{tip.title}</div>
      {tip.rows.map((r, i) => (
        <div key={i} className={s.tipRow}>
          {r.key && <span className={s.tipKey} style={{ background: r.key }} />}
          <strong>{r.value}</strong>
          <span>{r.name}</span>
        </div>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- bars and dots

// <= 24px bars, the rest of the row is air; tighter rows for long rankings
const rowSize = (n: number) => (n > 15 ? { ROW_H: 20, BAR_H: 12 } : { ROW_H: 30, BAR_H: 18 });
const MUTED = "#b3aa9a"; // de-emphasis: everything that is not the story

const median = (xs: number[]) => {
  const a = [...xs].sort((p, q) => p - q);
  return a.length ? (a[(a.length - 1) >> 1] + a[a.length >> 1]) / 2 : 0;
};

function Bars({ spec, width, isFocus }: { spec: BarSpec; width: number; isFocus: (label: string) => boolean }) {
  const [tip, setTip] = useState<Tip | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const n = spec.values.length;
  const { ROW_H, BAR_H } = rowSize(n);
  const labelled = n <= 15; // value at each tip; past that, an axis and the tooltip
  const v = spec.values;
  const lo = Math.min(...v);
  const hi = Math.max(...v);
  const dot = spec.kind === "dot";
  const diverging = !dot && lo < 0;
  const down = v.every((x, i) => i === 0 || x <= v[i - 1]);
  const up = v.every((x, i) => i === 0 || x >= v[i - 1]);
  const ranked = n >= 3 && (down || up) && lo !== hi;

  // The story: teams the answer leads with, else the top of a ranking.
  let focus = new Set(spec.labels.map((l, i) => (isFocus(l) ? i : -1)).filter((i) => i >= 0));
  if (focus.size === 0 || focus.size > 3) focus = new Set(ranked ? [0] : []);
  const emphasis = focus.size > 0;

  // Call out the margin when the leader stands clear of the pack.
  const gaps = v.slice(1).map((x, i) => Math.abs(x - v[i]));
  const standout =
    ranked && focus.size === 1 && focus.has(0) && n >= 4 && gaps[0] > 0 &&
    gaps[0] >= 2 * median(gaps.slice(1));
  const callout = standout ? `${fmtNum(Number(gaps[0].toFixed(2)))} clear of ${spec.labels[1]}` : "";

  const rankW = ranked ? 26 : 0;
  const labelW = rankW + Math.min(150, Math.max(...spec.labels.map((l) => l.length)) * 7.6 + 14);
  let d0: number, d1: number;
  if (dot) [d0, d1] = niceDomain(lo, hi);
  else [d0, d1] = [Math.min(0, lo), Math.max(0, hi)];
  const padL = diverging && labelled ? 46 : 0;
  const padR = (labelled ? 56 : 14) + (callout ? callout.length * 7.2 + 10 : 0);
  const plotX = labelW + padL;
  const plotW = Math.max(60, width - plotX - padR);
  const xs = (x: number) => plotX + ((x - d0) / (d1 - d0 || 1)) * plotW;
  const axis = !labelled || dot;
  const ticks = axis ? niceTicks(d0, d1, plotW < 360 ? 3 : 5).filter((t) => t >= d0 && t <= d1) : [];
  const height = n * ROW_H + (axis ? 24 : 4);

  const show = (i: number, el: SVGElement) => {
    const box = el.getBoundingClientRect();
    const host = el.ownerSVGElement!.getBoundingClientRect();
    setHover(i);
    setTip({
      x: Math.min(box.right - host.left + 8, width - 150),
      y: box.top - host.top - 6,
      title: spec.labels[i],
      rows: [{ value: fmtNum(v[i]), name: pretty(spec.metric) }],
    });
  };
  const hide = () => {
    setHover(null);
    setTip(null);
  };

  return (
    <>
      <svg width={width} height={height} role="img"
        aria-label={`${pretty(spec.metric)} by ${pretty(spec.labelName)}: ${spec.labels
          .map((l, i) => `${l} ${fmtNum(v[i])}`)
          .join(", ")}${callout ? `. ${spec.labels[0]} is ${callout}` : ""}`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={xs(t)} x2={xs(t)} y1={0} y2={n * ROW_H} className={s.grid} />
            <text x={xs(t)} y={n * ROW_H + 16} className={s.tick} textAnchor="middle">
              {fmtNum(t)}
            </text>
          </g>
        ))}
        {!dot && <line x1={xs(0)} x2={xs(0)} y1={0} y2={n * ROW_H} className={s.baseline} />}
        {v.map((x, i) => {
          const y = i * ROW_H + (ROW_H - BAR_H) / 2;
          const cy = i * ROW_H + ROW_H / 2;
          const on = focus.has(i);
          const color = diverging ? (x < 0 ? NEG : POS) : emphasis && !on ? MUTED : ACCENT;
          const r = dot ? (on && emphasis ? 7 : 5) : 0;
          const tipX = dot ? xs(x) + r + 6 : x < 0 ? xs(x) - 6 : xs(x) + 6;
          return (
            <g key={i} tabIndex={0} className={s.mark} data-dim={hover !== null && hover !== i ? "" : undefined}
              onPointerEnter={(e) => show(i, e.currentTarget)} onPointerLeave={hide}
              onFocus={(e) => show(i, e.currentTarget)} onBlur={hide}>
              <rect x={0} y={i * ROW_H} width={width} height={ROW_H} fill="transparent" />
              {ranked && (
                <text x={0} y={cy} className={s.rank} dominantBaseline="central">
                  {i + 1}
                </text>
              )}
              <text x={labelW - 10} y={cy} className={on && emphasis ? s.catStrong : s.cat}
                textAnchor="end" dominantBaseline="central">
                {spec.labels[i]}
              </text>
              {dot && <line x1={plotX} x2={plotX + plotW} y1={cy} y2={cy} className={s.guide} />}
              {dot && i === 0 && standout && (
                <rect x={Math.min(xs(v[0]), xs(v[1]))} y={cy - 5} width={Math.abs(xs(v[0]) - xs(v[1]))}
                  height={10} rx={5} className={s.gapBand} />
              )}
              {dot ? (
                <circle cx={xs(x)} cy={cy} r={r} fill={color} className={s.ring} />
              ) : (
                <path d={barPath(xs(0), xs(x), y, BAR_H)} fill={color} />
              )}
              {labelled && (
                <text x={tipX} y={cy} className={on && emphasis ? s.valueStrong : s.value}
                  dominantBaseline="central" textAnchor={!dot && x < 0 ? "end" : "start"}>
                  {fmtNum(x)}
                  {i === 0 && callout && <tspan className={s.callout} dx={10} dominantBaseline="central">{callout}</tspan>}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      <Tooltip tip={tip} />
    </>
  );
}

// ---------------------------------------------------------------- line

function Lines({ spec, width }: { spec: LineSpec; width: number }) {
  const [at, setAt] = useState<number | null>(null);
  const multi = spec.series.length > 1;
  const all = spec.series.flatMap((se) => se.values.filter((v): v is number => v !== null));
  const [d0, d1] = niceDomain(Math.min(...all), Math.max(...all));
  const ticks = niceTicks(d0, d1, 4).filter((t) => t >= d0 && t <= d1);
  const padL = Math.max(...ticks.map((t) => fmtNum(t).length)) * 7.5 + 14;
  const lastVal = (vals: (number | null)[]) => vals.findLast((v) => v !== null) ?? 0;
  const endLabelW = Math.min(
    width * 0.35,
    Math.max(...spec.series.map((se) => `${fmtNum(lastVal(se.values))}${multi ? ` ${se.name}` : ""}`.length)) * 7.3 + 16,
  );
  const H = 240;
  const top = 12;
  const bottom = H - 28;
  const left = padL;
  const right = Math.max(left + 80, width - endLabelW);
  const nX = spec.x.length;
  const xs = (i: number) => left + (nX === 1 ? 0 : (i / (nX - 1)) * (right - left));
  const ys = (v: number) => bottom - ((v - d0) / (d1 - d0 || 1)) * (bottom - top);
  const every = Math.ceil(nX / Math.max(2, Math.floor((right - left) / 64)));

  const segments = (vals: (number | null)[]) => {
    const out: string[] = [];
    let cur = "";
    vals.forEach((v, i) => {
      if (v === null) {
        if (cur) out.push(cur);
        cur = "";
      } else cur += `${cur ? "L" : "M"}${xs(i)},${ys(v)}`;
    });
    if (cur) out.push(cur);
    return out;
  };

  // end labels: last non-null value of each series, nudged apart if they collide
  const ends = spec.series
    .map((se, k) => {
      const i = se.values.findLastIndex((v) => v !== null);
      return i < 0 ? null : { k, i, v: se.values[i] as number, y: ys(se.values[i] as number) };
    })
    .filter((e): e is { k: number; i: number; v: number; y: number } => e !== null)
    .sort((a, b) => a.y - b.y);
  const collide = ends.some((e, j) => j > 0 && e.y - ends[j - 1].y < 14);

  const tip: Tip | null =
    at === null
      ? null
      : {
          x: Math.min(xs(at) + 12, width - 170),
          y: top,
          title: `${pretty(spec.xName)} ${spec.x[at]}`,
          rows: spec.series.map((se, k) => ({
            key: multi ? SERIES[k] : ACCENT,
            value: se.values[at] === null ? "—" : fmtNum(se.values[at] as number),
            name: multi ? se.name : pretty(spec.metric),
          })),
        };

  const pick = (clientX: number, svg: SVGSVGElement) => {
    const px = clientX - svg.getBoundingClientRect().left;
    let best = 0;
    for (let i = 1; i < nX; i++) if (Math.abs(xs(i) - px) < Math.abs(xs(best) - px)) best = i;
    setAt(best);
  };

  return (
    <>
      {multi && (
        <ul className={s.legend}>
          {spec.series.map((se, k) => (
            <li key={se.name}>
              <span className={s.lineKey} style={{ background: SERIES[k] }} />
              {se.name}
            </li>
          ))}
        </ul>
      )}
      <svg width={width} height={H} role="img" tabIndex={0} className={s.lineSvg}
        aria-label={`${pretty(spec.metric)} by ${pretty(spec.xName)}. ${spec.series
          .map((se) => `${multi ? se.name + ": " : ""}${spec.x
            .map((x, i) => `${x} ${se.values[i] === null ? "none" : fmtNum(se.values[i] as number)}`)
            .join(", ")}`)
          .join(". ")}`}
        onPointerMove={(e) => pick(e.clientX, e.currentTarget)}
        onPointerLeave={() => setAt(null)}
        onBlur={() => setAt(null)}
        onKeyDown={(e) => {
          if (e.key === "ArrowRight") setAt((a) => Math.min(nX - 1, (a ?? -1) + 1));
          else if (e.key === "ArrowLeft") setAt((a) => Math.max(0, (a ?? nX) - 1));
          else return;
          e.preventDefault();
        }}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={left} x2={right} y1={ys(t)} y2={ys(t)} className={s.grid} />
            <text x={left - 8} y={ys(t)} className={s.tick} textAnchor="end" dominantBaseline="central">
              {fmtNum(t)}
            </text>
          </g>
        ))}
        {spec.x.map((x, i) =>
          i % every === 0 || i === nX - 1 ? (
            <text key={x} x={xs(i)} y={H - 8} className={s.tick} textAnchor="middle">
              {x}
            </text>
          ) : null,
        )}
        {at !== null && <line x1={xs(at)} x2={xs(at)} y1={top} y2={bottom} className={s.crosshair} />}
        {spec.series.map((se, k) => {
          const color = multi ? SERIES[k] : ACCENT;
          return (
            <g key={se.name}>
              {segments(se.values).map((d, j) => (
                <path key={j} d={d} fill="none" stroke={color} strokeWidth={2}
                  strokeLinejoin="round" strokeLinecap="round" />
              ))}
              {se.values.map((v, i) =>
                v === null ? null : (
                  <circle key={i} cx={xs(i)} cy={ys(v)} r={at === i ? 5 : 4} fill={color} className={s.ring} />
                ),
              )}
            </g>
          );
        })}
        {!collide &&
          ends.map((e) => (
            <text key={e.k} x={xs(e.i) + 10} y={e.y} className={s.value} dominantBaseline="central">
              {fmtNum(e.v)}
              {multi ? ` ${spec.series[e.k].name}` : ""}
            </text>
          ))}
      </svg>
      <Tooltip tip={tip} />
    </>
  );
}

// ---------------------------------------------------------------- entry

export default function AnswerChart({
  columns,
  rows,
  isFocus = () => false,
}: {
  columns: string[];
  rows: Cell[][];
  /** true for a row label the answer leads with (it gets the emphasis) */
  isFocus?: (label: string) => boolean;
}) {
  const spec = pickChart(columns, rows);
  const [ref, width] = useWidth<HTMLDivElement>();
  if (!spec) return null;
  const title =
    spec.kind === "line"
      ? `${pretty(spec.metric)} by ${pretty(spec.xName)}`
      : `${pretty(spec.metric)} by ${pretty(spec.labelName)}`;
  const note = spec.kind === "dot" ? "Axis does not start at zero." : null;
  return (
    <figure className={s.figure}>
      <figcaption>
        <span className={s.title}>{title}</span>
        {note && <span className={s.note}>{note}</span>}
      </figcaption>
      <div ref={ref} className={s.plot}>
        {width > 0 &&
          (spec.kind === "line" ? <Lines spec={spec} width={width} /> : <Bars spec={spec} width={width} isFocus={isFocus} />)}
      </div>
    </figure>
  );
}
