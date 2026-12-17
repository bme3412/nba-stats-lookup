import type { Metadata } from "next";
import Link from "next/link";
import Mermaid from "../mermaid";
import s from "./how.module.css";

export const metadata: Metadata = {
  title: "How it works · Beyond the Box",
  description: "Where the data comes from, how answers are built, and how they are checked.",
};

const PIPELINE = `flowchart TD
  subgraph SRC["Sources"]
    A1["nba_data bulk play-by-play<br/>1996-97 to 2025-26"]
    A2["stats.nba.com<br/>official team + player game logs"]
    A3["cdn.nba.com live feed<br/>current season, nightly"]
  end
  A1 --> AD["Adapter<br/>older feed (to 2019-20) into the current format"]
  AD --> P["Possession parser<br/>possessions, lineups, scoreboard, shots"]
  A1 --> P
  A3 --> P
  P --> V{"Validation<br/>every team-game vs the official box"}
  A2 --> V
  V --> W[("DuckDB warehouse<br/>7.3M possessions · 6.4M shots<br/>player + team box scores")]
  M["metrics.yaml<br/>18 metric definitions"] --> AG
  Q(["Your question"]) --> AG["Claude agent<br/>reads the schema and metrics, writes SQL"]
  AG -->|"run_sql"| G["SQL guard<br/>read-only · one SELECT · allowlisted tables"]
  G --> W
  W -->|"rows"| AG
  AG --> API["API<br/>streams progress, then the answer"]
  API --> UI(["Answer · chart · table · SQL · sources"])
  classDef accent fill:#f3dccf,stroke:#c2491b,color:#1c1a16
  class Q,UI accent`;

export default function HowItWorks() {
  return (
    <div className={s.shell}>
      <header className={s.masthead}>
        <Link href="/" className={s.brand}>
          <span className={s.mark} aria-hidden="true" />
          <span>Beyond the Box</span>
        </Link>
        <Link href="/" className={s.back}>
          <span aria-hidden="true">⌂</span> Home
        </Link>
      </header>

      <main className={s.main}>
        <p className={s.kicker}>How it works</p>
        <h1 className={s.title}>Plain-English questions, answered with SQL over every NBA possession since 1996-97.</h1>

        <p className={s.lede}>
          You ask a question. Claude reads the warehouse&apos;s schema and metric definitions, writes a SQL
          query, runs it, and answers from the rows it gets back. Every answer shows its table, a chart,
          the exact SQL, the definition of each metric it used, and links to the NBA.com box scores of
          the games it rests on.
        </p>

        <figure className={s.figure}>
          <Mermaid
            chart={PIPELINE}
            label="Pipeline: bulk play-by-play, official game logs and the live feed are parsed into possessions, validated against official box scores and loaded into a DuckDB warehouse; the Claude agent writes guarded SQL against it and the API streams the answer to this page."
          />
          <figcaption>From raw play-by-play to an answer on this page.</figcaption>
        </figure>

        <section className={s.section}>
          <h2>The data</h2>
          <ul>
            <li>
              <strong>31 seasons</strong>, 1996-97 (the start of NBA play-by-play) through the current
              2026-27 season, regular season and playoffs.
            </li>
            <li>
              <strong>7.3 million possessions</strong>, each with the five players on the floor for both
              teams, how it started and ended, the score, and every shot, rebound and turnover in it.
            </li>
            <li>
              <strong>6.4 million shots</strong> with shooter, assister, location and, when it followed an
              offensive rebound, who grabbed the rebound.
            </li>
            <li>
              <strong>Official box scores</strong> for every team and player in every game.
            </li>
          </ul>
          <p>
            Seasons from 2020-21 on come from the same feed the NBA&apos;s live game pages use. Older
            seasons come from an earlier version of the NBA&apos;s play-by-play, translated into the same
            format so one parser builds every season the same way.
          </p>
        </section>

        <section className={s.section}>
          <h2>What happens when you ask</h2>
          <ol>
            <li>Claude reads the table descriptions and the 18 metric definitions.</li>
            <li>
              It writes a query. Named metrics (offensive rating, pace, eFG%) come from one shared
              definitions file, never from a formula improvised for the question.
            </li>
            <li>
              A guard checks the SQL before it runs: read-only, a single SELECT, approved tables only,
              at most 200 rows, 20 seconds.
            </li>
            <li>
              Claude answers from the rows it got back. No season named means the current season; no
              season type means the regular season, and the answer says so.
            </li>
          </ol>
        </section>

        <section className={s.section}>
          <h2>How the numbers are checked</h2>
          <ul>
            <li>
              Every team&apos;s points, made shots, threes and offensive rebounds in every game are compared
              with the official box score. <strong>95.8–100% of games match exactly</strong>, depending on
              the season, and no difference traces back to the parser.
            </li>
            <li>
              The remaining differences are documented: mostly official stat corrections that never reached
              the play-by-play feed, and, before 2020-21, events the older feed logged out of order.
            </li>
            <li>
              Team metrics stay within 0.1 of the official box across all 922 team-seasons.
            </li>
            <li>
              A set of 41 test questions with known answers is run against the agent: 41 of 41 pass.
            </li>
          </ul>
        </section>

        <section className={s.section}>
          <h2>Limits</h2>
          <ul>
            <li>
              Possessions are counted from play-by-play, not estimated from box totals, so ratings can
              differ slightly from other sites.
            </li>
            <li>No data before 1996-97, and nothing outside the game itself (salaries, contracts, injuries).</li>
            <li>
              Before 2020-21 the feed has no fast-break or second-chance tags on shots, and scores inside a
              single possession (mid free-throw trip) are not stored.
            </li>
          </ul>
        </section>
      </main>
    </div>
  );
}
