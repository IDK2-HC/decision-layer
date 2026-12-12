import type { MethodManifest, PlanStep, Recipe } from "@/lib/api";
import type { Translate } from "@/lib/i18n";
import type { stepFields } from "./recipe-facts";
import { describePeriod } from "./recipe-periods";

type StepFields = ReturnType<typeof stepFields>;
type Dates = Pick<StepFields["stepDates"], "dates" | "candidates">;

export type QueryCriterion = Dates & { id: string; label: string; period: string | null };

const dateValue = /^\d{4}-\d{2}-\d{2}$/;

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
      value = recipe.periods?.[value.name];
      if (value == null) return t("Period chosen when running");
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
  checkedPeriods: Record<string, string> | undefined, t: Translate): QueryCriterion[] {
  const scope = recipe.default_scope;
  const weekly = recipe.evaluation_week?.unit === "week"
    || scope?.period?.preset === "this_week" || scope?.period?.preset === "last_complete_week"
    || evidence.inputs.some(({ spec }) => spec.whole_period === "week" || spec.time_granularity === "week");
  const defaults = recipe.method_parameters?.[step.method]?.fixed;
  const valueFor = (name: string) => checkedPeriods?.[name] ?? defaults?.[name] ?? step.params[name];
  const used = new Set<string>();
  const criteria: QueryCriterion[] = evidence.inputs.map(({ name, spec, dates, candidates }) => {
    const param = spec.period_parameter;
    if (param) used.add(param);
    const value = param ? valueFor(param) : undefined;
    const period = describe(value, recipe, weekly, t) ?? (param
      ? t(value == null ? "Period chosen when running" : "Period needs checking") : null);
    return { id: name, label: spec.label || (param && manifest?.parameters[param]?.label) || t("Query input"), period, dates, candidates };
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
    criteria.push({ id: `period:${name}`, label, period: period ?? t(value == null ? "Period chosen when running" : "Period needs checking"),
      ...(evidence.inputs.length ? { dates: [], candidates: [] } : evidence.stepDates) });
  }
  if (!criteria.length && (scope?.date_range || scope?.period?.date_range || scope?.period?.preset || recipe.evaluation_week || manifest?.requires_period)) {
    const label = t("Analysis period");
    const value = scope?.date_range ?? scope?.period?.date_range;
    const period = describe(value, recipe, weekly, t) ?? t(weekly ? "Evaluation week" : "Period chosen when running");
    criteria.push({ id: "scope", label, period, ...evidence.stepDates });
  } else if (!criteria.length && (evidence.stepDates.dates.length || evidence.stepDates.candidates.length)) {
    criteria.push({ id: "date-basis", label: t("Query input"), period: null, ...evidence.stepDates });
  }
  return criteria;
}
