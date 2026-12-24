import type { Metadata } from "next";
import Link from "next/link";
import { SITE_NAME } from "../site";
import s from "./how.module.css";

export const metadata: Metadata = {
  title: "How it works",
  description: "Where the data comes from, how answers are built, and how they are checked.",
  alternates: { canonical: "/how-it-works" },
  // Setting openGraph here replaces the root's, so name the shared card image again.
  openGraph: {
    title: `How it works · ${SITE_NAME}`,
    url: "/how-it-works",
    images: { url: "/opengraph-image", width: 1200, height: 630 },
  },
};

export default function HowItWorks() {
  return (
    <div className={s.shell}>
      <header className={s.masthead}>
        <Link href="/" className={s.brand}>
          <span className={s.mark} aria-hidden="true" />
          <span>{SITE_NAME}</span>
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
            <li>
              <strong>Awards</strong> (MVP, All-NBA, All-Defensive, All-Star, players of the week and month,
              champions) and each player&apos;s birthdate, height and draft pick.
            </li>
          </ul>
        </section>

        <section className={s.section}>
          <h2>What happens when you ask</h2>
          <ol>
            <li>Claude reads the table descriptions and the 18 metric definitions.</li>
            <li>
              It writes a query. Named metrics (offensive rating, pace, eFG%) come from one shared
              definitions file.
            </li>
            <li>
              A guard checks the SQL before it runs: read-only, a single SELECT, approved tables only,
              at most 200 rows, 20 seconds.
            </li>
            <li>
              Claude answers from the rows it got back.
            </li>
          </ol>
        </section>

        <section className={s.section}>
          <h2>How the numbers are checked</h2>
          <ul>
            <li>
              Every team&apos;s points, made shots, threes and offensive rebounds in every game are compared
              with the official box score. <strong>95.8–100% of games match exactly</strong>, depending on
              the season.
            </li>
            <li>
              A set of 41 test questions with known answers is run against the agent: 41 of 41 pass.
            </li>
          </ul>
        </section>

        <section className={s.section}>
          <h2>Questions answered daily</h2>
          <p>
            Some questions have their own page, recounted after every night of games with a fixed
            query instead of a fresh one from Claude: comebacks from 15 down, on/off splits for every
            team, the best five-man lineups, threes after offensive rebounds and more.{" "}
            <Link href="/q">See all of them.</Link>
          </p>
        </section>

        <section className={s.section}>
          <h2>Limits</h2>
          <ul>
            <li>
              Possessions are counted from play-by-play, not estimated from box totals, so ratings can
              differ slightly from other sites.
            </li>
            <li>
              No data before 1996-97, and nothing outside the game itself (salaries, contracts, injuries,
              award voting).
            </li>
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
