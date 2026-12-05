"use client";
import { useId, useLayoutEffect, useRef, useState } from "react";
import type { SemanticObject } from "@/lib/api";
import { SemanticList, useSemanticKeys } from "./semantic-picker";
import s from "./semantic-picker.module.css";

/** A text area where `@` opens the semantic catalog. Choosing an item writes `@Title` and reports both together. */
type Segment = { text: string; kind: "text" | "mention" | "unknown" };

export function MentionTextarea({ value, onChange, onMention, objects, rows = 3, maxLength, placeholder, label, mentionText, segments }: {
  value: string; onChange: (value: string) => void; onMention: (object: SemanticObject, value: string) => void;
  objects: SemanticObject[]; rows?: number; maxLength?: number; placeholder?: string; label: string;
  /** How a chosen item is written after `@`; its title by default. */
  mentionText?: (object: SemanticObject) => string;
  /** Splits the text into plain runs and @ tags, drawn as tags inside the box. */
  segments?: (text: string) => Segment[];
}) {
  const id = useId();
  const area = useRef<HTMLTextAreaElement>(null);
  const backdrop = useRef<HTMLDivElement>(null);
  // Where the caret goes once the parent has applied a text change made here.
  const caret = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (caret.current === null) return;
    area.current?.setSelectionRange(caret.current, caret.current);
    caret.current = null;
  }, [value]);
  /** Backspace right after a tag removes the whole tag. */
  function removeTag(event: React.KeyboardEvent<HTMLTextAreaElement>) {
    const target = event.currentTarget;
    if (!segments || event.key !== "Backspace" || target.selectionStart !== target.selectionEnd) return;
    let position = 0;
    for (const segment of segments(value)) {
      const end = position + segment.text.length;
      if (segment.kind === "mention" && end === target.selectionStart) {
        event.preventDefault();
        caret.current = position;
        onChange(value.slice(0, position) + value.slice(end));
        return;
      }
      position = end;
    }
  }
  const [mention, setMention] = useState<{ start: number; query: string } | null>(null);
  function detect(text: string, caret: number) {
    const before = text.slice(0, caret);
    const match = /(^|\s)@([^\s@]{0,30})$/.exec(before);
    setMention(match ? { start: caret - match[2].length - 1, query: match[2] } : null);
  }
  function pick(object: SemanticObject) {
    if (!mention) return;
    const end = mention.start + 1 + mention.query.length;
    const inserted = `@${mentionText ? mentionText(object) : object.title} `;
    const next = (value.slice(0, mention.start) + inserted + value.slice(end)).slice(0, maxLength ?? Infinity);
    onMention(object, next);
    setMention(null);
    requestAnimationFrame(() => {
      const caret = mention.start + inserted.length;
      area.current?.focus();
      area.current?.setSelectionRange(caret, caret);
    });
  }
  const keys = useSemanticKeys(objects, mention?.query ?? "", pick, () => setMention(null));
  return <div className={segments ? `${s.mention} ${s.inline}` : s.mention}>
    {segments && <div ref={backdrop} className={s.backdrop} aria-hidden="true">
      {segments(value).map((segment, index) => segment.kind === "text" ? segment.text
        : <mark key={index} className={segment.kind === "mention" ? s.tag : s.unknownTag}>{segment.text}</mark>)}{"\u200b"}
    </div>}
    <textarea ref={area} aria-label={label} rows={rows} maxLength={maxLength} value={value} placeholder={placeholder}
      aria-controls={mention ? id : undefined} aria-expanded={!!mention}
      onChange={event => { onChange(event.target.value); detect(event.target.value, event.target.selectionStart); }}
      onKeyDown={event => { if (mention) keys.onKeyDown(event); else removeTag(event); }}
      onScroll={event => { if (backdrop.current) backdrop.current.scrollTop = event.currentTarget.scrollTop; }}
      onClick={event => detect(value, event.currentTarget.selectionStart)}
      onBlur={() => setMention(null)} />
    {mention && <SemanticList id={id} objects={objects} query={mention.query} onPick={pick} onClose={() => setMention(null)} active={keys.active} setActive={keys.setActive} />}
  </div>;
}
