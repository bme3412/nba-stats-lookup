// Public address and name of the site: canonical URLs, sitemap, social cards, structured data.
export const SITE_URL = "https://beyond-the-boxscore.com";
// One name everywhere (it matches the domain), so search and AI engines see one entity.
export const SITE_NAME = "Beyond the Boxscore";

/** JSON-LD for a <script type="application/ld+json">, safe to inline. */
export function jsonLd(data: unknown): string {
  return JSON.stringify(data).replace(/</g, "\\u003c");
}
