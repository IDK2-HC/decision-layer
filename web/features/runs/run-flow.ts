import type { Run, Recipe } from "@/lib/api";
import type { Translate } from "@/lib/i18n";
import { OUTCOME, recipeSteps, type Flow, type FlowEdge } from "@/features/recipes/recipe-flow";

/** Keep the snapshot's slots and layout. Each recorded attempt keeps its own evidence target. */
export function overlayExecution(plan: Flow, recipe: Recipe, run: Run, trace: Flow, t: Translate) {
  const definitions = recipeSteps(recipe);
  const nodes: Flow["nodes"] = plan.nodes.map(node => ({ ...node, inactive: node.index !== -1, disabled: true,
    kind: node.index >= 0 ? t("Not run") : node.kind }));
  const edges: FlowEdge[] = plan.edges.map(edge => ({ ...edge, inactive: true }));
  const slotForRecord = new Map<number, number>();
  const recordForSlot = new Map<number, number>();
  const recipeRecords: number[] = [];
  let nextSlot = definitions.length;
  for (const actual of trace.nodes) {
    if (actual.index === OUTCOME) {
      const outcome = nodes.find(node => node.index === OUTCOME);
      if (outcome) Object.assign(outcome, { inactive: false, disabled: false });
      else nodes.push({ ...actual, use: undefined, inactive: false, disabled: false });
      continue;
    }
    const record = run.steps[actual.index];
    const inRecipe = !run.recipe_invocation || record.invocation_id === run.recipe_invocation.id;
    let slot = -1;
    if (inRecipe) {
      if (recipe.mode === "investigation") slot = definitions.findIndex(step => step.method === record.step.method);
      else {
        // Older pipelines can omit IDs. Only use position if the saved Method also matches.
        slot = definitions.findIndex(step => !!step.id && step.id === record.step.id && step.method === record.step.method);
        const pos = recipeRecords.length;
        if (slot < 0 && definitions[pos] && !definitions[pos].id && definitions[pos].method === record.step.method) slot = pos;
      }
      recipeRecords.push(actual.index);
    }
    const planned = nodes.find(node => node.index === slot && slot >= 0);
    const rendered = { ...actual, use: undefined, inactive: false, disabled: false };
    if (planned && !recordForSlot.has(slot)) Object.assign(planned, rendered, { index: slot });
    else {
      slot = nextSlot++;
      nodes.push({ ...rendered, index: slot });
    }
    recordForSlot.set(slot, actual.index);
    slotForRecord.set(actual.index, slot);
  }
  for (const actual of trace.edges) {
    const from = slotForRecord.get(actual.from);
    const to = actual.to === OUTCOME ? OUTCOME : slotForRecord.get(actual.to);
    if (from === undefined || to === undefined) continue;
    const planned = edges.find(edge => edge.inactive && edge.from === from && edge.to === to && edge.kind === actual.kind &&
      (edge.kind !== "input" || (edge.field === actual.field && (!edge.output || edge.output === actual.output))));
    if (planned) Object.assign(planned, { inactive: false, label: actual.label });
    else edges.push({ ...actual, from, to, extra: true });
  }
  // Pipeline order is recorded by the sequence of its own steps, independent of success.
  for (const edge of edges) {
    if (edge.kind !== "order") continue;
    const from = recordForSlot.get(edge.from), to = recordForSlot.get(edge.to);
    if (to !== undefined && (edge.from === -1 || (from !== undefined && recipeRecords.indexOf(to) === recipeRecords.indexOf(from) + 1))) edge.inactive = false;
  }
  return { nodes, edges, slotForRecord, recordForSlot };
}
