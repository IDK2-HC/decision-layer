import type { MethodManifest, PlanStep, Recipe } from "@/lib/api";
import type { Translate } from "@/lib/i18n";
import { methodName } from "@/lib/method-name";
import { parameterLabel } from "./editor-model";

export const OUTCOME = -2;
export interface FlowNode {
  index: number; title: string; kind?: string; use?: string; ariaLabel?: string; workflowId?: string;
  inactive?: boolean; disabled?: boolean; inputText?:string; outputText?:string;
  /** Presentation only: colours the node's status dot. */
  status?: "success" | "failed" | "refused" | "waiting" | "needs_input" | "step";
}
export interface FlowEdge {
  from: number; to: number; kind: "input" | "order" | "outcome"; label: string;
  field?: string; output?: string; inactive?: boolean; extra?: boolean;
}
export interface Flow { nodes: FlowNode[]; edges: FlowEdge[] }

export function recipeSteps(recipe: Recipe): PlanStep[] {
  return recipe.mode === "pipeline" ? recipe.steps : recipe.allowed_methods.map(method => ({ method, bindings: {}, params: {} }));
}

export function recipeFlow(recipe: Recipe, steps: PlanStep[], methods: MethodManifest[], t: Translate, metric: string, editing = false): Flow {
  const synthesis = recipe.synthesis;
  const registry = new Map(methods.map(method => [method.name, method]));
  const nodes: FlowNode[] = steps.map((step, index) => {
    const method = registry.get(step.method);
    return { index, title: method?.label || methodName(step.method, t),
      kind: method && t(method.agent_executable ? "Skill · AI execution" : method.implementation === "skill" ? "Skill instructions" : "Python function"),
      use: synthesis?.contributions[step.method] };
  });
  const edges: FlowEdge[] = [];
  if (!synthesis && !steps.length) {
    nodes.unshift({ index: -1, title: metric, kind: t("Analysis subject"), workflowId: "scope", use: recipe.description || t("Enter the analysis purpose") });
  }
  for (const link of recipe.result_links ?? []) {
    const from = steps.findIndex(step => step.method === link.from_method);
    const to = steps.findIndex(step => step.method === link.to_method);
    if (from < 0 || to < 0) continue;
    const input = registry.get(link.to_method)?.parameters[link.parameter]?.label || parameterLabel(link.parameter, t);
    edges.push({ from, to, kind: "input", field: link.parameter, output: link.output,
      label: `${link.label || link.output} · ${t("Top {count}", { count: link.count })} → ${input}` });
  }
  steps.forEach((step, to) => {
    const contribution = synthesis?.contributions[step.method];
    if (contribution) edges.push({ from: to, to: OUTCOME, kind: "outcome", label: contribution });
  });
  if (synthesis || (steps.length && editing)) nodes.push({ index: OUTCOME, title: synthesis?.title || t("Add final result"), kind: t("Final result") });
  return { nodes, edges };
}
