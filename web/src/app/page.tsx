import type { Metadata } from "next";
import Desk from "./desk";
import { getPageIndex } from "./pages-data";
import { SITE_NAME, SITE_URL, jsonLd } from "./site";

export const metadata: Metadata = { alternates: { canonical: "/" } };

const structuredData = {
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "WebSite",
      "@id": `${SITE_URL}/#site`,
      name: SITE_NAME,
      alternateName: "Beyond the Box",
      url: SITE_URL,
    },
    {
      "@type": "WebApplication",
      "@id": `${SITE_URL}/#app`,
      name: SITE_NAME,
      url: SITE_URL,
      applicationCategory: "SportsApplication",
      operatingSystem: "Any (web browser)",
      description:
        "Ask NBA questions in plain English. Answers are computed with SQL over the play-by-play " +
        "of every game since 1996-97 (each possession, lineup and shot) and come with the table, " +
        "the SQL and links to the box scores.",
      offers: { "@type": "Offer", price: "0", priceCurrency: "USD" },
      isAccessibleForFree: true,
    },
  ],
};

export default async function Home() {
  // The daily question pages, linked from the start screen (in the HTML, for crawlers too).
  const index = await getPageIndex();
  const questions = (index?.pages ?? []).map(({ slug, group, question, team }) => ({
    slug, group, question, team,
  }));
  return (
    <>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonLd(structuredData) }} />
      <Desk questions={questions} />
    </>
  );
}
