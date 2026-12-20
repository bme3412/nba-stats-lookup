import { ImageResponse } from "next/og";
import { SITE_NAME } from "./site";

// Social card for every page (X, LinkedIn, Slack, iMessage). Colors from globals.css.
export const alt = `${SITE_NAME}: ask NBA questions in plain English`;
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

const paper = "#f5f1e8";
const ink = "#1c1a16";
const soft = "#4a463e";
const accent = "#c2491b";

export default function Image() {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%", height: "100%", display: "flex", flexDirection: "column",
          justifyContent: "space-between", background: paper, color: ink, padding: "72px 80px",
          borderBottom: `18px solid ${accent}`,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 22 }}>
          <div
            style={{
              width: 56, height: 56, borderRadius: 28, background: accent,
              border: `3px solid ${ink}`, display: "flex", position: "relative",
            }}
          >
            <div style={{ position: "absolute", left: 24, top: 0, width: 3, height: 50, background: ink }} />
            <div style={{ position: "absolute", top: 24, left: 0, height: 3, width: 50, background: ink }} />
          </div>
          <div style={{ fontSize: 40, fontWeight: 700, letterSpacing: 1 }}>{SITE_NAME.toUpperCase()}</div>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 24 }}>
          <div style={{ fontSize: 76, fontWeight: 700, lineHeight: 1.05, maxWidth: 1000 }}>
            Ask NBA questions in plain English.
          </div>
          <div style={{ fontSize: 34, color: soft, lineHeight: 1.3, maxWidth: 1000 }}>
            {"Answers from every possession, lineup and shot since 1996\u201197, with the SQL and box scores to check them."}
          </div>
        </div>
        <div style={{ fontSize: 28, color: accent, fontWeight: 700 }}>beyond-the-boxscore.com</div>
      </div>
    ),
    size,
  );
}
