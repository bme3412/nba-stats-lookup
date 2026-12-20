// Server-side reads of the question pages (/q/<slug>) from the API (src/api/server.py,
// /api/pages). The pages are built once a day (src/pages/build.py), so results are cached
// and refreshed in the background; a miss (API down, unknown slug) is retried soon.

import { cacheLife } from "next/cache";

// In deploy/ the web container reaches the API by service name; locally it is on localhost.
const API = process.env.API_INTERNAL_URL || "http://127.0.0.1:8000";

type Cell = string | number | boolean | null;
export type MetricDef = { name: string; label: string; definition: string; caveat?: string | null };

export type PageSummary = {
  slug: string;
  group: string;
  question: string;
  answer: string;
  team: string | null; // tricode on a per-team page
};

export type PageIndex = {
  season: string;
  season_type: string;
  through: string; // date of the latest game, YYYY-MM-DD
  built_at: string;
  groups: { key: string; label: string }[];
  pages: PageSummary[];
  metrics: MetricDef[];
};

export type QuestionPage = PageSummary & {
  how: string;
  caveat: string | null;
  season: string;
  season_type: string;
  through: string;
  built_at: string;
  columns: string[];
  labels: string[];
  rows: Cell[][];
  sql: string;
  metrics: MetricDef[];
  ask: string | null;
  chart: string[] | null; // columns to chart (label first); null: table only
};

// Cache lifetimes in seconds: pages change once a day; a miss is retried within a minute.
export const FRESH = { stale: 300, revalidate: 900, expire: 86400 };
export const RETRY = { stale: 30, revalidate: 60, expire: 300 };

async function load<T>(path: string): Promise<T | null> {
  try {
    const r = await fetch(`${API}${path}`);
    return r.ok ? ((await r.json()) as T) : null;
  } catch {
    return null;
  }
}

/** Every question page (slug, question, answer sentence); null when the API can't be read. */
export async function getPageIndex(): Promise<PageIndex | null> {
  "use cache";
  const index = await load<PageIndex>("/api/pages");
  cacheLife(index ? FRESH : RETRY);
  return index;
}

/** One question page; null when there is no such page (or the API can't be read). */
export async function getPage(slug: string): Promise<QuestionPage | null> {
  "use cache";
  const page = /^[a-z0-9-]+$/.test(slug) ? await load<QuestionPage>(`/api/pages/${slug}`) : null;
  cacheLife(page ? FRESH : RETRY);
  return page;
}

/** "2026-12-19" -> "December 19, 2026" */
export function longDate(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  const months = ["January", "February", "March", "April", "May", "June", "July", "August",
    "September", "October", "November", "December"];
  return `${months[m - 1]} ${d}, ${y}`;
}
