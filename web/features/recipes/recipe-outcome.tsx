"use client";

import type { Recipe, PlanStep } from "@/lib/api";
import { useT } from "@/lib/i18n";
import s from "@/components/analysis-canvas.module.css";

export function OutcomeSettings({ recipe, steps, nameFor, onChange }: {
  recipe: Recipe; steps: PlanStep[]; nameFor: (name: string) => string; onChange: (r: Recipe) => void;
}) {
  const t = useT();
  const synthesis = recipe.synthesis ?? { title: "", contributions: {} };
  const taken = new Set(steps.flatMap(step => step.id ? [step.id] : []));
  const keys = steps.map((step, index) => {
    if (recipe.mode === "investigation") return step.method;
    if (step.id) return step.id;
    let n = index + 1;
    while (taken.has(`step_${n}`)) n++;
    const key = `step_${n}`;
    taken.add(key);
    return key;
  });
  return <div className={s.fields}>
    <h2>{t("Final result")}</h2>
    <label>{t("Result title")}<input maxLength={240} value={synthesis.title}
      onChange={e => onChange({ ...recipe, synthesis: { ...synthesis, title: e.target.value } })}/></label>
    <fieldset><legend>{t("What does each Method contribute?")}</legend>
      {steps.map((step, index) => {
        const key = keys[index];
        const label = (recipe.mode === "pipeline" ? `${index + 1}. ` : "") + nameFor(step.method);
        return <label key={key}>{label}
          <textarea aria-label={label} rows={2} maxLength={240} value={synthesis.contributions[key] ?? ""}
            placeholder={t("Describe the use of this result to connect it")} onChange={event => {
              const contributions = { ...synthesis.contributions };
              if (event.target.value.trim()) contributions[key] = event.target.value;
              else delete contributions[key];
              const updated = recipe.mode === "pipeline" && !step.id && contributions[key]
                ? recipe.steps.map((entry, i) => i === index ? { ...entry, id: key } : entry) : recipe.steps;
              onChange({ ...recipe, steps: updated, synthesis: { ...synthesis, contributions } });
            }}/></label>;
      })}
    </fieldset>
    {recipe.synthesis && <button type="button" className={s.secondary} onClick={() => onChange({ ...recipe, synthesis: null })}>{t("Remove final result")}</button>}
  </div>;
}
