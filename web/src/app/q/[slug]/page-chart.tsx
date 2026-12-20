"use client";

import AnswerChart from "../../chart";

type Cell = string | number | boolean | null;

/** The answer chart with the leading row emphasized (a function prop can't cross from the server). */
export default function PageChart({ columns, rows, focus }: { columns: string[]; rows: Cell[][]; focus: string }) {
  return <AnswerChart columns={columns} rows={rows} isFocus={(label) => label === focus} />;
}
