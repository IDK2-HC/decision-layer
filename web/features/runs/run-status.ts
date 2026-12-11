import type { Run } from "@/lib/api";

export type RunDisplayStatus = Run["status"] | "partial";

/** Saving a conclusion can close a Run even when its pipeline stopped early. */
export function runDisplayStatus(run: Run): RunDisplayStatus {
  return run.status === "completed" && !run.preview && run.recipe_snapshot?.mode === "pipeline" &&
    run.recipe_invocation?.completed === false ? "partial" : run.status;
}


export type RunPill = { label: string; tone: "failed" | "success" | "warning" | "running" | "waiting" | "neutral" };

export function runStatusPill(run: Run): RunPill {
  if (runDisplayStatus(run) === "partial") return { label: "Stopped · conclusion saved", tone: "warning" };
  if (run.status === "completed") return { label: "Done", tone: "success" };
  if (run.status === "failed") return { label: "Failed", tone: "failed" };
  if (run.running) return { label: "In progress", tone: "running" };
  if (run.active_skill_step || run.awaiting_wiring) return { label: "Waiting for AI", tone: "waiting" };
  const last = run.steps.at(-1)?.result.status;
  if (run.needs_input || last === "needs_input") return { label: "Input needed", tone: "warning" };
  if (last === "refused") return { label: "Stopped", tone: "warning" };
  return { label: run.steps.length ? "Awaiting conclusion" : "Waiting", tone: "neutral" };
}

export function stepStatusPill(step: Run["steps"][number]): RunPill {
  if (step.skill?.status === "awaiting_agent") return { label: "Waiting for AI", tone: "waiting" };
  switch (step.result.status) {
    case "success": return { label: "Completed", tone: "success" };
    case "failed": return { label: "Failed", tone: "failed" };
    case "refused": return { label: "Not comparable", tone: "warning" };
    case "needs_input": return { label: "Input needed", tone: "warning" };
  }
}
