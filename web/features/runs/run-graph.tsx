"use client";

import { useState } from "react";
import { CubeLink } from "@/components/cube-link";
import { Disclosure } from "@/components/disclosure";
import { FlowGraph, type GraphEdge, type GraphNode, type GraphStatus } from "@/components/flow-graph";
import { ResultHandoffDetails, type HandoffDetails } from "@/components/result-handoff-details";
import type { MethodManifest, Run, SemanticObject } from "@/lib/api";
import { useMethodName } from "@/lib/method-name";
import { useT, type Translate } from "@/lib/i18n";
import { readableValue, RunQueries } from "./run-evidence";
import { stepUses } from "@/features/recipes/wiring";
import { RunStepStrip } from "./run-step-strip";
import s from "./run-graph.module.css";

function citedSteps(run: Run) {
  const reasons = new Map<number, string>();
  const conclusion = run.conclusion;
  if (!conclusion || conclusion.source === "execution") return reasons;
  function add(indices: number[], reason: string) {
    for (const index of indices) {
      if (Number.isInteger(index) && run.steps[index] && !reasons.has(index)) reasons.set(index, reason);
    }
  }
  for (const finding of conclusion.findings ?? []) add(finding.step_indices, finding.text);
  for (const goal of conclusion.goal_outcomes ?? []) {
    if (goal.status === "supported") add(goal.step_indices, goal.reason);
  }
  return reasons;
}

const short = (day: string) => day.slice(5).replace("-", "/");

function seconds(record: Run["steps"][number]) {
  const ms = Date.parse(record.finished_at) - Date.parse(record.started_at);
  return Number.isFinite(ms) && ms >= 0 ? ms < 1000 ? "<1s" : `${(ms / 1000).toFixed(ms < 10000 ? 1 : 0)}s` : null;
}

/** What crossed a line: the chosen values for a narrowing link, otherwise a readable summary. */
function handedOver(resolved: unknown, titles: Map<string, SemanticObject>, t: Translate) {
  if (Array.isArray(resolved) && resolved.length && resolved.every(item => item && typeof item === "object" && "member" in (item as object))) {
    const last = resolved[resolved.length - 1] as { values?: unknown[] };
    const values = (last.values ?? []).map(String);
    if (values.length) return values.length > 1 ? t("{first} and {count} more", { first: values[0], count: values.length - 1 }) : values[0];
  }
  const text = readableValue(resolved, titles, t);
  return text.length > 28 ? `${text.slice(0, 27)}…` : text;
}

export function runGraphStepCount(run: Run) {
  const recorded = new Set(run.steps.map(record => record.step.id));
  const aliases = run.recipe_invocation?.step_id_map ?? {};
  const planned = run.recipe_snapshot?.mode === "pipeline" ? run.recipe_snapshot.steps ?? [] : [];
  return run.steps.length + planned.filter(step => step.id && !recorded.has(aliases[step.id] ?? step.id)).length;
}

export function RunGraph({ run, titles, methods, selected, onSelect }: {
  run: Run; methods: MethodManifest[]; titles: Map<string, SemanticObject>; selected: number;
  onSelect: (index: number, resultLink?: boolean) => void;
}) {
  const t = useT();
  const [detailId, setDetailId] = useState<string | null>(null);
  const methodName = useMethodName(t);
  const byName = new Map(methods.map(method => [method.name, method]));
  const reasons = citedSteps(run);
  const recipe = run.recipe_snapshot;
  const canonicalHandoffs = recipe?.compiled_plan?.handoffs ?? recipe?.handoffs ?? [];
  const invocation = run.recipe_invocation;
  const aliases = invocation?.step_id_map ?? {};
  const hasRecipeSteps = invocation && run.steps.some(record => record.invocation_id === invocation.id);
  const nodes: GraphNode[] = [];
  const edges: GraphEdge[] = [];
  const handoffs = new Map<string, {detail: HandoffDetails; receiver?: number; members?: string[]}>();
  const nodeTitle = (id: string) => nodes.find(node => node.id === id)?.title || id;
  const parameterLabel = (method: MethodManifest | undefined, field?: string | null) => {
    const name = field?.replace(/^(bindings|params)\./, "").split("[")[0];
    return (name && (method?.parameters[name]?.label || method?.roles[name]?.label)) || field || undefined;
  };

  const week = run.scope_resolution?.evaluation_week;
  const range = run.plan?.scope?.date_range as [string, string] | undefined;
  if (recipe && (week || range)) nodes.push({ id: "input", kind: "input", icon: "calendar",
    title: week ? t("Analysis period") : t("Period"), meta: (week ?? range!).map(short).join(" ~ ") });

  const stepIndex = new Map<string, string>();
  run.steps.forEach((record, index) => {
    const method = byName.get(record.step.method.replace(/^method:\/\/([^/]+)\/([^@]+).*$/, "$1.$2")) ?? byName.get(record.step.method);
    const status: GraphStatus = record.skill?.status === "awaiting_agent" ? "waiting"
      : record.result.status === "success" || record.result.status === "failed" || record.result.status === "refused" ? record.result.status : "needs_input";
    const label = record.skill?.status === "awaiting_agent" ? t("Waiting for AI")
      : t(status === "success" ? "Completed" : status === "failed" ? "Failed" : status === "refused" ? "Not comparable" : "Input needed");
    const rows = Array.isArray(record.result.primary?.data) ? record.result.primary!.data.length : null;
    const meta = [rows !== null && status === "success" ? t("{count} rows", { count: rows }) : null, seconds(record)].filter(Boolean).join(" · ");
    const id = `run:${index}`;
    nodes.push({ id, kind: "step", title: method?.label || methodName(record.step.method), status,
      icon: record.skill || method?.implementation === "skill" || method?.agent_executable ? "ai" : "python",
      eyebrow: [String(index + 1), hasRecipeSteps && record.invocation_id !== invocation.id ? t("Additional analysis") : null,
        label, record.agent_wired ? t("AI connected") : null].filter(Boolean).join(" · "), meta: meta || undefined, badge: reasons.has(index) ? t("Evidence") : undefined,
      ariaLabel: t("View step {number} {method} result", { number: index + 1, method: method?.label || methodName(record.step.method) }) });
    for (const input of record.input_resolutions ?? []) {
      const alias = input.source.source === "selection" && typeof input.source.name === "string" ? recipe?.selections?.[input.source.name] : null;
      const sourceId = input.selection?.step_id ?? alias?.step_id ?? input.source.step_id;
      const from = typeof sourceId === "string" ? stepIndex.get(sourceId) : undefined;
      if (!["step", "rows", "selection"].includes(String(input.source.source)) || !from || edges.some(edge => edge.from === from && edge.to === id)) continue;
      const edgeId = `${from}>${record.step.id || id}`;
      const values = readableValue(input.resolved, titles, t);
      edges.push({ id: edgeId, from, to: id, kind: input.source.source === "selection" || input.source.project === "filters" || input.source.source === "rows" ? "narrow" : "data",
        label: handedOver(input.resolved, titles, t), title: values });
      const output = input.selection?.output ?? alias?.output ?? input.source.label ?? input.source.output;
      const members = Array.isArray(input.resolved) ? input.resolved.flatMap(value =>
        value && typeof value === "object" && "member" in value && typeof value.member === "string" && titles.has(value.member)
          ? [value.member] : [],
      ) : [];
      handoffs.set(edgeId, {receiver:index,members:[...new Set(members)],detail: {
        status:"recorded",source:nodeTitle(from),target:nodeTitle(id),output:typeof output === "string" ? output : undefined,
        input:parameterLabel(method,input.field),values,reason:input.selection?.reason,ranks:input.selection?.ranks,
      }});
    }
    // A line of the Recipe that this step did not narrow by: the AI read that result as context only (ADR-166).
    const planned = recipe?.steps?.find(step => step.id && step.id === record.step.id);
    for (const used of planned ? stepUses(planned, recipe?.selections) : []) {
      const from = stepIndex.get(used);
      if (from && !edges.some(edge => edge.from === from && edge.to === id))
        edges.push({ id: `${from}>${id}`, from, to: id, kind: "data", label: t("Context only"), title: t("This step saw the result but did not narrow by it.") });
    }
    // The runtime resolves step IDs against the latest preceding record with that ID.
    if (record.step.id) stepIndex.set(record.step.id, id);
  });

  // Recipe steps the Run never reached stay visible, greyed, so the procedure reads whole.
  if (recipe?.mode === "pipeline") (recipe.steps ?? []).forEach((step, index) => {
    if (!step.id || stepIndex.has(aliases[step.id] ?? step.id)) return;
    const method = byName.get(step.method);
    const id = `plan:${index}`;
    const waiting = run.awaiting_wiring?.step_id === (aliases[step.id] ?? step.id);
    nodes.push({ id, kind: "step", selectable: false, status: waiting ? "waiting" : "skipped", icon: method?.implementation === "skill" || method?.agent_executable ? "ai" : "python",
      title: method?.label || methodName(step.method), eyebrow: `${index + 1} · ${waiting ? t("Waiting for the AI to connect") : t("Not run")}` });
    const awaiting = waiting ? run.awaiting_wiring : null;
    const choices = Object.values(awaiting?.selections ?? {});
    const planned = canonicalHandoffs.filter(handoff => handoff.to_step_id === step.id);
    const sources = new Set([
      ...stepUses(step, recipe.selections),
      ...planned.map(handoff => handoff.from_step_id),
      ...choices.map(choice => choice.step_id),
      ...(awaiting?.uses ?? []).filter(use => use.link?.kind === "ai").map(use => use.step_id),
    ]);
    for (const used of sources) {
      const source = used && (stepIndex.get(used) ?? stepIndex.get(aliases[used]));
      if (!source || edges.some(edge => edge.from === source && edge.to === id)) continue;
      const choice = choices.find(item => item.step_id === used);
      const edgeId = `${source}>${step.id}`;
      const proposal = planned.find(handoff => handoff.from_step_id === used || aliases[handoff.from_step_id] === used);
      const input = choice?.target_input ?? proposal?.target_input;
      const label = parameterLabel(method, input);
      edges.push({ id: edgeId, from: source, to: id, kind: "pending", label:label || t(waiting ? "Pending handoff" : "Possible handoff") });
      handoffs.set(edgeId, {detail:{status:waiting ? "pending" : "planned",source:nodeTitle(source),target:nodeTitle(id),
        output:choice?.output ?? proposal?.output,input:label}});
    }
    stepIndex.set(step.id, id);
  });

  if (nodes.some(node => node.id === "input")) for (const node of nodes) {
    if (node.kind === "step" && !edges.some(edge => edge.to === node.id)) edges.push({ id: `input>${node.id}`, from: "input", to: node.id, kind: "input" });
  }

  const concluded = run.conclusion && run.conclusion.source !== "execution";
  if (concluded || recipe?.synthesis || recipe?.answer) {
    nodes.push({ id: "result", kind: "result", status: concluded ? undefined : "skipped",
      title: (recipe?.answer && byName.get(recipe.answer.method)?.label) || recipe?.synthesis?.title || t("Run conclusion"),
      icon: recipe?.answer ? "ai" : "flag", meta: concluded ? t("Conclusion recorded") : t("No conclusion yet") });
    const ends = nodes.filter(node => node.kind === "step" && !edges.some(edge => edge.from === node.id)).map(node => node.id);
    ends.forEach(from => edges.push({ id: `${from}>result`, from, to: "result", kind: "result" }));
  }

  function select(id: string) {
    if (id === "result") {
      const answer = document.getElementById("run-answer");
      answer?.focus({ preventScroll: true });
      answer?.scrollIntoView({ block: "start", behavior: "smooth" });
    } else if (id.startsWith("run:")) onSelect(Number(id.slice(4)));
  }

  const selectedHandoff = detailId ? handoffs.get(detailId) : undefined;
  const receivingStep = selectedHandoff?.receiver === undefined ? undefined : run.steps[selectedHandoff.receiver];
  const receivingQueries = receivingStep?.result.provenance.queries.length ? [receivingStep.result]
    : receivingStep?.skill?.queries.flatMap(query => query.result?.provenance.queries.length ? [query.result] : []) ?? [];

  const stepCount = nodes.filter(node => node.kind === "step").length;
  return <section id="run-analysis-path" className={s.section} aria-label={t("Run graph")}>
    <div className={s.heading}><h2>{t(recipe ? "Recipe execution path" : "Analysis path for this question")}</h2><span>{t("{count} steps", { count: stepCount })}</span></div>
    {stepCount <= 1 ? <RunStepStrip nodes={nodes} selected={`run:${selected}`} onSelect={select} /> :
    <FlowGraph fitContent flush label={t("Run graph")} nodes={nodes} edges={edges} selected={`run:${selected}`} onSelect={select}
      pickedEdge={selectedHandoff ? detailId : null} onEdgePick={id => {
        const handoff = id ? handoffs.get(id) : undefined;
        setDetailId(handoff ? id : null);
        if (handoff?.receiver !== undefined) onSelect(handoff.receiver, true);
      }} />}
    <ResultHandoffDetails detail={selectedHandoff?.detail} onClose={() => setDetailId(null)}>
      {selectedHandoff?.members?.map(ref => <p key={ref}><CubeLink semanticRef={ref}>{titles.get(ref)?.title}</CubeLink></p>)}
      {receivingQueries.length > 0 && <Disclosure summary={t("Receiving step queries")}>
        {receivingQueries.map((result, index) => <RunQueries key={index} result={result} />)}
      </Disclosure>}
      {selectedHandoff?.receiver !== undefined && <p><button type="button" className="dl-btn dl-btn-secondary" onClick={() => {
        setDetailId(null); onSelect(selectedHandoff.receiver!, true);
      }}>{t("View receiving step inputs")}</button></p>}
    </ResultHandoffDetails>
  </section>;
}
