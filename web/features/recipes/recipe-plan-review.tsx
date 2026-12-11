"use client";

import { ArrowRight, Check } from "lucide-react";
import { useEffect, useRef } from "react";
import type { Recipe, RecipeCompileResult } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { describePeriod } from "./recipe-periods";
import { CubeLink, cubeCatalogHref } from "@/components/cube-link";
import { Disclosure } from "@/components/disclosure";
import s from "@/components/analysis-canvas.module.css";
import styles from "./recipe-plan-review.module.css";

type Props = {
  recipe: Recipe;
  result: RecipeCompileResult | null;
  compiling: boolean;
  busy: boolean;
  error: string;
  titleFor: (ref: string) => string;
  methodFor: (name: string) => string;
  onCheck: () => void;
  onEditStep: (index: number) => void;
};

export function RecipePlanReview({ recipe, result, compiling, busy, error, titleFor, methodFor, onCheck, onEditStep }: Props) {
  const t = useT();
  const feedback = useRef<HTMLParagraphElement>(null);
  const valid = result?.status === "valid" && !!result.recipe;
  const steps = result?.recipe?.steps ?? [];
  const fieldLink = (ref: string) => cubeCatalogHref(ref)
    ? <CubeLink semanticRef={ref}>{titleFor(ref)}</CubeLink>
    : titleFor(ref);
  useEffect(() => { if (result && !valid) feedback.current?.focus(); }, [result, valid]);
  return <section className={`${s.previewOutput} ${styles.plan}`} aria-label={t("Execution plan")} aria-busy={compiling}>
    <div className={s.previewOutputHeading}><div><h2>{t("Execution plan")}</h2><p>{t("Check the interpreted steps before querying any data.")}</p></div>
      <button type="button" className={s.secondary} disabled={busy || compiling} onClick={onCheck}>
        <Check size={14} />{t(compiling ? "Checking execution plan…" : "Check execution plan")}
      </button></div>
    {error && <p role="alert" className={s.error}>{error}</p>}
    {result && <div aria-live="polite">
      <p ref={feedback} tabIndex={!valid ? -1 : undefined} role={!valid ? "alert" : "status"} className={valid ? s.nodeStatus : s.error}>{t(result.status === "blocked" ? "Execution plan blocked" : result.status === "needs_input" ? "Clarify the step instructions" : "Execution plan checked")}</p>
      {!!result.diagnostics.length && <ol className={styles.diagnostics}>{result.diagnostics.map((item, position) => {
        const index = recipe.steps.findIndex(step => step.id === item.step_id);
        return <li key={`${item.step_id}:${item.code}:${position}`}>
          {index >= 0 && <strong>{t("Step {number}", { number: index + 1 })} · {methodFor(recipe.steps[index].method)}</strong>}
          <p>{item.message}</p>
          {item.excerpt && <blockquote>{item.excerpt}</blockquote>}
          {item.suggestion && <p><strong>{t("Suggested wording")}</strong> {item.suggestion}</p>}
          {!!item.candidates?.length && <ul>{item.candidates.map(value => <li key={value}>{titleFor(value)}</li>)}</ul>}
          {index >= 0 && <button type="button" className={s.secondary} onClick={() => onEditStep(index)}>{t("Edit this step")} <ArrowRight size={14} /></button>}
        </li>;
      })}</ol>}
    </div>}
    {valid && <>
      <ol className={styles.steps}>{steps.map((step, index) => {
        const fields = [...new Set(Object.values(step.bindings).flatMap(value => Array.isArray(value) ? value : [value]).filter((value): value is string => typeof value === "string" && value.includes("://")))];
        const planStep = result?.plan?.steps?.find(item => item.id === step.id);
        const periodExpressions = planStep?.periods;
        const periods = [...new Set(periodExpressions ? Object.values(periodExpressions) : Object.values(step.params).flatMap(value => {
          if (!value || typeof value !== "object" || !("source" in value) || value.source !== "period" || !("expression" in value) || typeof value.expression !== "string") return [];
          return [value.expression];
        }))];
        return <li key={step.id || index}><strong>{t("Step {number}", { number: index + 1 })} · {methodFor(step.method)}</strong>
          {!!fields.length && <span>{fields.map((ref, i) => <span key={ref}>{i ? " · " : ""}{fieldLink(ref)}</span>)}</span>}
          {!!periods.length && <span>{periods.map(value => describePeriod(value, t)).join(" · ")}</span>}
          {!!planStep?.queries?.length && <Disclosure variant="plain" summary={t("Query scope by purpose")}><ul>{planStep.queries.map((query, number) => <li key={`${query.purpose}:${number}`}>
            <strong>{query.purpose}</strong><span>{describePeriod(query.period, t)}{query.dimensions.map(ref => <span key={ref}> · {fieldLink(ref)}</span>)}{query.conditions ? ` · ${query.conditions}` : ""}</span>
          </li>)}</ul></Disclosure>}
        </li>;
      })}</ol>
    </>}
  </section>;
}
