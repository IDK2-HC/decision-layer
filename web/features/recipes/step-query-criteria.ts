import type { MethodManifest, PlanStep, Recipe } from "@/lib/api";
import type { Translate } from "@/lib/i18n";
import type { stepFields } from "./recipe-facts";
import { describePeriod } from "./recipe-periods";

type StepFields = ReturnType<typeof stepFields>;
type Dates = StepFields["stepDates"];

export type QueryCriterion = Dates & { id: string; label: string; period: string | null };

const dateValue = /^\d{4}-\d{2}-\d{2}$/;
const noDateEvidence: Dates = { boundDates: [], boundDateRefs: [], candidates: [], needsDate: false };

function describe(value: unknown, recipe: Recipe, weekly: boolean, t: Translate): string | null {
  if (Array.isArray(value) && value.length === 2 && value.every(day => typeof day === "string" && dateValue.test(day))) {
    return value[0] === value[1] ? value[0] : value.join(" – ");
  }
  if (value && typeof value === "object" && "source" in value) {
    if (value.source === "step" || value.source === "rows" || value.source === "selection") {
      return t("Period comes from an earlier step");
    }
    if (value.source === "period" && "expression" in value) value = value.expression;
    else if (value.source === "input" && "name" in value && typeof value.name === "string") {
      const name = value.name;
      value = recipe.periods?.[name];
      if (value == null) return recipe.inputs?.[name] ? t("Period chosen when running") : null;
    }
  }
  if (typeof value !== "string") return null;
  if (value.startsWith("$steps.")) return t("Period comes from an earlier step");
  const expression = value.trim();
  if (/^period(?:\s*[+-]\s*0+)?$/.test(expression)) return t(weekly ? "Evaluation week" : "Analysis period");
  if (weekly && /^period\s*-\s*0*1$/.test(expression)) return t("Previous week");
  if (weekly && /^period\s*\+\s*0*1$/.test(expression)) return t("Next week");
  const weeksToEvaluation = weekly && /^period\s*-\s*(\d{1,3})\s*\.\.\s*period$/.exec(expression);
  if (weeksToEvaluation) return t("Last {weeks} weeks through the evaluation week", { weeks: Number(weeksToEvaluation[1]) + 1 });
  const previousWeeks = weekly && /^period\s*-\s*(\d{1,3})\s*\.\.\s*period\s*-\s*0*1$/.exec(expression);
  if (previousWeeks && Number(previousWeeks[1]) > 0) return t("Previous {weeks} weeks", { weeks: Number(previousWeeks[1]) });
  const label = describePeriod(expression, t);
  return label === expression ? null : label;
}

/** Explain only the periods and date evidence declared by the step or its registered Method. */
export function queryCriteria(step: PlanStep, manifest: MethodManifest | undefined, recipe: Recipe, evidence: StepFields,
  checkedPeriods: Record<string, string> | undefined, t: Translate, recipeUsesWeek = false): QueryCriterion[] {
  const scope = recipe.default_scope;
  const scopeWeek = recipe.evaluation_week?.unit === "week"
    || scope?.period?.preset === "this_week" || scope?.period?.preset === "last_complete_week";
  const weekly = recipeUsesWeek || scopeWeek || evidence.inputs.some(({ spec }) => spec.whole_period === "week" || spec.time_granularity === "week");
  const fixed = recipe.method_parameters?.[step.method]?.fixed;
  // Match registry defaults and Recipe fixed parameters. A checked plan also resolves authored period expressions.
  const overrides = { ...step.params, ...fixed, ...checkedPeriods };
  const valueFor = (name: string) => Object.hasOwn(overrides, name) ? overrides[name] : manifest?.parameters[name]?.default;
  const scopeDates = scope?.date_range ?? scope?.period?.date_range;
  const scopePeriod = describe(scopeDates, recipe, weekly, t) ?? (scopeWeek ? t("Evaluation week") : null);
  const unresolved = t("Period needs checking");
  const linkedStepDates = evidence.inputs.length === 0 && evidence.stepDates.boundDates.length > 0;
  const sharedDateEvidence = linkedStepDates ? noDateEvidence : evidence.stepDates;
  const used = new Set<string>();
  const criteria: QueryCriterion[] = evidence.inputs.map(({ name, spec, boundDates, boundDateRefs, candidates, needsDate }) => {
    const param = spec.period_parameter;
    if (param) used.add(param);
    const value = param ? valueFor(param) : undefined;
    const parameter = param ? manifest?.parameters[param] : undefined;
    const period = value != null ? describe(value, recipe, weekly, t) ?? unresolved
      : parameter?.required || parameter?.default != null ? unresolved : scopePeriod;
    return { id: name, label: spec.label || parameter?.label || t("Query input"), period, boundDates, boundDateRefs, candidates, needsDate };
  });
  const keys = new Set([...Object.keys(checkedPeriods ?? {}), ...Object.keys(manifest?.parameters ?? {})]);
  for (const name of keys) {
    if (used.has(name)) continue;
    const param = manifest?.parameters[name];
    if (!(name in (checkedPeriods ?? {}) || param?.type === "date_range" || param?.type === "date_ranges" || param?.meaning === "period")) continue;
    const value = valueFor(name);
    const period = describe(value, recipe, weekly, t);
    if (value == null && param?.required !== true && !period) continue;
    const label = param?.label || t("Analysis period");
    criteria.push({ id: `period:${name}`, label, period: period ?? unresolved,
      ...(!criteria.length ? sharedDateEvidence : noDateEvidence) });
  }
  if (!criteria.length && (scope?.date_range || scope?.period?.date_range || scope?.period?.preset || recipe.evaluation_week || manifest?.requires_period)) {
    const label = t("Analysis period");
    const period = scopePeriod ?? t("Period chosen when running");
    criteria.push({ id: "scope", label, period, ...sharedDateEvidence });
  } else if (!criteria.length && (sharedDateEvidence.candidates.length || sharedDateEvidence.needsDate)) {
    criteria.push({ id: "date-basis", label: t("Query input"), period: null, ...sharedDateEvidence });
  }
  if (linkedStepDates) criteria.push({ id: "step-dates", label: t("Date fields connected to this step"), period: null, ...evidence.stepDates });
  return criteria;
}
