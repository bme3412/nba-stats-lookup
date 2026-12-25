// PostHog: cookieless visitor analytics. Off unless NEXT_PUBLIC_POSTHOG_KEY is set at build
// time (deploy/.env), so local development sends nothing.
//
// Never send question or answer text: events carry only the fields in `Events`, and `cleanUrl`
// drops the ?q= question from every URL PostHog records on its own.
import posthog from "posthog-js";

const KEY = process.env.NEXT_PUBLIC_POSTHOG_KEY;
const HOST = process.env.NEXT_PUBLIC_POSTHOG_HOST || "https://us.i.posthog.com";

export type FailReason = "limit" | "access" | "network" | "server";

type Events = {
  question_asked: { source: "typed" | "example"; follow_up: boolean; tags: number };
  answer_shown: { seconds: number; rows: number; shot_chart: boolean };
  answer_failed: { reason: Exclude<FailReason, "limit">; seconds: number };
  limit_reached: Record<string, never>;
};

/** Drop the `q` parameter from a URL; anything that is not a URL with one is returned as is. */
function cleanUrl(v: unknown): unknown {
  if (typeof v !== "string" || !/^https?:\/\/[^?#]*\?/.test(v)) return v;
  try {
    const u = new URL(v);
    if (!u.searchParams.has("q")) return v;
    u.searchParams.delete("q");
    return u.toString();
  } catch {
    return v;
  }
}

function cleanUrls(props: Record<string, unknown> | undefined): void {
  for (const k in props) props[k] = cleanUrl(props[k]);
}

/** Called once, from src/instrumentation-client.ts. */
export function initAnalytics(): void {
  if (!KEY) return;
  try {
    posthog.init(KEY, {
      api_host: HOST,
      defaults: "2026-08-30", // page views on client-side navigation too
      // No cookies or browser storage. The PostHog project must have cookieless mode turned
      // on as well, or it discards every event.
      cookieless_mode: "always",
      person_profiles: "never",
      // Only page views, page leaves and the events above
      autocapture: false,
      rageclick: false,
      capture_dead_clicks: false,
      capture_heatmaps: false,
      capture_exceptions: false,
      capture_performance: false,
      disable_session_recording: true,
      disable_surveys: true,
      advanced_disable_flags: true,
      disable_external_dependency_loading: true,
      before_send: (event) => {
        if (event) {
          cleanUrls(event.properties);
          cleanUrls(event.$set);
          cleanUrls(event.$set_once);
        }
        return event;
      },
    });
  } catch {
    /* analytics must never break the page */
  }
}

export function track<E extends keyof Events>(event: E, props: Events[E]): void {
  if (!KEY) return;
  try {
    posthog.capture(event, props);
  } catch {
    /* analytics must never break the page */
  }
}
