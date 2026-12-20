import type { MetadataRoute } from "next";
import { SITE_URL } from "./site";

// Search and AI crawlers are welcome on every page; the API is not for crawling (each
// question there costs money). The AI crawlers are named so the stance is explicit: both the
// ones that fetch pages to answer a user (ChatGPT-User, Claude-User, Perplexity-User) and the
// ones that index or train (GPTBot, ClaudeBot, Google-Extended, ...).
const AI_CRAWLERS = [
  "GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-User", "Claude-SearchBot",
  "PerplexityBot", "Perplexity-User", "Google-Extended", "Applebot-Extended", "CCBot",
  "Amazonbot", "meta-externalagent",
];

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      { userAgent: "*", allow: "/", disallow: "/api/" },
      { userAgent: AI_CRAWLERS, allow: "/", disallow: "/api/" },
    ],
    sitemap: `${SITE_URL}/sitemap.xml`,
  };
}
