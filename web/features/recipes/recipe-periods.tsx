"use client";

import Link from "next/link";
import { Plus, Sparkles } from "lucide-react";
import type { MethodManifest, PlanStep, Recipe } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { type Translate, useT } from "@/lib/i18n";
import s from "./recipe-periods.module.css";

const POINT = String.raw`period\s*(?:([+-])\s*(\d{1,3}))?`;
const EXPRESSION = new RegExp(String.raw`^\s*(?:today|before\s+(\d{1,3})w|${POINT}(?:\s*\.\.\s*${POINT})?)\s*$`);
const offset = (sign?: string, number?: string) => !number ? 0 : sign === "-" ? -Number(number) : Number(number);

/** Uses the same period syntax as the server's recipes/periods.describe. */
export function describePeriod(expression: string, t: Translate) {
  const match = EXPRESSION.exec(expression);
  if (!match) return expression;
  if (expression.trim() === "today") return t("Run date");
  if (match[1]) return t("Previous {weeks} weeks", { weeks: Number(match[1]) });
  const a = offset(match[2], match[3]), b = offset(match[4], match[5]);
  if (!expression.includes("..")) {
    if (a === 0) return t("Run period");
    if (a === -1) return t("Previous period");
    if (a === 1) return t("Next period");
    return t(a < 0 ? "{count} periods earlier" : "{count} periods later", { count: Math.abs(a) });
  }
  if (b === -1 && a < 0) return t("Previous {count} periods", { count: Math.abs(a) });
  return t("Period offsets {start} to {end}", { start: a >= 0 ? `+${a}` : a, end: b >= 0 ? `+${b}` : b });
}

/** The Skill whose natural-language guide the AI follows when it writes the Run's answer. */
export function AnswerPanel({ recipe, methods, onOpen, onChange }: {
  recipe: Recipe; methods: MethodManifest[]; onOpen?: (name: string) => void; onChange?: (recipe: Recipe) => void;
}) {
  const t = useT();
  const skills = methods.filter(method => method.implementation === "skill" && !method.agent_executable && (!method.space || method.space === recipe.space));
  const latest = methods.find(method => method.name === recipe.answer?.method);
  const pinned = !onChange && recipe.answer?.version && recipe.answer.version !== latest?.version;
  const { data: exact } = useApi<MethodManifest>(pinned && recipe.answer
    ? `/methods/${encodeURIComponent(recipe.answer.method)}?version=${encodeURIComponent(recipe.answer.version!)}` : null);
  const chosen = pinned ? exact : latest;
  const version = recipe.answer?.version ?? chosen?.version;
  return <div className={s.panel}>
    <h2><Sparkles size={16} aria-hidden="true" />{t("Answer")}</h2>
    <p>{t("The AI writes the Run's answer by following this Skill. Every point links to the step it comes from, and numbers come only from step results.")}</p>
    {onChange ? <label className={s.field}>{t("Answer guide (Skill)")}
      <select value={recipe.answer?.method ?? ""} onChange={event => onChange({ ...recipe, answer: event.target.value ? { method: event.target.value } : null })}>
        <option value="">{t("No answer guide")}</option>
        {skills.map(skill => <option key={skill.name} value={skill.name}>{skill.label || skill.name}</option>)}
    </select></label> : recipe.answer && <p><strong>{chosen?.label || t("Answer guide (Skill)")}</strong>
      {version && ` · v${version}`}{chosen?.description && <><br />{chosen.description}</>}</p>}
    {recipe.answer && onOpen && <button type="button" className="dl-btn dl-btn-secondary dl-btn-block" onClick={() => onOpen(recipe.answer!.method)}>{t("View the guide")}</button>}
    {onChange && recipe.answer && <button type="button" className="dl-btn dl-btn-ghost dl-btn-block" onClick={() => onChange({ ...recipe, answer: null })}>{t("Remove the answer guide")}</button>}
    {onChange && <p className={s.note}>{t("An answer guide is a Skill written in plain language without running queries.")} <Link href="/methods/new?kind=skill"><Plus size={12} aria-hidden="true" />{t("New Skill")}</Link></p>}
  </div>;
}
