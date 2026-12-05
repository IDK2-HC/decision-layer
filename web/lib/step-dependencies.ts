import type { PlanStep, Recipe } from "./api";

export function stepDependencies(step: Pick<PlanStep, "bindings" | "params">, selections?: Recipe["selections"]) {
  const dependencies = new Map<string, Set<string>>();

  function find(value: unknown, input: string) {
    if (typeof value === "string") {
      const id = value.match(/^\$steps\.([^.]+)\./)?.[1];
      if (id) add(id, input);
    } else if (Array.isArray(value)) {
      value.forEach(item => find(item, input));
    } else if (value && typeof value === "object") {
      const ref = value as Record<string, unknown>;
      if (["step", "rows"].includes(String(ref.source)) && typeof ref.step_id === "string") add(ref.step_id, input);
      else if (ref.source === "selection" && typeof ref.name === "string" && selections?.[ref.name]) add(selections[ref.name].step_id, input);
      else if (ref.source !== "input") Object.values(ref).forEach(item => find(item, input));
    }
  }

  function add(stepId: string, input: string) {
    const fields = dependencies.get(stepId) ?? new Set<string>();
    fields.add(input);
    dependencies.set(stepId, fields);
  }

  for (const [input, value] of Object.entries(step.bindings)) find(value, input);
  for (const [input, value] of Object.entries(step.params)) find(value, input);
  return dependencies;
}
