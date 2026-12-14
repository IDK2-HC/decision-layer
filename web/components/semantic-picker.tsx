"use client";
import { useEffect, useId, useMemo, useRef, useState, type Ref } from "react";
import { Search, X } from "lucide-react";
import type { SemanticObject } from "@/lib/api";
import { useT, type Translate } from "@/lib/i18n";
import s from "./semantic-picker.module.css";

const LIMIT = 40;
export type SemanticChoice = Pick<SemanticObject, "ref" | "title" | "description" | "metric_kind"> & {
  kind: SemanticObject["kind"] | "model";
  input?: { id: string; label: string; current?: string };
  distinguishByRef?: boolean;
};

export function kindLabel(object: SemanticChoice, t: Translate): string {
  return object.kind === "model" ? t("Model") : object.kind === "measure" ? t("Metric") : object.kind === "time_dimension" ? t("Date") : t("Category");
}

function metricKind(kind: string, t: Translate) {
  const names: Record<string, string> = { additive: t("Sum"), sum: t("Sum"), average: t("Average"), ratio: t("Ratio"), count: t("Count"), count_distinct: t("Distinct count") };
  return names[kind] ?? kind;
}

function words(value: string) {
  return value.replace(/^@/, "").trim().toLowerCase().split(/\s+/).filter(Boolean);
}

/** Matches title, reference and description; every typed word must appear. */
export function searchObjects<T extends SemanticChoice>(objects: T[], query: string): T[] {
  const terms = words(query);
  if (!terms.length) return objects.slice(0, LIMIT);
  const scored = objects.flatMap(object => {
    const title = object.title.toLowerCase();
    const haystack = `${title} ${object.ref.toLowerCase()} ${(object.description || "").toLowerCase()} ${object.input?.label.toLowerCase() ?? ""}`;
    if (!terms.every(term => haystack.includes(term))) return [];
    const score = terms.reduce((sum, term) => sum + (title.startsWith(term) ? 3 : title.includes(term) ? 2 : 1), 0);
    return [{ object, score }];
  });
  return scored.sort((a, b) => b.score - a.score || a.object.title.localeCompare(b.object.title)).slice(0, LIMIT).map(item => item.object);
}

export function SemanticOption({ object, hideRef }: { object: SemanticChoice; hideRef?: boolean }) {
  const t = useT();
  const member = object.kind === "model" ? object.ref.split("/").at(-1) : object.ref.split("/").slice(-2).join(".");
  return <>
    <span className={s.kind} data-kind={object.kind}>{kindLabel(object, t)}</span>
    <span className={s.title}>{object.title}</span>
    {object.input && <span className={`${s.ref} ${s.inputContext}`}>{object.input.label}
      {object.input.current && <> · {t("Currently {field}", { field: object.input.current })}</>}</span>}
    {(!hideRef || object.distinguishByRef) && <span className={s.ref}>{object.metric_kind ? `${metricKind(object.metric_kind, t)} · ` : ""}{member}</span>}
  </>;
}

/** Search-as-you-type list of semantic fields. `@` is optional and ignored. */
export function SemanticList<T extends SemanticChoice>({ objects, query, onPick, onClose, active, setActive, id, tabToPick, hideRef }: {
  objects: T[]; query: string; onPick: (object: T) => void; onClose?: () => void;
  active: number; setActive: (index: number) => void; id: string; tabToPick?: boolean; hideRef?: boolean;
}) {
  const t = useT();
  const items = useMemo(() => searchObjects(objects, query), [objects, query]);
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => { list.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" }); }, [active]);
  return <div className={s.popover} onMouseDown={event => event.preventDefault()}>
    {items.length ? <ul ref={list} id={id} role="listbox" className={s.list}>
      {items.map((object, index) => <li key={object.input ? `${object.ref}:${object.input.id}` : object.ref} role="option" aria-selected={index === active} data-index={index}
        className={s.option} onMouseEnter={() => setActive(index)} onClick={() => onPick(object)}>
        <SemanticOption object={object} hideRef={hideRef} />
      </li>)}
    </ul> : <p className={s.empty}>{t("No matching field. Check the semantic catalog.")}</p>}
    {onClose && <p className={s.footer}>{t(tabToPick ? "↑↓ to move · Enter or Tab to choose · Esc to close" : "↑↓ to move · Enter to choose · Esc to close")}</p>}
  </div>;
}

export function useSemanticKeys<T extends SemanticChoice>(objects: T[], query: string, onPick: (object: T) => void, onClose: () => void, tabToPick = false) {
  const [active, setActive] = useState(0);
  useEffect(() => setActive(0), [query]);
  function onKeyDown(event: React.KeyboardEvent) {
    if (event.nativeEvent.isComposing || event.keyCode === 229) return;
    const items = searchObjects(objects, query);
    if (event.key === "ArrowDown") { event.preventDefault(); setActive(Math.max(0, Math.min(active + 1, items.length - 1))); }
    else if (event.key === "ArrowUp") { event.preventDefault(); setActive(Math.max(active - 1, 0)); }
    else if ((event.key === "Enter" || (tabToPick && event.key === "Tab" && !event.shiftKey)) && items[active]) {
      event.preventDefault(); onPick(items[active]);
    }
    else if (event.key === "Escape") { event.preventDefault(); onClose(); }
  }
  return { active, setActive, onKeyDown };
}

export function SemanticPicker({ objects, value, onChange, label, placeholder, required, invalid, inputRef, disabled, clearable = true }: {
  objects: SemanticObject[]; value?: string | null; onChange: (ref: string) => void; label: string;
  placeholder?: string; required?: boolean; invalid?: boolean; inputRef?: Ref<HTMLInputElement>; disabled?: boolean; clearable?: boolean;
}) {
  const t = useT();
  const id = useId();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const selected = objects.find(object => object.ref === value);
  function pick(object: SemanticObject) { onChange(object.ref); setOpen(false); setQuery(""); }
  function close() { setOpen(false); setQuery(""); }
  const keys = useSemanticKeys(objects, query, pick, close);
  return <div className={s.picker} data-open={open || undefined}>
    {!open && value ? <button type="button" className={s.chosen} disabled={disabled} aria-label={t("{label}: {value}. Change", { label, value: selected?.title || value })} onClick={() => setOpen(true)}>
      {selected ? <SemanticOption object={selected} /> : <span className={s.missing}>{t("Name needs checking in the catalog")} · {value}</span>}
    </button> : <label className={s.search}>
      <Search size={14} aria-hidden="true" />
      <input ref={inputRef} role="combobox" aria-label={label} aria-expanded={open} aria-controls={id} aria-invalid={invalid}
        required={required && !value} disabled={disabled} autoFocus={open && !!value} value={query}
        placeholder={placeholder || t("@ Search metrics and categories")}
        onFocus={() => setOpen(true)} onBlur={close} onChange={event => { setQuery(event.target.value); setOpen(true); }} onKeyDown={keys.onKeyDown} />
    </label>}
    {!open && value && clearable && !disabled && <button type="button" className={s.clear} aria-label={t("Clear {label}", { label })} onClick={() => onChange("")}><X size={14} /></button>}
    {open && <SemanticList id={id} objects={objects} query={query} onPick={pick} onClose={close} active={keys.active} setActive={keys.setActive} />}
  </div>;
}
