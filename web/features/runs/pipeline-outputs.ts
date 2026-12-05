import type { Artifact, Run } from "@/lib/api";
import { stepDependencies } from "@/lib/step-dependencies";

/** Tables actually produced by a completed terminal step named in the Recipe synthesis. */
export function pipelineOutputs(run: Run): { index: number; artifact: Artifact }[] {
  const recipe = run.recipe_snapshot;
  if (run.status !== "completed" || recipe?.mode !== "pipeline" || !recipe.synthesis) return [];
  const used = new Set(recipe.steps.flatMap(step => [...stepDependencies(step, recipe.selections).keys()]));
  return recipe.steps.flatMap(step => {
    if (!step.id || !recipe.synthesis?.contributions[step.id] || used.has(step.id)) return [];
    const index = run.steps.findLastIndex(record =>
      record.step.id === step.id && record.step.method === step.method
      && (!run.recipe_invocation || record.invocation_id === run.recipe_invocation.id));
    const result = run.steps[index]?.result;
    if (result?.status !== "success") return [];
    return result.artifacts.filter(a => a.type === "table" && !!a.title && Array.isArray(a.data))
      .map(artifact => ({ index, artifact }));
  });
}
