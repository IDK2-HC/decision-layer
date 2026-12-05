import type { Run } from "@/lib/api";

export type RunDisplayStatus = Run["status"] | "partial";

/** Saving a conclusion can close a Run even when its pipeline stopped early. */
export function runDisplayStatus(run: Run): RunDisplayStatus {
  return run.status === "completed" && !run.preview && run.recipe_snapshot?.mode === "pipeline" &&
    run.recipe_invocation?.completed === false ? "partial" : run.status;
}
