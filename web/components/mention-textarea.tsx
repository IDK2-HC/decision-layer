"use client";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { SemanticList, useSemanticKeys, type SemanticChoice } from "./semantic-picker";
import s from "./semantic-picker.module.css";

/** A text area where `@` opens the semantic catalog. Choosing an item writes `@Title` and reports both together. */
type Segment = { text: string; kind: "text" | "mention" | "unknown" };

export function MentionTextarea<T extends SemanticChoice>({ id: inputId, value, onChange, objects, rows = 3, maxLength, placeholder, label, mentionText, segments, countText, onPickMention, onPendingMention, replaceMention }: {
  value: string; onChange: (value: string, inputType?: string) => void;
  objects: T[]; rows?: number; maxLength?: number; placeholder?: string; label: string; id?: string;
  /** How a chosen item is written after `@`; its title by default. */
  mentionText?: (object: T) => string;
  /** Splits the text into plain runs and @ tags, drawn as tags inside the box. */
  segments?: (text: string) => Segment[];
  countText?: (text: string, picked?: T) => number;
  onPickMention?: (object: T, textWithMention: string, position: number, replacement: boolean) => void;
  onPendingMention?: (pending: boolean) => void;
  replaceMention?: (text: string, start: number, end: number) => ((object: T) => boolean) | undefined;
}) {
  const id = useId();
  const t = useT();
  const area = useRef<HTMLTextAreaElement>(null);
  const backdrop = useRef<HTMLDivElement>(null);
  const composing = useRef(false);
  const [compositionText, setCompositionText] = useState<string | null>(null);
  const [mention, setMention] = useState<{ start: number; query: string } | null>(null);
  const [pending, setPending] = useState<{ text: string; overLimit: boolean; accepts?: (object: T) => boolean }>();
  const displayed = compositionText ?? pending?.text ?? value;
  useEffect(() => () => onPendingMention?.(false), [onPendingMention]);
  // Where the caret goes once the parent has applied a text change made here.
  const caret = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (caret.current === null) return;
    area.current?.setSelectionRange(caret.current, caret.current);
    caret.current = null;
  }, [displayed, mention]);
  /** Backspace right after a tag removes the whole tag. */
  function removeTag(event: React.KeyboardEvent<HTMLTextAreaElement>) {
    const target = event.currentTarget;
    if (!segments || event.key !== "Backspace" || target.selectionStart !== target.selectionEnd) return;
    let position = 0;
    for (const segment of segments(displayed)) {
      const end = position + segment.text.length;
      if (segment.kind === "mention" && end === target.selectionStart) {
        event.preventDefault();
        caret.current = position;
        const next = displayed.slice(0, position) + displayed.slice(end);
        if (maxLength === undefined || !countText || countText(next) <= maxLength) {
          clearPending();
          onChange(next);
        }
        return;
      }
      position = end;
    }
  }
  function queryAt(text: string, caret: number) {
    const match = /@([^\s@]*)$/.exec(text.slice(0, caret));
    return match ? { start: match.index, query: match[1] } : null;
  }
  function clearPending() {
    if (pending !== undefined) {
      setPending(undefined);
      onPendingMention?.(false);
    }
  }
  function closeMention() {
    setMention(null);
    clearPending();
  }
  function update(target: HTMLTextAreaElement, inputType?: string) {
    const text = target.value;
    const end = target.selectionEnd;
    const query = end === target.selectionStart ? queryAt(text, end) : null;
    const overLimit = maxLength !== undefined && !!countText && countText(text) > maxLength;
    const accepts = query ? replaceMention?.(text, query.start, end) : undefined;
    // Keep the query visible but uncommitted while replacing a tag or at the prose limit.
    if (query && (accepts || (overLimit && onPendingMention && countText!(text.slice(0, query.start) + text.slice(end)) <= maxLength!))) {
      setPending({ text, overLimit, accepts });
      onPendingMention?.(true);
      setMention(query);
      return;
    }
    if (pending?.accepts) { closeMention(); return; }
    if (overLimit) return;
    clearPending();
    if (text !== value) onChange(text, inputType);
    setMention(query);
  }
  function pick(object: T) {
    if (!mention || composing.current) return;
    const end = mention.start + 1 + mention.query.length;
    const replacement = !!pending?.accepts;
    const inserted = `@${mentionText ? mentionText(object) : object.title}${replacement ? "" : " "}`;
    const next = displayed.slice(0, mention.start) + inserted + displayed.slice(end);
    if (maxLength !== undefined && (countText?.(next, object) ?? next.length) > maxLength) return;
    caret.current = mention.start + inserted.length;
    clearPending();
    if (onPickMention) onPickMention(object, next, mention.start, replacement);
    else onChange(next);
    setMention(null);
  }
  const choices = pending?.accepts ? objects.filter(pending.accepts) : objects;
  const keys = useSemanticKeys(choices, mention?.query ?? "", pick, closeMention, true);
  return <><div className={segments ? `${s.mention} ${s.inline}` : s.mention}>
    {segments && <div ref={backdrop} className={s.backdrop} aria-hidden="true">
      {segments(displayed).map((segment, index) => segment.kind === "text" ? segment.text
        : <mark key={index} className={segment.kind === "mention" ? s.tag : s.unknownTag}>{segment.text}</mark>)}{"\u200b"}
    </div>}
    <textarea ref={area} id={inputId} aria-label={label} rows={rows} maxLength={countText ? undefined : maxLength} value={displayed} placeholder={placeholder}
      aria-controls={mention ? id : undefined} aria-expanded={!!mention} aria-invalid={pending !== undefined || undefined}
      onChange={event => {
        if (composing.current || (event.nativeEvent instanceof InputEvent && event.nativeEvent.isComposing)) {
          setCompositionText(event.currentTarget.value);
        } else update(event.currentTarget, event.nativeEvent instanceof InputEvent ? event.nativeEvent.inputType : undefined);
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
        if (pending !== undefined && event.key === "Escape") { event.preventDefault(); closeMention(); }
        else if (mention && ["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) setMention(null);
        else if (mention) keys.onKeyDown(event);
        else removeTag(event);
      }}
      onScroll={event => { if (backdrop.current) backdrop.current.scrollTop = event.currentTarget.scrollTop; }}
      onClick={event => {
        const target = event.currentTarget;
        if (composing.current) return;
        if (target.selectionStart === target.selectionEnd) setMention(queryAt(target.value, target.selectionStart));
        else setMention(null);
      }}
      onBlur={() => setMention(null)} />
    {mention && <SemanticList id={id} objects={choices} query={mention.query} onPick={pick} onClose={closeMention} active={keys.active} setActive={keys.setActive} tabToPick hideRef={!!onPickMention} />}
  </div>{pending?.overLimit && <small className={s.overLimit} role="status">{t("{count} / {limit} characters. Select a field or shorten the instruction.", {
    count: countText!(pending.text).toLocaleString(), limit: maxLength!.toLocaleString(),
  })}</small>}</>;
}
