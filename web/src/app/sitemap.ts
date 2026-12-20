import type { MetadataRoute } from "next";
import { cacheLife } from "next/cache";
import { FRESH, RETRY, getPageIndex } from "./pages-data";
import { SITE_URL } from "./site";

// The question pages are listed from the API, so a new page in pages.yaml shows up here after
// the next daily build without a deploy.
export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  "use cache";
  const index = await getPageIndex();
  cacheLife(index ? FRESH : RETRY);
  const built = index?.built_at;
  return [
    { url: SITE_URL, changeFrequency: "daily", priority: 1 },
    { url: `${SITE_URL}/q`, lastModified: built, changeFrequency: "daily", priority: 0.8 },
    ...(index?.pages ?? []).map((p) => ({
      url: `${SITE_URL}/q/${p.slug}`,
      lastModified: built,
      changeFrequency: "daily" as const,
      priority: p.team ? 0.6 : 0.8,
    })),
    { url: `${SITE_URL}/how-it-works`, changeFrequency: "monthly", priority: 0.5 },
  ];
}
