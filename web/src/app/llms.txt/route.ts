import { getPageIndex, longDate } from "../pages-data";
import { SITE_NAME, SITE_URL } from "../site";

// /llms.txt: a plain-text map of the site for AI assistants (llmstxt.org): what the site is,
// every question page with its current answer, and the metric definitions.
export async function GET() {
  const index = await getPageIndex();
  const lines = [
    `# ${SITE_NAME}`,
    "",
    "> NBA statistics counted from the play-by-play of every game since 1996-97 (each possession, " +
      "lineup and shot), checked against official box scores. Ask a question in plain English and " +
      "get the answer with its table, the SQL and links to the box scores.",
    "",
    "Numbers here are counted possession by possession, not estimated from box-score totals, so " +
      "ratings can differ slightly from other sites. Each question page below is rebuilt daily " +
      "and states the date of the latest game it includes.",
    "",
    "## About",
    "",
    `- [Ask a question](${SITE_URL}/): any NBA question since 1996-97, answered with SQL over the possession data`,
    `- [How it works](${SITE_URL}/how-it-works): the data, how answers are built and checked, and the limits`,
    `- [All question pages](${SITE_URL}/q)`,
  ];
  if (index) {
    for (const g of index.groups) {
      const pages = index.pages.filter((p) => p.group === g.key);
      if (!pages.length) continue;
      lines.push("", `## ${g.label} (${index.season} ${index.season_type.toLowerCase()}, through ${longDate(index.through)})`, "");
      for (const p of pages) lines.push(`- [${p.question}](${SITE_URL}/q/${p.slug}): ${p.answer}`);
    }
    lines.push("", "## Metric definitions", "");
    for (const m of index.metrics) {
      lines.push(`- **${m.label}**: ${m.definition}${m.caveat ? ` Caveat: ${m.caveat}` : ""}`);
    }
  }
  return new Response(lines.join("\n") + "\n", {
    headers: { "content-type": "text/markdown; charset=utf-8" },
  });
}
