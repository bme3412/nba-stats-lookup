"use client";

// Question box with tagging: "@" opens the teams, "#" opens a player search.
// Picked tags are sent with the question as exact ids (see Agent.ask(mentions=...)).

import { useEffect, useId, useRef, useState } from "react";
import { Entity, Mention, SIGIL, searchEntities } from "./api";
import s from "./page.module.css";

// "@" or "#" at the start or after a space, then up to 30 name characters, ending at the caret.
const TAG_RE = /(^|\s)([@#])([\p{L}\p{M}.' -]{0,30})$/u;

type Picker = { start: number; kind: Entity["kind"]; query: string; items: Entity[]; active: number };

export default function Composer({
  value,
  onChange,
  onSubmit,
  busy,
  placeholder,
  top,
  inputRef,
  note,
}: {
  value: string;
  onChange: (v: string) => void;
  onSubmit: (text: string, mentions: Mention[]) => void;
  busy: boolean;
  placeholder: string;
  top: boolean;
  inputRef: React.RefObject<HTMLTextAreaElement | null>;
  /** small status after the hint, e.g. questions left today (shared deployments) */
  note?: string;
}) {
  const [mentions, setMentions] = useState<Mention[]>([]);
  const [picker, setPicker] = useState<Picker | null>(null);
  const req = useRef<AbortController | null>(null);
  const listId = useId();

  // Drop tags whose "@team" / "#player" was edited away.
  const live = mentions.filter((m) => value.includes(`${SIGIL[m.kind]}${m.name}`));

  useEffect(() => () => req.current?.abort(), []);

  function lookFor(text: string, caret: number) {
    const m = TAG_RE.exec(text.slice(0, caret));
    const query = m?.[3] ?? null;
    const kind: Entity["kind"] = m?.[2] === "#" ? "player" : "team";
    // Close on no "@", or once the "query" has turned into a sentence (3+ words).
    if (query === null || query.trim().split(/\s+/).length > 3) {
      setPicker(null);
      return;
    }
    const start = caret - query.length - 1;
    req.current?.abort();
    const ctl = new AbortController();
    req.current = ctl;
    searchEntities(query, kind, ctl.signal)
      .then((items) => {
        if (ctl.signal.aborted) return;
        // A space-containing query with no hits is ordinary text, not a tag.
        if (!items.length && /\s/.test(query)) setPicker(null);
        else setPicker({ start, kind, query, items, active: 0 });
      })
      .catch(() => undefined);
  }

  function pick(e: Entity) {
    if (!picker) return;
    const el = inputRef.current;
    const caret = el?.selectionStart ?? value.length;
    const tag = `${SIGIL[e.kind]}${e.name} `;
    const next = value.slice(0, picker.start) + tag + value.slice(caret);
    onChange(next);
    setMentions((ms) => [...ms.filter((m) => m.id !== e.id || m.kind !== e.kind),
      { kind: e.kind, id: e.id, name: e.name }]);
    setPicker(null);
    const pos = picker.start + tag.length;
    requestAnimationFrame(() => {
      el?.focus();
      el?.setSelectionRange(pos, pos);
    });
  }

  function submit() {
    if (busy || !value.trim()) return;
    onSubmit(value, live);
    setMentions([]);
    setPicker(null);
  }

  /** Put "@" or "#" at the end of the box and open its picker, as if it had been typed. */
  function insertSigil(sig: "@" | "#") {
    const next = value + (value && !value.endsWith(" ") ? " " : "") + sig;
    onChange(next);
    lookFor(next, next.length);
    requestAnimationFrame(() => {
      const el = inputRef.current;
      el?.focus();
      el?.setSelectionRange(next.length, next.length);
    });
  }

  const open = picker !== null && picker.items.length > 0;
  // "#" with nothing typed yet, or no match: say what to do instead of showing nothing.
  const hint =
    picker !== null && picker.items.length === 0
      ? picker.query.trim()
        ? `No ${picker.kind === "player" ? "player" : "team"} matches “${picker.query.trim()}”`
        : "Type a player’s name"
      : null;

  return (
    <>
    <form
      className={`${s.composer} ${top ? s.composerTop : ""}`}
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <label htmlFor="q" className={s.srOnly}>
        Question
      </label>
      <div className={s.field}>
        <textarea
          id="q"
          ref={inputRef}
          rows={1}
          value={value}
          maxLength={1000}
          autoFocus
          placeholder={placeholder}
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={open}
          aria-controls={listId}
          aria-activedescendant={open ? `${listId}-${picker.active}` : undefined}
          onChange={(e) => {
            onChange(e.target.value);
            lookFor(e.target.value, e.target.selectionStart ?? e.target.value.length);
          }}
          onBlur={() => setPicker(null)}
          onKeyDown={(e) => {
            if (picker && e.key === "Escape") {
              e.preventDefault();
              setPicker(null);
              return;
            }
            if (open) {
              if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault();
                const d = e.key === "ArrowDown" ? 1 : -1;
                const n = picker.items.length;
                setPicker({ ...picker, active: (picker.active + d + n) % n });
                return;
              }
              if (e.key === "Enter" || e.key === "Tab") {
                e.preventDefault();
                pick(picker.items[picker.active]);
                return;
              }
            }
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
        />
        {hint && (
          <div className={`${s.picker} ${s.pickHint} ${top ? s.pickerDown : s.pickerUp}`} role="status">
            {hint}
          </div>
        )}
        {open && (
          <ul id={listId} role="listbox" aria-label={picker.kind === "team" ? "Teams" : "Players"}
            className={`${s.picker} ${top ? s.pickerDown : s.pickerUp}`}>
            {picker.items.map((it, i) => (
              <li
                key={`${it.kind}-${it.id}`}
                id={`${listId}-${i}`}
                role="option"
                aria-selected={i === picker.active}
                className={i === picker.active ? s.pickActive : undefined}
                onMouseDown={(e) => {
                  e.preventDefault(); // keep focus in the textarea
                  pick(it);
                }}
                onMouseEnter={() => setPicker({ ...picker, active: i })}
              >
                <span className={s.pickKind}>{it.kind === "team" ? it.id : "#"}</span>
                <span className={s.pickName}>{it.name}</span>
                <span className={s.pickDetail}>{it.kind === "team" ? "" : it.detail}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
      <button type="submit" disabled={busy || !value.trim()}>
        {busy ? "Working" : "Ask"}
      </button>
    </form>
    {top && (
      <p className={s.tagHint}>
        Tag{" "}
        <button type="button" className={s.tagTeam} onClick={() => insertSigil("@")}
          title="Insert @ and pick a team">
          @ team
        </button>{" "}
        or{" "}
        <button type="button" className={s.tagPlayer} onClick={() => insertSigil("#")}
          title="Insert # and pick a player">
          # player
        </button>{" "}
        to search using exact IDs.
        {note && <span className={s.tagNote}> · {note}</span>}
      </p>
    )}
    </>
  );
}
