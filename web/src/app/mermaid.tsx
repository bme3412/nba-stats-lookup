"use client";

// Renders a Mermaid diagram on the client, themed to the page (paper, ink, court orange).
// The diagram source is static text written in this repo; Mermaid's strict security level
// sanitizes the SVG it returns.

import { useEffect, useId, useState } from "react";

export default function Mermaid({ chart, label }: { chart: string; label: string }) {
  const [svg, setSvg] = useState("");
  const [failed, setFailed] = useState(false);
  const id = `m${useId().replace(/[^a-zA-Z0-9]/g, "")}`;

  useEffect(() => {
    let alive = true;
    import("mermaid")
      .then(async ({ default: mermaid }) => {
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: "strict",
          theme: "base",
          fontFamily: "IBM Plex Mono, ui-monospace, monospace",
          themeVariables: {
            background: "#f5f1e8",
            primaryColor: "#fbf9f4",
            primaryTextColor: "#1c1a16",
            primaryBorderColor: "#1c1a16",
            lineColor: "#4a463e",
            secondaryColor: "#f3dccf",
            tertiaryColor: "#f5f1e8",
            clusterBkg: "#efe9dc",
            clusterBorder: "#d8d0bf",
            fontSize: "14px",
          },
          flowchart: { curve: "basis", padding: 14, htmlLabels: true },
        });
        const { svg } = await mermaid.render(id, chart);
        if (alive) setSvg(svg);
      })
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, [chart, id]);

  if (failed) return <pre>{chart}</pre>;
  return (
    <div
      role="img"
      aria-label={label}
      style={{ minHeight: svg ? undefined : 480 }}
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}
