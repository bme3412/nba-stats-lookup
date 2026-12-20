import type { Metadata } from "next";
import Link from "next/link";
import { getPageIndex, longDate } from "../pages-data";
import { SITE_NAME } from "../site";
import h from "../how-it-works/how.module.css";
import s from "./q.module.css";

const description =
  "NBA questions that box scores can't answer, updated daily from the play-by-play: comebacks, " +
  "on/off splits, lineups, second-chance threes and possession-based ratings.";

export const metadata: Metadata = {
  title: "NBA questions answered daily",
  description,
  alternates: { canonical: "/q" },
  openGraph: {
    title: `NBA questions answered daily · ${SITE_NAME}`,
    description,
    url: "/q",
    images: { url: "/opengraph-image", width: 1200, height: 630 },
  },
};

export default async function Questions() {
  const index = await getPageIndex();
  return (
    <div className={h.shell}>
      <header className={h.masthead}>
        <Link href="/" className={h.brand}>
          <span className={h.mark} aria-hidden="true" />
          <span>{SITE_NAME}</span>
        </Link>
        <Link href="/" className={h.back}>
          <span aria-hidden="true">⌂</span> Home
        </Link>
      </header>

      <main className={h.main}>
        <p className={h.kicker}>Updated daily</p>
        <h1 className={h.title}>NBA questions the box score can&apos;t answer.</h1>
        <p className={h.lede}>
          {index
            ? `Each page is one question about the ${index.season} season, answered from the play-by-play of every game through ${longDate(index.through)}, with the table, the method and the SQL.`
            : "These pages are being rebuilt. Check back in a few minutes."}{" "}
          Have a different question? <Link href="/">Ask it in plain English.</Link>
        </p>

        {index?.groups.map((g) => {
          const pages = index.pages.filter((p) => p.group === g.key);
          if (!pages.length) return null;
          return (
            <section key={g.key} className={s.group}>
              <h2>{g.label}</h2>
              <ul>
                {pages.map((p) => (
                  <li key={p.slug}>
                    <Link href={`/q/${p.slug}`}>{p.question}</Link>
                    <p>{p.answer}</p>
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
      </main>
    </div>
  );
}
