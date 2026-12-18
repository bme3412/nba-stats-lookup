import type { Metadata } from "next";
import Script from "next/script";
import { Barlow_Condensed, IBM_Plex_Mono, Newsreader } from "next/font/google";
import "./globals.css";
import { SITE_URL } from "./site";

const display = Barlow_Condensed({
  variable: "--font-display",
  subsets: ["latin"],
  weight: ["500", "600", "700"],
});

const serif = Newsreader({
  variable: "--font-serif",
  subsets: ["latin"],
});

const mono = IBM_Plex_Mono({
  variable: "--font-mono",
  subsets: ["latin"],
  weight: ["400", "500", "600"],
});

const description =
  "Ask NBA questions in plain English. Answers come from play-by-play since 1996-97 (every " +
  "possession, lineup and shot), with the SQL and box scores to check them.";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: { default: "Beyond the Box: NBA stats in plain English", template: "%s · Beyond the Box" },
  description,
  applicationName: "Beyond the Box",
  openGraph: {
    type: "website",
    siteName: "Beyond the Box",
    title: "Beyond the Box: NBA stats in plain English",
    description,
    url: "/",
  },
  twitter: { card: "summary_large_image" },
};

// Cloudflare Web Analytics (cookieless page views). Set at build time from deploy/.env;
// unset (local dev) means no beacon.
const cfBeaconToken = process.env.NEXT_PUBLIC_CF_BEACON_TOKEN;

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${display.variable} ${serif.variable} ${mono.variable}`}>
      <body>
        {children}
        {cfBeaconToken && (
          <Script
            src="https://static.cloudflareinsights.com/beacon.min.js"
            data-cf-beacon={JSON.stringify({ token: cfBeaconToken })}
            strategy="afterInteractive"
          />
        )}
      </body>
    </html>
  );
}
