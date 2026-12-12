import type { MethodManifest, PlanStep, Recipe } from "@/lib/api";
import { stepUses, withResultSources } from "./wiring";

type StepLink = { source: "step"; step_id: string; output?: string; select?: string; count?: number; project?: string; label?: string | null };
export const isStepLink = (value: unknown): value is StepLink => !!value && typeof value === "object" && !Array.isArray(value) && (value as StepLink).source === "step";
type SelectionLink = { source: "selection"; name: string };
export const isSelectionLink = (value: unknown): value is SelectionLink => !!value && typeof value === "object" && !Array.isArray(value) && (value as SelectionLink).source === "selection" && typeof (value as SelectionLink).name === "string";
type RowsLink = { source: "rows"; step_id: string; column: string; top?: number | null; rows?: number[] | null; query?: string | null; label?: string | null };
/** Rows of an earlier result read as a condition (ADR-166). */
export const isRowsLink = (value: unknown): value is RowsLink => !!value && typeof value === "object" && !Array.isArray(value) && (value as RowsLink).source === "rows";

function dependsOn(value: unknown, found: Set<string>, selections: Recipe["selections"]) {
  if (typeof value === "string" && value.startsWith("$steps.")) found.add(value.split(".")[1]);
  else if (Array.isArray(value)) value.forEach(item => dependsOn(item, found, selections));
  else if (value && typeof value === "object") {
    if (isStepLink(value) || isRowsLink(value)) found.add(value.step_id);
    if (isSelectionLink(value) && selections?.[value.name]) found.add(selections[value.name].step_id);
    Object.values(value).forEach(item => dependsOn(item, found, selections));
  }
}

/** Same rule as the server's order_steps: a step runs after every step it reads; unlinked steps keep their order. */
export function orderSteps(steps: PlanStep[], selections?: Recipe["selections"]): PlanStep[] | null {
  const ids = new Set(steps.map(step => step.id).filter(Boolean) as string[]);
  const needs = steps.map(step => { const found = new Set<string>(step.uses ?? []); dependsOn(step.bindings, found, selections); dependsOn(step.params, found, selections); return [...found].filter(id => ids.has(id)); });
  const placed = new Set<string>(), ordered: PlanStep[] = [], remaining = steps.map((_, index) => index);
  while (remaining.length) {
    const ready = remaining.find(index => needs[index].every(id => placed.has(id)));
    if (ready === undefined) return null;
    ordered.push(steps[ready]); remaining.splice(remaining.indexOf(ready), 1);
    if (steps[ready].id) placed.add(steps[ready].id!);
  }
  return ordered;
}

function uniqueId(method: string, taken: Set<string>) {
  const base = method.split(".").pop()!.replace(/[^A-Za-z0-9_]/g, "_") || "step";
  let id = base, n = 2;
  while (taken.has(id)) id = `${base}_${n++}`;
  taken.add(id);
  return id;
}

/** Give every step an id so links can name it; existing ids never change. */
export function withStepIds(steps: PlanStep[]): PlanStep[] {
  const taken = new Set(steps.map(step => step.id).filter(Boolean) as string[]);
  return steps.map(step => step.id ? step : { ...step, id: uniqueId(step.method, taken) });
}

/** Condition groups of a Method: each filters parameter and the data tables it applies to. */
export function conditionGroups(manifest?: MethodManifest) {
  const groups = new Map<string, string[]>();
  for (const [table, spec] of Object.entries(manifest?.data_inputs ?? {})) {
    const group = (spec as { filters_parameter?: string | null }).filters_parameter;
    if (group) groups.set(group, [...(groups.get(group) ?? []), table]);
  }
  return groups;
}

/** A condition group's value as a list: fixed conditions and earlier-step choices together. */
export function conditionItems(value: unknown): unknown[] {
  return Array.isArray(value) ? value : value ? [value] : [];
}

/** Store a condition list the way the server compiles it: one earlier-step choice alone stays a single link. */
export function conditionValue(items: unknown[]): unknown {
  if (!items.length) return undefined;
  return items.length === 1 && (isStepLink(items[0]) || isSelectionLink(items[0])) ? items[0] : items;
}

/** A graph connection makes the earlier result available to the later step. */
export function connectSteps(steps: PlanStep[], from: number, to: number, selections?: Recipe["selections"]): { steps?: PlanStep[]; target?: number; error?: "self" | "cycle" | "duplicate" } {
  if (from === to) return { error: "self" };
  const named = withStepIds(steps);
  const sourceId = named[from].id!;
  const target = named[to];
  if (stepUses(target,selections).includes(sourceId)) return { error: "duplicate" };
  const next = { ...target, uses: [...(target.uses ?? []), sourceId] };
  const ordered = orderSteps(named.map((step, index) => index === to ? next : step), selections);
  if (!ordered) return { error: "cycle" };
  return { steps: ordered, target: ordered.indexOf(next) };
}

/** Disconnect an earlier result and the bindings and conditions that read it. */
export function withoutLine(step: PlanStep, sourceId: string, selections?: Recipe["selections"]): PlanStep {
  const reads = (item: unknown): boolean => {
    if (typeof item === "string") return item.startsWith("$steps." + sourceId + ".");
    if (isStepLink(item) || isRowsLink(item)) return item.step_id === sourceId;
    if (isSelectionLink(item)) return selections?.[item.name]?.step_id === sourceId;
    return !!item && typeof item === "object" && Object.values(item).some(reads);
  };
  const bindings = { ...step.bindings };
  for (const [name, value] of Object.entries(bindings)) {
    if (reads(value)) delete bindings[name];
  }
  const params = { ...step.params };
  for (const [name, value] of Object.entries(params)) {
    if (!reads(value)) continue;
    if (Array.isArray(value)) {
      const kept = value.filter(item => !reads(item));
      if (kept.length) { params[name] = kept; continue; }
    }
    delete params[name];
  }
  return { ...step, bindings, params, ...(step.uses ? { uses: step.uses.filter(id => id !== sourceId) } : {}) };
}

/** Change the same authored result references from either the panel or the edge. */
export function changeResultSource(step: PlanStep, sources: string[], selections?: Recipe["selections"],
  previous?: string | null, next?: string | null): PlanStep {
  const cleaned = previous ? withoutLine(step, previous, selections) : step;
  const selected = [...new Set([...sources.filter(id => id !== previous), ...(next ? [next] : [])])];
  return { ...cleaned, uses: [], purpose: withResultSources(cleaned.purpose, selected) };
}

/** Removing a step also removes the conditions other steps read from it. */
export function withoutStep(steps: PlanStep[], index: number, selections?: Recipe["selections"]): PlanStep[] {
  const id = steps[index].id;
  return steps.filter((_, i) => i !== index).map(step => id ? withoutLine(step, id, selections) : step);
}
