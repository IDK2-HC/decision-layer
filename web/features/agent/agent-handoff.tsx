"use client";
import { useState } from "react";
import { Copy, ExternalLink, Sparkles } from "lucide-react";
import type { Recipe, Run } from "@/lib/api";
import { useT, type Translate } from "@/lib/i18n";
import s from "./agent-handoff.module.css";

/** Steps written as Markdown run in the user's AI client, which records each query in the same Run. */
export function recipeMayRequestCandidates(recipe: Recipe): boolean {
  return recipe.steps.some((step, index) => Boolean(step.uses?.length || index > 0 && step.purpose?.trim()))
    || Object.values(recipe.selections ?? {}).some(selection => selection.select === "agent");
}

export function recipePrompt(recipe: Recipe, t: Translate, question?: string) {
  return [
    t("Use Recipe {name} in Decision Layer MCP.", { name: `${recipe.name}@${recipe.version}` }),
    // The description says what the procedure is for; it is not the question and carries no period.
    question || t("Run this procedure now. It is for: {description}", { description: recipe.description || recipe.name }),
    t("Take the period from the question. If it names none, start without a period: the Recipe's tools set it."),
    recipeMayRequestCandidates(recipe) && t("When the Run requests ranked candidates, choose them once in MCP from the recorded ranking and reuse that choice in the following steps."),
    t("If a step stops (a tie, missing data or a failed query), do not fill it in; say which step stopped and why."),
    t("Return the Run link, executed Methods, and the periods and filters used."),
  ].filter(Boolean).join("\n");
}

export function scheduledPrompt(recipe: Recipe, t: Translate, cadence: string, endpoint: string) {
  return [
    t("Create a local desktop scheduled task named {title}. Schedule: {cadence}.", { title: recipe.title || recipe.name, cadence }),
    t("At each scheduled time, use the Decision Layer MCP connection at {endpoint} to create a new Run of the latest published Recipe {name}.", { endpoint, name: recipe.name }),
    t("Leave the period unspecified so the Recipe resolves it at run time. If it needs clarification, stop and report what is missing."),
    recipeMayRequestCandidates(recipe) && t("When the Run requests ranked candidates, choose them once in MCP from the recorded ranking and reuse that choice in the following steps."),
    t("If a step stops (a tie, missing data or a failed query), do not fill it in; report which step stopped and why."),
    t("Reply with at most three items to check first, each with the step it comes from, then the Run link."),
  ].filter(Boolean).join("\n");
}

export function runPrompt(run: Run, t: Translate, stepNumber?: number) {
  const awaiting = run.awaiting_wiring;
  const choosesCandidates = !!Object.keys(awaiting?.selections ?? {}).length;
  return [
    t("Continue Decision Layer Run {id}.", { id: run.id }),
    run.needs_input ? t("Read needs_input with get_run. Ask me to confirm the period, then call set_run_scope to resume.")
      : choosesCandidates ? t("Read awaiting_wiring.selections with get_run. Choose candidates once from the recorded ranks using the Run question and step instructions. Pass their ranks and your reason as selection_choices to run_step, then continue the Recipe.")
      : awaiting ? t("Step {number} leaves its inputs to you. Read awaiting_wiring with get_run, connect the step with run_step and continue the Recipe.", { number: awaiting.step_index + 1 })
      : stepNumber ? t("Step {number} is waiting for the AI. Read it with get_run, run its queries and finish the step.", { number: stepNumber })
      : t("Read get_run and continue with run_step or complete_run as appropriate."),
    t("Keep the original question and scope. Return the Run link when done."),
    run.plan.question ? `\n${t("Original question")}: ${run.plan.question}` : "",
  ].filter(Boolean).join("\n");
}

const clients = [
  { id: "claude", label: "Claude", href: (prompt: string) => `https://claude.ai/new?q=${encodeURIComponent(prompt)}`, external: true },
  { id: "claude-code", label: "Claude Code", href: (prompt: string) => `claude://code/new?q=${encodeURIComponent(prompt)}`, external: false },
  { id: "codex", label: "Codex", href: (prompt: string) => `codex://threads/new?prompt=${encodeURIComponent(prompt)}`, external: false },
] as const;

export const desktopAgentClients = clients.slice(1);

/** Copy the prepared question first, then open the client: the copy works even where a link ignores it. */
export function AskAgent({ prompt, label, hint, primary = true, showPrompt = false }: {
  prompt: string; label: string; hint?: string; primary?: boolean; showPrompt?: boolean;
}) {
  const t = useT();
  const [state, setState] = useState<"copied" | "failed" | null>(null);
  async function copy() {
    try { await navigator.clipboard.writeText(prompt); setState("copied"); } catch { setState("failed"); }
  }
  async function open(client: typeof clients[number]) {
    await copy();
    if (client.external) window.open(client.href(prompt), "_blank", "noopener");
    else window.location.href = client.href(prompt);
  }
  return <div className={s.ask}>
    <button type="button" className={`dl-btn ${primary ? "dl-btn-primary" : "dl-btn-secondary"} dl-btn-block`} onClick={() => void open(clients[0])}>
      <Sparkles size={15} aria-hidden="true" />{label}<ExternalLink size={13} aria-hidden="true" />
    </button>
    <div className={s.others}>
      {desktopAgentClients.map(client => <button key={client.id} type="button" className="dl-btn dl-btn-ghost" onClick={() => void open(client)}>{client.label}</button>)}
      <button type="button" className="dl-btn dl-btn-ghost" onClick={() => void copy()}><Copy size={13} aria-hidden="true" />{t("Copy question")}</button>
    </div>
    {state === "copied" && <p className={s.status} role="status">{t("Question copied. Paste it into a new conversation if it is not filled in.")}</p>}
    {state === "failed" && <p className={s.status} role="alert">{t("Could not copy the question. Copy it from below.")}</p>}
    {hint && !state && <p className={s.hint}>{hint}</p>}
    {(showPrompt || state === "failed") && <pre className={s.prompt}>{prompt}</pre>}
  </div>;
}
