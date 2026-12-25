"use client";

import Link from "next/link";
import { Fragment, useEffect, useRef, useState } from "react";
import {
  AccessError, Answer, Mention, Meta, SIGIL, askStream, getAccess, getMeta, resetSession, setCode,
} from "./api";
import { FailReason, track } from "./analytics";
import Composer from "./composer";
import AnswerChart from "./chart";
import ShotChart from "./shotchart";
import { SITE_NAME } from "./site";
import s from "./page.module.css";

type Step = { label: string; at: number };
type Turn = {
  id: number;
  question: string;
  mentions: Mention[];
  startedAt: number;
  steps: Step[];
  status: "pending" | "done" | "error";
  answer?: Answer;
  error?: string;
  finishedAt?: number;
};

// Example questions. Tagged ones carry the exact ids a pick from the @ / # list would.
const BOS: Mention = { kind: "team", id: "BOS", name: "Boston Celtics" };
const DEN: Mention = { kind: "team", id: "DEN", name: "Denver Nuggets" };
const CHI: Mention = { kind: "team", id: "CHI", name: "Chicago Bulls" };
const JOKIC: Mention = { kind: "player", id: "203999", name: "Nikola Jokić" };
const CURRY: Mention = { kind: "player", id: "201939", name: "Stephen Curry" };
const ALLEN: Mention = { kind: "player", id: "951", name: "Ray Allen" };
const EXAMPLES: { text: string; mentions: Mention[] }[] = [
  { text: "Compare the 2023-24 @Boston Celtics to the 2007-08 @Boston Celtics.", mentions: [BOS] },
  { text: "Who are the top 5 MVP candidates?", mentions: [] },
  { text: "How much does the @Denver Nuggets' offensive rating drop when #Nikola Jokić sits this season?",
    mentions: [DEN, JOKIC] },
  { text: "Which teams have come back from 15+ down in the first half to win most often this season?",
    mentions: [] },
  { text: "Where did #Stephen Curry and #Ray Allen take their threes, and how well did each shoot from each spot?",
    mentions: [CURRY, ALLEN] },
  { text: "How does the 1996-97 @Chicago Bulls' net rating rank among every team since?", mentions: [CHI] },
];

/** Wall-clock stamp for event handlers (kept out of render). */
const stamp = () => Date.now();

function clock(ms: number): string {
  const t = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
}

function shortDate(iso: string): string {
  const d = new Date(`${iso.slice(0, 10)}T12:00:00`);
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

/** Paragraphs and **bold**: the only markdown the agent's short replies use. */
function Prose({ text }: { text: string }) {
  return (
    <>
      {text.split(/\n{2,}/).map((para, i) => (
        <p key={i}>
          {para.split(/(\*\*[^*]+\*\*)/g).map((part, j) =>
            part.startsWith("**") && part.endsWith("**") && part.length > 4 ? (
              <strong key={j}>{part.slice(2, -2)}</strong>
            ) : (
              <Fragment key={j}>{part}</Fragment>
            ),
          )}
        </p>
      ))}
    </>
  );
}

type Team = Meta["teams"][number];
const SHARED_CITIES = new Set(["Los Angeles", "New York"]);

/** Tricodes of the teams named in the answer's first sentence (its lead). */
function leadTeams(text: string, teams: Team[]): Set<string> {
  const first = text.split(/(?<=[.!?])\s/)[0] ?? "";
  const out = new Set<string>();
  for (const tm of teams) {
    const names = [tm.full_name, tm.nickname, ...(SHARED_CITIES.has(tm.city) ? [] : [tm.city])];
    const esc = (x: string) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const byName = new RegExp(`(?<![\\w])(${names.map(esc).join("|")})(?![\\w])`, "i");
    const byCode = new RegExp(`(?<![\\w])${tm.team}(?![\\w])`);
    if (byName.test(first) || byCode.test(first)) out.add(tm.team);
  }
  return out;
}

/** Map a result-table label (tricode, full name, city or nickname) to a tricode. */
function toTricode(label: string, teams: Team[]): string | null {
  // "CHI 1996-97" (a cross-season ranking) -> "CHI"
  const l = label.trim().toLowerCase().replace(/\s+\d{4}-\d{2}$/, "");
  const tm = teams.find(
    (x) => [x.team, x.full_name, x.nickname, x.city].some((n) => n.toLowerCase() === l),
  );
  return tm ? tm.team : null;
}

function fmt(v: unknown): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "number") {
    if (Number.isInteger(v)) return Math.abs(v) >= 10000 ? v.toLocaleString("en-US") : String(v);
    return String(v);
  }
  if (typeof v === "boolean") return v ? "yes" : "no";
  return String(v);
}

const GAME_ID_RE = /^\d{10}$/;

/** The question with its @tags highlighted. */
function Tagged({ text, mentions }: { text: string; mentions: Mention[] }) {
  if (!mentions.length) return <>{text}</>;
  const kindOf = new Map(mentions.map((m) => [`${SIGIL[m.kind]}${m.name}`, m.kind]));
  const names = [...kindOf.keys()].sort((a, b) => b.length - a.length);
  const esc = (x: string) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const parts = text.split(new RegExp(`(${names.map(esc).join("|")})`));
  return (
    <>
      {parts.map((p, i) =>
        kindOf.has(p) ? (
          <span key={i} className={kindOf.get(p) === "team" ? s.tagTeam : s.tagPlayer}>
            {p}
          </span>
        ) : (
          <Fragment key={i}>{p}</Fragment>
        ),
      )}
    </>
  );
}

function Sources({ a }: { a: Answer }) {
  const src = a.sources;
  if (!src || src.games.length === 0) return null;
  const pbp = src.kind === "play_by_play";
  return (
    <section className={s.sources} aria-label="Sources">
      <h3>
        Sources
        <span>
          {src.total} game{src.total === 1 ? "" : "s"} · NBA.com {pbp ? "play-by-play" : "box scores"}
        </span>
      </h3>
      {pbp && (
        <p className={s.sourcesNote}>
          This number is calculated from play-by-play, so it does not appear on a box score.
        </p>
      )}
      <ol>
        {src.games.map((g) => {
          const homeWon = g.home_pts > g.away_pts;
          return (
            <li key={g.game_id}>
              <span className={s.srcDate}>{shortDate(g.date)}</span>
              <span className={s.srcGame}>
                <span className={homeWon ? undefined : s.won}>{g.away_team} {g.away_pts}</span>
                {" @ "}
                <span className={homeWon ? s.won : undefined}>{g.home_team} {g.home_pts}</span>
                {g.season_type === "Playoffs" && <span className={s.srcTag}>Playoffs</span>}
              </span>
              <a href={g.url} target="_blank" rel="noopener noreferrer">
                {pbp ? "Play-by-play" : "Box score"} ↗
              </a>
            </li>
          );
        })}
      </ol>
      {src.total > src.games.length && (
        <p className={s.sourcesNote}>… and {src.total - src.games.length} more games</p>
      )}
    </section>
  );
}

function ResultTable({ a }: { a: Answer }) {
  if (!a.columns.length) return null;
  const numeric = a.columns.map((_, j) =>
    a.rows.length > 0 && a.rows.every((r) => r[j] === null || typeof r[j] === "number"),
  );
  return (
    <div className={s.tableWrap}>
      <table className={s.table}>
        <thead>
          <tr>
            {a.columns.map((c, j) => (
              <th key={c + j} className={numeric[j] ? s.num : undefined} scope="col">
                {c.replace(/_/g, " ")}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {a.rows.map((r, i) => (
            <tr key={i}>
              {r.map((v, j) => (
                <td key={j} className={numeric[j] ? s.num : undefined}>
                  {a.columns[j].toLowerCase() === "game_id" && typeof v === "string" && GAME_ID_RE.test(v) ? (
                    <a href={`https://www.nba.com/game/${v}/box-score`} target="_blank" rel="noopener noreferrer">
                      {v}
                    </a>
                  ) : (
                    fmt(v)
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <div className={s.tableFoot}>
        {a.rows.length} row{a.rows.length === 1 ? "" : "s"}
        {a.truncated ? " (truncated at the 200-row limit)" : ""}
      </div>
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className={s.copy}
      onClick={() => {
        navigator.clipboard.writeText(text).then(() => {
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        });
      }}
    >
      {done ? "Copied" : "Copy SQL"}
    </button>
  );
}

function PlayByPlay({ turn, now }: { turn: Turn; now: number }) {
  const end = turn.finishedAt ?? now;
  return (
    <ol className={s.pbp} aria-live="polite">
      {turn.steps.map((st, i) => (
        <li key={i} className={i === turn.steps.length - 1 && turn.status === "pending" ? s.live : undefined}>
          <span className={s.pbpClock}>{clock(st.at - turn.startedAt)}</span>
          <span>{st.label}</span>
        </li>
      ))}
      {turn.status === "pending" && (
        <li className={s.pbpTotal}>
          <span className={s.pbpClock}>{clock(end - turn.startedAt)}</span>
          <span className={s.dots} aria-hidden="true" />
        </li>
      )}
    </ol>
  );
}

function TurnView({ turn, now, teams }: { turn: Turn; now: number; teams: Team[] }) {
  const a = turn.answer;
  const failed = a ? a.all_queries.filter((q) => q.error) : [];
  const lead = a ? leadTeams(a.answer, teams) : new Set<string>();
  return (
    <article className={s.turn}>
      <h2 className={s.question}>
        <Tagged text={turn.question} mentions={turn.mentions} />
      </h2>
      {turn.mentions.length > 0 && (
        <p className={s.resolved}>
          {turn.mentions.map((m, i) => (
            <span key={m.kind + m.id}>
              {i > 0 && " · "}
              <span className={m.kind === "team" ? s.tagTeam : s.tagPlayer}>
                {SIGIL[m.kind]}
                {m.name}
              </span>{" "}
              → {m.kind === "team" ? m.id : `player ${m.id}`}
            </span>
          ))}
          <span className={s.resolvedNote}> exact ids sent with the question</span>
        </p>
      )}

      {turn.status === "pending" && <PlayByPlay turn={turn} now={now} />}

      {turn.status === "error" && (
        <div className={s.error} role="alert">
          {turn.error}
        </div>
      )}

      {a && (
        <>
          <div className={s.answer}>
            <Prose text={a.answer} />
          </div>

          {a.notes.length > 0 && (
            <ul className={s.notes}>
              {a.notes.map((n, i) => (
                <li key={i}>{n}</li>
              ))}
            </ul>
          )}

          {a.shot_chart ? (
            <ShotChart data={a.shot_chart} />
          ) : (
            <AnswerChart
              columns={a.columns}
              rows={a.rows}
              isFocus={(label) => {
                const code = toTricode(label, teams);
                return code !== null && lead.has(code);
              }}
            />
          )}

          <ResultTable a={a} />

          <Sources a={a} />

          {a.metrics.length > 0 && (
            <dl className={s.defs}>
              {a.metrics.map((m) => (
                <div key={m.name} className={s.def}>
                  <dt>{m.label}</dt>
                  <dd>
                    {m.definition}
                    {m.caveat && <span className={s.caveat}> Caveat: {m.caveat}</span>}
                  </dd>
                </div>
              ))}
            </dl>
          )}

          {a.sql && (
            <details className={s.sql}>
              <summary>
                SQL
                <span className={s.sqlMeta}>
                  {a.all_queries.length} quer{a.all_queries.length === 1 ? "y" : "ies"}
                  {failed.length ? `, ${failed.length} rejected` : ""}
                  {" · "}
                  {clock((turn.finishedAt ?? turn.startedAt) - turn.startedAt)}
                </span>
              </summary>
              <CopyButton text={a.sql} />
              <pre>{a.sql}</pre>
            </details>
          )}

        </>
      )}
    </article>
  );
}

/** 7_270_730 -> "7.3M" */
function compact(n: number): string {
  return n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}K` : String(n);
}

/** What is in the warehouse, on the start screen. Figures come from the API. */
function DataFacts({ meta, first }: { meta: Meta; first?: string }) {
  const z = meta.sizes;
  const facts = [
    {
      big: String(z.seasons),
      label: "seasons",
      text: `${first ?? "1996-97"} (the start of NBA play-by-play) through the current ${meta.current_season} season, regular season and playoffs.`,
    },
    {
      big: compact(z.possessions),
      label: "possessions",
      text: "Each with the five players on the floor for both teams, how it started and ended, the score, and every shot, rebound and turnover in it.",
    },
    {
      big: compact(z.shots),
      label: "shots",
      text: "With shooter, assister, location and, when it followed an offensive rebound, who grabbed the rebound.",
    },
    {
      big: "Every",
      label: "box score",
      text: "Official box scores for every team and player in every game.",
    },
  ];
  return (
    <section className={s.facts} aria-labelledby="facts-title">
      <h2 id="facts-title" className={s.factsTitle}>The data</h2>
      <dl className={s.factGrid}>
        {facts.map((f) => (
          <div key={f.label} className={s.fact}>
            <dt>
              <span className={s.factBig}>{f.big}</span> <span className={s.factLabel}>{f.label}</span>
            </dt>
            <dd>{f.text}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** Asks for an access code when the API requires one, and checks it before saving it. */
function CodeGate({ onAccepted }: { onAccepted: () => void }) {
  const [code, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  return (
    <div className={s.shell}>
      <header className={s.masthead}>
        <div className={s.brand}>
          <span className={s.mark} aria-hidden="true" />
          <span className={s.brandText}>{SITE_NAME}</span>
        </div>
      </header>
      <main className={s.gate}>
        <h1 className={s.gateTitle}>Enter your access code</h1>
        <p className={s.gateText}>This app is shared by invitation. Your code was sent to you with the link.</p>
        <form
          className={s.gateForm}
          onSubmit={async (e) => {
            e.preventDefault();
            setChecking(true);
            setError(null);
            setCode(code.trim());
            try {
              await getAccess();
              onAccepted();
            } catch (err) {
              setCode("");
              setError(err instanceof AccessError ? "That code wasn't accepted." : "Can't reach the server right now.");
            } finally {
              setChecking(false);
            }
          }}
        >
          <label htmlFor="code" className={s.srOnly}>
            Access code
          </label>
          <input id="code" type="password" autoComplete="off" autoFocus value={code}
            onChange={(e) => setDraft(e.target.value)} placeholder="Access code" />
          <button type="submit" disabled={checking || !code.trim()}>
            {checking ? "Checking" : "Enter"}
          </button>
        </form>
        {error && (
          <p className={s.gateError} role="alert">
            {error}
          </p>
        )}
      </main>
    </div>
  );
}

/** A question page (/q/<slug>), for the links on the start screen. */
export type QuestionLink = { slug: string; group: string; question: string; team: string | null };

const DAILY_SHOWN = 5;

/** Links to the daily question pages: league-wide ones as a list, per-team ones as tricodes.
 *  The first few show; "Show all" reveals the rest. Every link stays in the HTML (hidden with
 *  CSS), so crawlers still find all the pages from the start screen. */
function DailyQuestions({ questions }: { questions: QuestionLink[] }) {
  const [open, setOpen] = useState(false);
  const league = questions.filter((q) => !q.team);
  const teams = questions.filter((q) => q.team);
  const extra = Math.max(0, league.length - DAILY_SHOWN) + teams.length;
  if (!questions.length) return null;
  return (
    <section className={s.daily} aria-labelledby="daily-title">
      <h2 id="daily-title" className={s.factsTitle}>Answered daily</h2>
      <p className={s.dailySub}>
        Questions the box score can&apos;t answer, recounted after every night of games.{" "}
        <Link href="/q">All questions</Link>
      </p>
      <ul id="daily-list" className={open ? `${s.dailyList} ${s.dailyOpen}` : s.dailyList}>
        {league.map((q, i) => (
          <li key={q.slug} className={!open && i >= DAILY_SHOWN ? s.dailyHidden : undefined}>
            <Link href={`/q/${q.slug}`}>{q.question}</Link>
          </li>
        ))}
      </ul>
      {teams.length > 0 && (
        <p className={open ? s.dailyTeams : s.dailyHidden}>
          <span>On/off by team</span>
          {teams.map((q) => (
            <Link key={q.slug} href={`/q/${q.slug}`} title={q.question}>
              {q.team}
            </Link>
          ))}
        </p>
      )}
      {extra > 0 && (
        <button type="button" className={s.dailyMore} aria-expanded={open} aria-controls="daily-list"
          onClick={() => setOpen((o) => !o)}>
          {open ? "Show fewer" : `Show all ${questions.length} questions`}
        </button>
      )}
    </section>
  );
}

export default function Desk({ questions = [] }: { questions?: QuestionLink[] }) {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [metaError, setMetaError] = useState<string | null>(null);
  const [needCode, setNeedCode] = useState(false);
  const [remaining, setRemaining] = useState<number | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [now, setNow] = useState(0); // set when a question starts
  const nextId = useRef(1);
  const abort = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  const busy = turns.some((t) => t.status === "pending");

  useEffect(() => {
    getMeta().then(
      (m) => {
        setMeta(m);
        getAccess().then((a) => setRemaining(a.remaining_today), () => undefined);
      },
      (e: Error) => (e instanceof AccessError ? setNeedCode(true) : setMetaError(e.message)),
    );
  }, []);

  // /?q=... (the "ask a follow-up" link on a question page) fills the box; it is not sent
  // until the visitor presses Ask, so a link can't spend a question.
  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get("q");
    if (!q) return;
    const timer = setTimeout(() => {
      setDraft(q.slice(0, 1000));
      input.current?.focus();
    }, 0);
    return () => clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (!busy) return;
    const iv = setInterval(() => setNow(stamp()), 250);
    return () => clearInterval(iv);
  }, [busy]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns.length]);

  function patch(id: number, f: (t: Turn) => Turn) {
    setTurns((ts) => ts.map((t) => (t.id === id ? f(t) : t)));
  }

  async function ask(q: string, mentions: Mention[] = [], source: "typed" | "example" = "typed") {
    const question = q.trim();
    if (!question || busy) return;
    const id = nextId.current++;
    const startedAt = stamp();
    setNow(startedAt);
    setTurns((ts) => [...ts, { id, question, mentions, startedAt, steps: [], status: "pending" }]);
    setDraft("");
    track("question_asked", { source, follow_up: turns.length > 0, tags: mentions.length });
    const seconds = () => Math.round((stamp() - startedAt) / 1000);
    const failed = (reason: FailReason) =>
      reason === "limit" ? track("limit_reached", {}) : track("answer_failed", { reason, seconds: seconds() });
    const ctl = new AbortController();
    abort.current = ctl;
    await askStream(
      question,
      sessionId,
      {
        onSession: setSessionId,
        onStep: (label) => patch(id, (t) => ({ ...t, steps: [...t.steps, { label, at: stamp() }] })),
        onAnswer: (a) => {
          patch(id, (t) => ({ ...t, status: "done", answer: a, finishedAt: stamp() }));
          track("answer_shown", { seconds: seconds(), rows: a.rows.length, shot_chart: !!a.shot_chart });
          getAccess().then((x) => setRemaining(x.remaining_today), () => undefined);
        },
        onError: (message, reason) => {
          patch(id, (t) => ({ ...t, status: "error", error: message, finishedAt: stamp() }));
          failed(reason);
        },
      },
      ctl.signal,
      mentions,
    ).catch((e: Error) => {
      if (e.name === "AbortError") return;
      patch(id, (t) => ({ ...t, status: "error", error: e.message }));
      failed("network");
    });
    input.current?.focus();
  }

  function newConversation() {
    abort.current?.abort();
    if (sessionId) resetSession(sessionId);
    setSessionId(null);
    setTurns([]);
    setDraft("");
    input.current?.focus();
  }

  const regular = meta?.coverage.filter((c) => c.season_type === "Regular Season") ?? [];

  const composer = (
    <Composer
      value={draft}
      onChange={setDraft}
      onSubmit={(text, mentions) => ask(text, mentions)}
      busy={busy}
      top={turns.length === 0}
      inputRef={input}
      placeholder={
        turns.length
          ? "Ask a follow-up… (@ team, # player)"
          : "Ask anything. Type @ for a team, # for a player"
      }
      note={remaining !== null ? `${remaining} question${remaining === 1 ? "" : "s"} left today` : undefined}
    />
  );

  if (needCode) {
    return (
      <CodeGate
        onAccepted={() => {
          setNeedCode(false);
          getMeta().then(setMeta, (e: Error) => setMetaError(e.message));
          getAccess().then((a) => setRemaining(a.remaining_today), () => undefined);
        }}
      />
    );
  }

  return (
    <div className={s.shell}>
      <header className={s.masthead}>
        <h1 className={s.brandH}>
          <button type="button" className={s.brand} onClick={newConversation}
            title="Home">
            <span className={s.mark} aria-hidden="true" />
            <span className={s.brandText}>{SITE_NAME}</span>
          </button>
        </h1>
        <nav className={s.nav}>
          {metaError && <span className={s.offline}>API offline. Start it with make api</span>}
          <Link href="/how-it-works" className={s.howLink}>
            How it works
          </Link>
          {turns.length > 0 && (
            <button type="button" className={s.newBtn} onClick={newConversation}
              title="Back to the start page (starts a new conversation)">
              <span aria-hidden="true">⌂</span> Home
            </button>
          )}
        </nav>
      </header>

      <main className={s.main}>
        {turns.length === 0 ? (
          <section className={s.empty}>
            <div className={s.hero}>
              <h2 className={s.startTitle}>
                Ask anything about the NBA since{" "}
                <span className={s.startYear}>
                  {(regular[0]?.season ?? "1996-97").replace("-", "–")}.
                </span>
              </h2>
              <p className={s.startSub}>
                Every answer is built from the play-by-play (each possession, lineup and shot)
                and comes with the SQL and box scores to check it.
              </p>
            </div>
            {composer}
            <div className={s.examples}>
              {EXAMPLES.map((q) => (
                <button key={q.text} type="button" onClick={() => ask(q.text, q.mentions, "example")}>
                  <span>
                    <Tagged text={q.text} mentions={q.mentions} />
                  </span>
                </button>
              ))}
            </div>
            {meta && <DataFacts meta={meta} first={regular[0]?.season} />}
            <DailyQuestions questions={questions} />
          </section>
        ) : (
          turns.map((t) => <TurnView key={t.id} turn={t} now={now} teams={meta?.teams ?? []} />)
        )}
        <div ref={bottom} />
      </main>

      {turns.length > 0 && composer}
    </div>
  );
}
