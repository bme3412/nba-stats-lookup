"use client";

// Half-court shot chart: one court per series (player or team), hexagons sized by attempts
// and colored by FG%, with zone totals under each court. Data comes binned from the API
// (src/agent/shotchart.py); coordinates are tenths of a foot, hoop at (0, 0), baseline at
// y = -47.5, half court at y = 422.5. The hoop is drawn at the top.

import { useState } from "react";
import s from "./shotchart.module.css";

export type ShotChartData = {
  hex_radius: number;
  excluded: number;
  series: {
    name: string;
    att: number;
    made: number;
    hexes: [number, number, number, number][]; // cx, cy, attempts, makes
    zones: { zone: string; att: number; made: number }[];
  }[];
};

// Sequential, one hue, light -> dark with FG% (25% .. 65%).
const RAMP = ["#f3cdb8", "#eba47f", "#dc7a4e", "#c2491b", "#8c300e"];
const LO = 0.25;
const HI = 0.65;
const color = (p: number) =>
  RAMP[Math.min(RAMP.length - 1, Math.max(0, Math.floor(((p - LO) / (HI - LO)) * RAMP.length)))];

const MIN_ATT = 5; // fewer attempts: no FG% color (a 2-for-2 cell is noise, not a hot spot)
const THIN = "#d9d1c2";

const pct = (m: number, a: number) => (a ? `${((100 * m) / a).toFixed(1)}%` : "–");

function hexPath(cx: number, cy: number, r: number): string {
  let d = "";
  for (let i = 0; i < 6; i++) {
    const a = (Math.PI / 180) * (60 * i - 30); // pointy-top
    d += `${i ? "L" : "M"}${(cx + r * Math.cos(a)).toFixed(1)},${(cy + r * Math.sin(a)).toFixed(1)}`;
  }
  return d + "Z";
}

function Court() {
  return (
    <g className={s.lines}>
      <rect x={-250} y={-47.5} width={500} height={470} />
      <rect x={-80} y={-47.5} width={160} height={190} />
      <circle cx={0} cy={142.5} r={60} />
      <path d="M -40 0 A 40 40 0 0 0 40 0" />
      <path d="M -220 -47.5 L -220 89.5 A 237.5 237.5 0 0 0 220 89.5 L 220 -47.5" />
      <path d="M -60 422.5 A 60 60 0 0 1 60 422.5" />
      <line x1={-30} x2={30} y1={-7.5} y2={-7.5} className={s.board} />
      <circle cx={0} cy={0} r={7.5} className={s.hoop} />
    </g>
  );
}

function OneCourt({ series, maxAtt, r }: { series: ShotChartData["series"][number]; maxAtt: number; r: number }) {
  const [hover, setHover] = useState<number | null>(null);
  const h = hover === null ? null : series.hexes[hover];
  return (
    <figure className={s.one}>
      <figcaption>
        <strong>{series.name}</strong>
        <span>
          {series.made.toLocaleString("en-US")}/{series.att.toLocaleString("en-US")} · {pct(series.made, series.att)}
        </span>
      </figcaption>
      <div className={s.courtWrap}>
        <svg viewBox="-252 -50 504 475" role="img"
          aria-label={`${series.name} shot chart: ${series.zones
            .filter((z) => z.att)
            .map((z) => `${z.zone} ${z.made} of ${z.att}, ${pct(z.made, z.att)}`)
            .join("; ")}`}>
          <Court />
          {series.hexes.map(([cx, cy, att, mk], i) => {
            if (mk === 0) return null; // no makes from this spot: nothing to draw
            const size = Math.max(0.3, Math.sqrt(att / maxAtt));
            return (
              <path key={i} d={hexPath(cx, cy, r * 0.97 * size)}
                fill={att >= MIN_ATT ? color(mk / att) : THIN}
                className={s.hex} data-dim={hover !== null && hover !== i ? "" : undefined}
                onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(null)} />
            );
          })}
        </svg>
        {h && (
          <div className={s.tip} role="status">
            <strong>{pct(h[3], h[2])}</strong> {h[3]}/{h[2]} from here ·{" "}
            {(Math.hypot(h[0], h[1]) / 10).toFixed(0)} ft
          </div>
        )}
      </div>
      <table className={s.zones}>
        <tbody>
          {series.zones.filter((z) => z.att).map((z) => (
            <tr key={z.zone}>
              <th scope="row">{z.zone}</th>
              <td>{z.made}/{z.att}</td>
              <td className={s.zpct}>{pct(z.made, z.att)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}

export default function ShotChart({ data }: { data: ShotChartData }) {
  if (!data.series.length) return null;
  // one size scale across courts, so two players' volumes compare directly
  const maxAtt = Math.max(...data.series.flatMap((x) => x.hexes.map((hx) => hx[2])), 1);
  return (
    <section className={s.chart} aria-label="Shot chart">
      <div className={s.head}>
        <span className={s.title}>Shot chart</span>
        <span className={s.legend}>
          FG%
          {RAMP.map((c, i) => (
            <span key={c} className={s.swatch} style={{ background: c }}
              title={`${Math.round((LO + (i * (HI - LO)) / RAMP.length) * 100)}%+`} />
          ))}
          {Math.round(LO * 100)}% → {Math.round(HI * 100)}%+ ·{" "}
          <span className={s.swatch} style={{ background: THIN }} /> under {MIN_ATT} attempts · size = attempts · spots with no makes not drawn
        </span>
      </div>
      <div className={s.courts} data-n={data.series.length}>
        {data.series.map((x) => (
          <OneCourt key={x.name} series={x} maxAtt={maxAtt} r={data.hex_radius} />
        ))}
      </div>
      {data.excluded > 0 && (
        <p className={s.note}>
          {data.excluded.toLocaleString("en-US")} shot{data.excluded === 1 ? "" : "s"} from beyond half court or
          without a location not drawn.
        </p>
      )}
    </section>
  );
}
