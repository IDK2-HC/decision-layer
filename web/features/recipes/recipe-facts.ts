import type { MethodManifest, PlanStep, Recipe, SemanticObject } from "@/lib/api";
import { mentions, openInputs, shortRef } from "./wiring";

function refs(value: unknown, found: Set<string>) {
  if (typeof value === "string" && value.startsWith("cube://")) found.add(value);
  else if (Array.isArray(value)) value.forEach(item => refs(item, found));
  else if (value && typeof value === "object") Object.values(value).forEach(item => refs(item, found));
}

function scopeBinding(value: unknown, scope: Recipe["semantic_scope"]): unknown {
  if (Array.isArray(value)) return value.map(item => scopeBinding(item, scope)).flat();
  if (value === "$scope.primary_metric") return scope.primary_metric;
  if (value === "$scope.related_metrics") return scope.related_metrics;
  if (value === "$scope.preferred_dimensions") return scope.preferred_dimensions;
  const item = typeof value === "string" && /^\$scope\.(related_metrics|preferred_dimensions)\.(\d+)$/.exec(value);
  if (item) return (item[1] === "related_metrics" ? scope.related_metrics : scope.preferred_dimensions)[Number(item[2])];
  return value;
}

export function stepFields(step: PlanStep, manifest: MethodManifest | undefined, recipe: Recipe, objects: SemanticObject[], catalogReady: boolean) {
  const byRef = new Map(objects.map(object => [object.ref, object]));
  const bound = new Set<string>();
  let atRunTime = false;
  for (const [name, raw] of Object.entries(step.bindings)) {
    const value = scopeBinding(raw, recipe.semantic_scope);
    const values = Array.isArray(value) ? value : [value];
    refs(value, bound);
    const role = manifest?.roles[name];
    const hasInput = Array.isArray(raw) ? raw.length > 0 : raw != null && raw !== "";
    if (hasInput && (role?.kind === "measure" || role?.accepted_kinds?.includes("measure"))
      && (values.length === 0 || values.some(item => typeof item !== "string" || !item.startsWith("cube://")))) atRunTime = true;
  }
  if (manifest) {
    atRunTime ||= openInputs(step, manifest, recipe).some(name => {
      const role = manifest.roles[name];
      return role?.kind === "measure" || role?.accepted_kinds?.includes("measure");
    });
  }
  const options = new Set<string>();
  refs(step.params, options);
  const mentioned = new Set(mentions(step.purpose));
  const fields = objects.filter(field => field.public !== false &&
    (bound.has(field.ref) || options.has(field.ref) || mentioned.has(shortRef(field.ref))));
  if (!catalogReady) return { atRunTime, unavailable: [], fields };
  const visibleNames = new Set(objects.map(object => shortRef(object.ref)));
  const unavailable = [...new Set([
    ...[...bound, ...options].filter(ref => !byRef.has(ref)).map(shortRef),
    ...[...mentioned].filter(name => !visibleNames.has(name)),
  ])];
  return { atRunTime, unavailable, fields };
}

/** Estimate from registered Method inputs; an agent-executed Skill can try up to 12 queries. */
export function estimatedQueries(recipe: Recipe, methods: MethodManifest[]) {
  const byVersion = new Map(methods.map(method => [`${method.name}@${method.version}`, method]));
  const byName = new Map(methods.map(method => [method.name, method]));
  return recipe.steps.reduce((sum, step) => {
    const method = step.method_version ? byVersion.get(`${step.method}@${step.method_version}`) : byName.get(step.method);
    if (!method) return sum;
    return sum + (method.implementation === "skill" ? (method.agent_executable ? 12 : 0) : Math.max(1, Object.keys(method.data_inputs ?? {}).length));
  }, 0);
}

/** Steps pinned to a tool version other than the installed one. */
export function pinnedSteps(recipe: Recipe, methods: MethodManifest[]) {
  return recipe.steps.map((step, index) => ({ step, index, latest: methods.find(item => item.name === step.method) }))
    .filter(({ step, latest }) => step.method_version && latest && step.method_version !== latest.version);
}
