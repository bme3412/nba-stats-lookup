import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { getPage, getPageIndex, longDate, type QuestionPage } from "../../pages-data";
import { SITE_NAME, SITE_URL, jsonLd } from "../../site";
import PageChart from "./page-chart";
import h from "../../how-it-works/how.module.css";
import t from "../../page.module.css";
import s from "../q.module.css";

// A question page: one question, its answer in a sentence, then the table, chart, method and
// SQL. Built daily from pages.yaml (src/pages/build.py). The whole page is static HTML, so
// crawlers that don't run JavaScript still get the answer and the table.
export const ensureStatic = "navigation";

export async function generateStaticParams() {
  const index = await getPageIndex();
  const slugs = index?.pages.map((p) => ({ slug: p.slug })) ?? [];
  // The Docker build has no API to list pages from: prerender one placeholder (a 404) and let
  // the real pages render on their first request.
  return slugs.length ? slugs : [{ slug: "-" }];
}

export async function generateMetadata({ params }: PageProps<"/q/[slug]">): Promise<Metadata> {
  const { slug } = await params;
  const page = await getPage(slug);
  if (!page) return { title: "Page not found", robots: { index: false } };
  const title = `${page.question} (${page.season})`;
  return {
    title,
    description: page.answer,
    alternates: { canonical: `/q/${page.slug}` },
    openGraph: {
      type: "article",
      title,
      description: page.answer,
      url: `/q/${page.slug}`,
      modifiedTime: page.built_at,
      images: { url: "/opengraph-image", width: 1200, height: 630 },
    },
  };
}

type Cell = string | number | boolean | null;
const GAME_ID_RE = /^\d{10}$/;

/** Decimals to show per column: a column with any fraction shows the same number for every row. */
function columnDecimals(page: QuestionPage): number[] {
  return page.columns.map((_, j) =>
    Math.max(0, ...page.rows.map((r) => {
      const v = r[j];
      if (typeof v !== "number" || Number.isInteger(v)) return 0;
      return Math.min(3, (String(v).split(".")[1] ?? "").length);
    })),
  );
}

function fmt(v: Cell, decimals: number): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "number") {
    if (decimals > 0) return v.toFixed(decimals);
    return Math.abs(v) >= 10000 ? v.toLocaleString("en-US") : String(v);
  }
  if (typeof v === "boolean") return v ? "yes" : "no";
  return String(v);
}

function structuredData(page: QuestionPage) {
  const url = `${SITE_URL}/q/${page.slug}`;
  const site = { "@type": "Organization", name: SITE_NAME, url: SITE_URL };
  return {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": "FAQPage",
        "@id": `${url}#faq`,
        url,
        dateModified: page.built_at,
        mainEntity: [{
          "@type": "Question",
          name: `${page.question} (${page.season})`,
          acceptedAnswer: { "@type": "Answer", text: page.answer, dateModified: page.built_at, url },
        }],
      },
      {
        "@type": "Dataset",
        "@id": `${url}#data`,
        name: `${page.question} (${page.season} NBA ${page.season_type.toLowerCase()})`,
        description: `${page.answer} ${page.how}`,
        url,
        dateModified: page.built_at,
        temporalCoverage: `${page.season.slice(0, 4)}-10-01/${page.through}`,
        variableMeasured: page.labels,
        measurementTechnique: page.how,
        isAccessibleForFree: true,
        creator: site,
        publisher: site,
        isBasedOn: "https://www.nba.com/stats",
      },
      {
        "@type": "BreadcrumbList",
        itemListElement: [
          { "@type": "ListItem", position: 1, name: SITE_NAME, item: SITE_URL },
          { "@type": "ListItem", position: 2, name: "Questions", item: `${SITE_URL}/q` },
          { "@type": "ListItem", position: 3, name: page.question, item: url },
        ],
      },
    ],
  };
}

export default async function Question({ params }: PageProps<"/q/[slug]">) {
  const { slug } = await params;
  const page = await getPage(slug);
  if (!page) notFound();
  const index = await getPageIndex();
  const related = (index?.pages ?? []).filter((p) => p.group === page.group && p.slug !== page.slug);
  const groupLabel = index?.groups.find((g) => g.key === page.group)?.label;
  const decimals = columnDecimals(page);
  const chartAt = (page.chart ?? []).map((c) => page.columns.indexOf(c)).filter((j) => j >= 0);
  const numeric = page.columns.map((_, j) =>
    page.rows.every((r) => r[j] === null || typeof r[j] === "number"));

  return (
    <div className={h.shell}>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonLd(structuredData(page)) }} />
      <header className={h.masthead}>
        <Link href="/" className={h.brand}>
          <span className={h.mark} aria-hidden="true" />
          <span>{SITE_NAME}</span>
        </Link>
        <Link href="/q" className={h.back}>All questions</Link>
      </header>

      <main className={h.main}>
        <article>
          <p className={h.kicker}>
            {page.season} NBA {page.season_type.toLowerCase()} · updated daily
          </p>
          <h1 className={s.title}>{page.question}</h1>
          <p className={s.answer}>{page.answer}</p>
          <p className={s.asOf}>
            Games through <time dateTime={page.through}>{longDate(page.through)}</time>. Counted from
            the play-by-play of every game; <Link href="/how-it-works">how it works</Link>.
          </p>

          {chartAt.length > 1 && (
            <PageChart
              columns={chartAt.map((j) => page.columns[j])}
              rows={page.rows.map((r) => chartAt.map((j) => r[j]))}
              focus={String(page.rows[0][0])}
            />
          )}

          <div className={t.tableWrap}>
            <table className={t.table}>
              <caption className={s.caption}>
                {page.question} {page.season} {page.season_type.toLowerCase()}, through {longDate(page.through)}.
              </caption>
              <thead>
                <tr>
                  <th scope="col" className={t.num}>#</th>
                  {page.labels.map((label, j) => (
                    <th key={page.columns[j]} scope="col" className={numeric[j] ? t.num : undefined}>
                      {label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {page.rows.map((r, i) => (
                  <tr key={i}>
                    <td className={t.num}>{i + 1}</td>
                    {r.map((v, j) => (
                      <td key={j} className={numeric[j] ? t.num : undefined}>
                        {page.columns[j] === "game_id" && typeof v === "string" && GAME_ID_RE.test(v) ? (
                          <a href={`https://www.nba.com/game/${v}/box-score`} target="_blank" rel="noopener noreferrer">
                            NBA.com
                          </a>
                        ) : (
                          fmt(v, decimals[j])
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <section className={h.section}>
            <h2>How this is counted</h2>
            <p>{page.how}</p>
            {page.caveat && <p><strong>Caveat:</strong> {page.caveat}</p>}
          </section>

          {page.metrics.length > 0 && (
            <dl className={t.defs}>
              {page.metrics.map((m) => (
                <div key={m.name} className={t.def}>
                  <dt>{m.label}</dt>
                  <dd>
                    {m.definition}
                    {m.caveat && <span className={t.caveat}> Caveat: {m.caveat}</span>}
                  </dd>
                </div>
              ))}
            </dl>
          )}

          <details className={t.sql}>
            <summary>The SQL behind this page</summary>
            <pre>{page.sql}</pre>
          </details>
        </article>

        <aside className={s.ask}>
          <h2>Ask your own question</h2>
          <p>
            This page is one fixed question. {SITE_NAME} answers any NBA question in plain English
            from the same data, back to 1996-97.
          </p>
          <Link className={s.askLink} href={page.ask ? `/?q=${encodeURIComponent(page.ask)}` : "/"}>
            {page.ask ?? "Ask a question"} <span aria-hidden="true">→</span>
          </Link>
        </aside>

        {related.length > 0 && (
          <nav className={s.related} aria-labelledby="related-title">
            <h2 id="related-title">{groupLabel ?? "Related questions"}</h2>
            <ul className={page.team ? s.teamList : undefined}>
              {related.map((p) => (
                <li key={p.slug}>
                  <Link href={`/q/${p.slug}`} title={p.team ? p.question : undefined}>
                    {p.team ?? p.question}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        )}
      </main>
    </div>
  );
}
