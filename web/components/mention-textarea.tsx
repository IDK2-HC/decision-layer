"use client";
import { useId, useLayoutEffect, useRef, useState } from "react";
import { SemanticList, useSemanticKeys, type SemanticChoice } from "./semantic-picker";
import s from "./semantic-picker.module.css";

/** A text area where `@` opens the semantic catalog. Choosing an item writes `@Title` and reports both together. */
type Segment = { text: string; kind: "text" | "mention" | "unknown" };

export function MentionTextarea<T extends SemanticChoice>({ id: inputId, value, onChange, objects, rows = 3, maxLength, placeholder, label, mentionText, segments, countText, onPickMention }: {
  value: string; onChange: (value: string) => void;
  objects: T[]; rows?: number; maxLength?: number; placeholder?: string; label: string; id?: string;
  /** How a chosen item is written after `@`; its title by default. */
  mentionText?: (object: T) => string;
  /** Splits the text into plain runs and @ tags, drawn as tags inside the box. */
  segments?: (text: string) => Segment[];
  countText?: (text: string) => number;
  onPickMention?: (object: T, remainingText: string) => void;
}) {
  const id = useId();
  const area = useRef<HTMLTextAreaElement>(null);
  const backdrop = useRef<HTMLDivElement>(null);
  const composing = useRef(false);
  const [compositionText, setCompositionText] = useState<string | null>(null);
  const [mention, setMention] = useState<{ start: number; query: string } | null>(null);
  const displayed = compositionText ?? value;
  // Where the caret goes once the parent has applied a text change made here.
  const caret = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (caret.current === null) return;
    area.current?.setSelectionRange(caret.current, caret.current);
    caret.current = null;
  }, [value, mention]);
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
  function detect(text: string, caret: number) {
    const before = text.slice(0, caret);
    const match = /@([^\s@]*)$/.exec(before);
    setMention(match ? { start: match.index, query: match[1] } : null);
  }
  function update(target: HTMLTextAreaElement) {
    const text = target.value;
    if (maxLength !== undefined && countText && countText(text) > maxLength) return;
    if (text !== value) onChange(text);
    if (target.selectionStart === target.selectionEnd) detect(text, target.selectionStart);
    else setMention(null);
  }
  function pick(object: T) {
    if (!mention || composing.current) return;
    const end = mention.start + 1 + mention.query.length;
    if (onPickMention) {
      caret.current = mention.start;
      onPickMention(object, value.slice(0, mention.start) + value.slice(end));
      setMention(null);
      return;
    }
    const inserted = `@${mentionText ? mentionText(object) : object.title} `;
    const next = value.slice(0, mention.start) + inserted + value.slice(end);
    if (maxLength !== undefined && next.length > maxLength) return;
    caret.current = mention.start + inserted.length;
    onChange(next);
    setMention(null);
  }
  const keys = useSemanticKeys(objects, mention?.query ?? "", pick, () => setMention(null), true);
  return <div className={segments ? `${s.mention} ${s.inline}` : s.mention}>
    {segments && <div ref={backdrop} className={s.backdrop} aria-hidden="true">
      {segments(displayed).map((segment, index) => segment.kind === "text" ? segment.text
        : <mark key={index} className={segment.kind === "mention" ? s.tag : s.unknownTag}>{segment.text}</mark>)}{"\u200b"}
    </div>}
    <textarea ref={area} id={inputId} aria-label={label} rows={rows} maxLength={countText ? undefined : maxLength} value={displayed} placeholder={placeholder}
      aria-controls={mention ? id : undefined} aria-expanded={!!mention}
      onChange={event => {
        if (composing.current || (event.nativeEvent instanceof InputEvent && event.nativeEvent.isComposing)) {
          setCompositionText(event.currentTarget.value);
        } else update(event.currentTarget);
      }}
      onCompositionStart={event => {
        composing.current = true;
        setCompositionText(event.currentTarget.value);
        setMention(null);
      }}
      onCompositionEnd={event => {
        composing.current = false;
        setCompositionText(null);
        update(event.currentTarget);
      }}
      onKeyDown={event => {
        if (composing.current || event.nativeEvent.isComposing || event.keyCode === 229) return;
        if (mention && ["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) setMention(null);
        else if (mention) keys.onKeyDown(event);
        else removeTag(event);
      }}
      onScroll={event => { if (backdrop.current) backdrop.current.scrollTop = event.currentTarget.scrollTop; }}
      onClick={event => {
        const target = event.currentTarget;
        if (composing.current) return;
        if (target.selectionStart === target.selectionEnd) detect(target.value, target.selectionStart);
        else setMention(null);
      }}
      onBlur={() => setMention(null)} />
    {mention && <SemanticList id={id} objects={objects} query={mention.query} onPick={pick} onClose={() => setMention(null)} active={keys.active} setActive={keys.setActive} tabToPick hideRef={!!onPickMention} />}
  </div>;
}
