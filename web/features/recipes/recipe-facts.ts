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
  const visible = new Map(objects.filter(object => object.public !== false).map(object => [object.ref, object]));
  const bound = new Set<string>();
  let atRunTime = false;
  let needsBinding = false;
  for (const [name, raw] of Object.entries(step.bindings)) {
    const value = scopeBinding(raw, recipe.semantic_scope);
    const selected = new Set<string>();
    refs(value, selected);
    for (const ref of selected) {
      bound.add(ref);
    }
    if (manifest?.roles[name]?.required && selected.size === 0) {
      if (raw && typeof raw === "object" && "source" in raw && raw.source === "input"
          && "name" in raw && typeof raw.name === "string" && recipe.inputs?.[raw.name]) atRunTime = true;
      else needsBinding = true;
    }
  }
  if (manifest) needsBinding ||= openInputs(step, manifest, recipe).some(name => !!manifest.roles[name]);

  const options = new Set<string>();
  refs({ ...step.params, ...recipe.method_parameters?.[step.method]?.fixed }, options);
  const mentioned = new Set(mentions(step.purpose));
  function dateEvidence(columns: string[]) {
    const dateRefs = new Set<string>();
    const candidatesForDate = new Set<string>();
    for (const column of columns) {
      const value = scopeBinding(step.bindings[column], recipe.semantic_scope);
      const candidates = Array.isArray(value) ? value : [value];
      for (const ref of candidates) {
        const field = typeof ref === "string" ? visible.get(ref) : undefined;
        if (field?.kind === "time_dimension") dateRefs.add(field.ref);
        if (field?.kind === "measure" && field.time_dimension && visible.get(field.time_dimension)?.kind === "time_dimension") {
          candidatesForDate.add(field.time_dimension);
        }
      }
    }
    return { dates: [...dateRefs].map(ref => visible.get(ref)!.title),
      candidates: dateRefs.size || !catalogReady ? [] : [...candidatesForDate].map(ref => visible.get(ref)!.title) };
  }
  const inputs = Object.entries(manifest?.data_inputs ?? {}).map(([name, spec]) => {
    const columns = [...new Set([...Object.keys(spec.columns ?? {}), ...(spec.measures ?? []),
      ...(spec.dimensions ?? []), ...(spec.entity ? [spec.entity] : [])])];
    const dates = spec.period_parameter || spec.time_granularity || manifest?.requires_period ? dateEvidence(columns) : { dates: [], candidates: [] };
    return { name, spec, ...dates };
  });
  const exactMentions = new Set([...mentioned].flatMap(name => {
    const candidates = [...visible.values()].filter(field => shortRef(field.ref) === name);
    return candidates.length === 1 ? [candidates[0].ref] : [];
  }));
  const mentionedFields = [...exactMentions].map(ref => visible.get(ref)!);
  const unboundMentions = new Set([...exactMentions].filter(ref => !bound.has(ref) && !options.has(ref)));
  const additionalFields = [...visible.values()].filter(field => !exactMentions.has(field.ref) &&
    (bound.has(field.ref) || options.has(field.ref)));
  const visibleNames = new Set([...exactMentions].map(shortRef));
  const missing = new Set([
    ...[...bound, ...options].filter(ref => !visible.has(ref)).map(shortRef),
    ...[...mentioned].filter(name => !visibleNames.has(name)),
  ]);
  return { atRunTime, needsBinding, unavailable: catalogReady ? missing.size : 0,
    mentionedFields, unboundMentions, additionalFields, inputs, stepDates: dateEvidence(Object.keys(step.bindings)) };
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
