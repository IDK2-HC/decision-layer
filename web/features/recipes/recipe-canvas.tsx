"use client";

import { useMemo, useState } from "react";
import { Plus } from "lucide-react";
import { FlowGraph, type GraphEdge, type GraphNode } from "@/components/flow-graph";
import { ResultHandoffDetails } from "@/components/result-handoff-details";
import { CubeLink } from "@/components/cube-link";
import type { MethodManifest, PlanStep, Recipe, ResultHandoffPreview } from "@/lib/api";
import { useT, type Translate } from "@/lib/i18n";
import { methodName } from "@/lib/method-name";
import { OUTCOME } from "./investigation-map";
import { changeResultSource, isSelectionLink } from "./step-order";
import { instructionText, readableInstruction, resultSources, wiringOf } from "./wiring";
import type { SemanticObject } from "@/lib/api";
import { useCatalog } from "@/lib/hooks";
import { stepDependencies } from "@/lib/step-dependencies";
import s from "./recipe-canvas.module.css";

type StepLink = { source: "step"; step_id: string; output?: string; select?: string; count?: number; project?: string; label?: string | null };
const isLink = (value: unknown): value is StepLink => !!value && typeof value === "object" && (value as StepLink).source === "step";
const isInput = (value: unknown) => !!value && typeof value === "object" && ["input", "period"].includes(String((value as { source?: string }).source));

type Link = { from: number; to: number; param?: string; count: number; kind: "narrow" | "data" | "pending";
  label?: string; agent?: boolean; selection?: string; hint?: ResultHandoffPreview };

function links(steps: PlanStep[], selections: Recipe["selections"]): Link[] {
  const index = new Map(steps.map((step, i) => [step.id ?? "", i]));
  const found: Link[] = [];
  steps.forEach((step, to) => {
    for (const [param, value] of Object.entries(step.params)) {
      // A condition list may hold several earlier-step choices next to fixed conditions.
      for (const item of Array.isArray(value) ? value : [value]) {
        const rows = item && typeof item === "object" && (item as { source?: string }).source === "rows" ? item as { step_id: string; top?: number; rows?: number[]; label?: string } : null;
        if (rows && index.has(rows.step_id)) found.push({ from: index.get(rows.step_id)!, to, param, count: rows.top ?? rows.rows?.length ?? 1, kind: "narrow", label: rows.label || undefined });
        if (isLink(item) && index.has(item.step_id)) found.push({ from: index.get(item.step_id)!, to, param, count: item.select === "first" ? 1 : item.count ?? 1, kind: "narrow", label: item.label || undefined });
        if (isSelectionLink(item)) {
          const source = selections?.[item.name];
          if (source && index.has(source.step_id)) found.push({ from: index.get(source.step_id)!, to, param, count: source.count ?? 0, kind: "narrow", label: source.label || undefined, selection: item.name });
        }
      }
    }
    const dependencies = stepDependencies(step, selections);
    for (const id of new Set([...dependencies.keys(), ...(step.uses ?? [])])) {
      const from = index.get(id);
      if (from !== undefined && !found.some(link => link.from === from && link.to === to)) {
        found.push({ from, to, count: 0, kind: "data" });
      }
    }
  });
  return found;
}

function fieldsText(step: PlanStep, titleFor: (ref: string) => string) {
  const refs = Object.values(step.bindings).flatMap(value => Array.isArray(value) ? value : [value]).filter((value): value is string => typeof value === "string" && value.includes("://"));
  const titles = [...new Set(refs.map(titleFor))];
  return titles.length > 3 ? `${titles.slice(0, 3).join(" · ")} +${titles.length - 3}` : titles.join(" · ");
}

const edgeKey = (link: Link) => `${link.kind}:${link.from}:${link.to}:${link.param ?? ""}${link.selection ? `:${link.selection}` : ""}`;

function graph(recipe: Recipe, steps: PlanStep[], methods: MethodManifest[] | null | undefined, titleFor: (ref: string) => string, t: Translate, objects: SemanticObject[], hints: ResultHandoffPreview[], canonical: boolean, editable: boolean) {
  const byName = new Map(methods?.map(method => [method.name, method]));
  const found = canonical ? [] : links(steps, recipe.selections);
  const indices = new Map(steps.map((step, index) => [step.id || `step_${index + 1}`, index]));
  for (const hint of hints) {
    const from = indices.get(hint.from_step_id), to = indices.get(hint.to_step_id);
    if (from !== undefined && to !== undefined && from < to) {
      const existing = found.find(link => link.from === from && link.to === to && !link.param);
      if (found.some(link => link.from === from && link.to === to && link.param)) continue;
      const humanOutput = hint.output && /[^a-zA-Z0-9_.]/.test(hint.output) ? hint.output : null;
      const target = byName.get(steps[to].method);
      const targetName = hint.target_input.replace(/^params\./, "");
      const label = humanOutput || target?.parameters[targetName]?.label || (hint.member && titleFor(hint.member)) || t("Possible handoff");
      if (existing) Object.assign(existing, { label, hint });
      else found.push({ from, to, kind: "pending", param: hint.target_input, count: 0, label, hint });
    }
  }
  const nodes: GraphNode[] = [];
  const edges: GraphEdge[] = [];
  // The question sets the period (ADR-157), so only non-advanced values asked when the Run starts get a node.
  const visibleInputs = Object.entries(recipe.inputs ?? {}).filter(([, spec]) => spec.ui_group !== "advanced" && spec.ui_group !== "hidden");
  const runInput = visibleInputs.length > 0;
  if (runInput) nodes.push({ id: "input", kind: "input", icon: "calendar", title: t("Run input"),
    meta: visibleInputs.map(([name, spec]) => spec.label || name).join(" · ") });
  steps.forEach((step, index) => {
    const method = byName.get(step.method);
    const wiring = wiringOf(step, method, recipe);
    const title = method?.label || methodName(step.method, t);
    nodes.push({ id: `step:${index}`, kind: "step", title,
      icon: !method && methods ? "missing" : method?.agent_executable || method?.implementation === "skill" ? "ai" : "python",
      eyebrow: [index + 1, method ? t(method.implementation === "skill" ? "Skill" : "Python") : methods ? t("Not installed") : null].filter(Boolean).join(" · "),
      meta: (wiring === "agent" ? readableInstruction(instructionText(step.purpose), objects) : fieldsText(step, titleFor)) || readableInstruction(instructionText(step.purpose), objects) || undefined,
      badge: recipe.authoring === "natural" ? undefined : wiring === "agent" ? t("AI connects") : wiring === "partial" ? t("Partly fixed") : undefined,
      foot: Object.values(method?.result_outputs ?? {}).map(output => output.label).filter(Boolean).join(" · ") || undefined,
      canReceive: !!method, canSend: !!method,
      ariaLabel: `${t("Step {number}", { number: index + 1 })} · ${title}` });
    const fed = found.some(link => link.to === index);
    // Every step starts from the Run's period unless an earlier step feeds it; a step the AI connects picks its periods then.
    if (runInput && !fed && (Object.values(step.params).some(isInput) || wiring !== "fixed")) edges.push({ id: `input:${index}`, from: "input", to: `step:${index}`, kind: "input" });
  });
  for (const link of found) {
    const label = link.kind === "narrow" ? link.label || (link.selection ? t("Shared candidates") : t("Top {count}", { count: link.count }))
      : link.label || (link.agent ? t("Uses earlier result") : t("Passes its result"));
    edges.push({ id: edgeKey(link), from: "step:" + link.from, to: "step:" + link.to, kind: link.kind,
      label, title: link.kind === "narrow" && !link.selection ? t("Narrow to top {count}", { count: link.count }) : undefined,
      canDisconnect: link.kind !== "pending" });
  }
  if (recipe.answer) {
    // The answer is a Skill guide the AI follows when it writes the Run's answer; it reads every step.
    const pin = !editable ? recipe.answer.version : undefined;
    const skill = methods?.find(method => method.name === recipe.answer?.method && (!pin || method.version === pin));
    const hint = t("Answer · written by the AI with this guide");
    nodes.push({ id: "outcome", kind: "result", icon: "ai",
      title: skill?.label || (pin ? t("Answer guide (Skill)") : recipe.answer.method),
      meta: pin ? `v${pin} · ${hint}` : hint });
    steps.forEach((_, index) => { if (!found.some(link => link.from === index)) edges.push({ id: `outcome:${index}`, from: `step:${index}`, to: "outcome", kind: "result" }); });
  } else if (recipe.synthesis) {
    nodes.push({ id: "outcome", kind: "result", icon: "flag", title: recipe.synthesis.title, meta: t("Final result") });
    const contributing = steps.map((step, index) => step.id && recipe.synthesis!.contributions[step.id] ? index : -1).filter(index => index >= 0);
    const ends = contributing.length ? contributing : steps.map((_, index) => index).filter(index => !found.some(link => link.from === index));
    ends.forEach(index => edges.push({ id: `outcome:${index}`, from: `step:${index}`, to: "outcome", kind: "result" }));
  }
  return { nodes, edges, found };
}

const noHandoffs: ResultHandoffPreview[] = [];

export function RecipeCanvas({ recipe, checkedHandoffs, steps, methods, titleFor, selected, onSelect, onChange, onAdd, addBlocked }: {
  recipe: Recipe; steps: PlanStep[]; methods: MethodManifest[] | null | undefined; titleFor: (ref: string) => string;
  checkedHandoffs?: ResultHandoffPreview[];
  selected: number; onSelect: (index: number, focus?: string) => void; onChange?: (recipe: Recipe) => void; onAdd?: () => void;
  addBlocked?: string;
}) {
  const t = useT();
  const { objects } = useCatalog();
  const editable = !!onChange && recipe.authoring === "natural";
  const [notice, setNotice] = useState("");
  const [detailId, setDetailId] = useState<string | null>(null);
  const plan = checkedHandoffs ?? recipe.compiled_plan?.handoffs;
  const hints = plan ?? recipe.handoffs ?? noHandoffs;
  const canonical = plan != null;
  const { nodes, edges, found } = useMemo(() => {
    const built = graph(recipe, steps, methods, titleFor, t, objects, hints, canonical, editable);
    if (editable && !recipe.answer && !recipe.synthesis) built.nodes.push({ id: "outcome", kind: "result", icon: "ai", status: "skipped", title: t("Add an answer guide"), meta: t("Optional") });
    return built;
  }, [recipe, steps, methods, titleFor, t, editable, objects, hints, canonical]);
  const selectedId = selected === OUTCOME ? "outcome" : selected >= 0 ? `step:${selected}` : null;
  const detailLink = detailId ? found.find(link => edgeKey(link) === detailId) : undefined;
  const stepTitle = (index: number) => methods?.find(method => method.name === steps[index].method)?.label || methodName(steps[index].method, t);
  const hint = detailLink?.hint;
  const inputName = hint?.target_input ?? detailLink?.param;
  const inputLabel = detailLink && inputName && methods?.find(method => method.name === steps[detailLink.to].method)
    ?.parameters[inputName.replace(/^params\./, "")]?.label;

  function pickEdge(id: string | null) {
    const link = found.find(item => edgeKey(item) === id);
    setDetailId(link && id ? id : null);
    if (link) onSelect(link.to, "purpose");
  }

  function changeSource(to: number, previous?: number, next?: number) {
    if (!onChange) return;
    const receiver = steps[to];
    const source = next === undefined ? null : steps[next]?.id;
    if (!receiver || next !== undefined && (!source || next >= to)) {
      setNotice(t("Choose a result from an earlier step."));
      return;
    }
    const oldSource = previous === undefined ? null : steps[previous]?.id;
    const available = resultSources(receiver.purpose) ?? found
      .filter(link => link.to === to)
      .map(link => steps[link.from]?.id)
      .filter((id): id is string => !!id);
    onChange({ ...recipe, steps: steps.map((step, index) => index === to
      ? changeResultSource(receiver, available, recipe.selections, oldSource, source)
      : step) });
    setDetailId(null);
    setNotice("");
    onSelect(to, "purpose");
  }

  function connect(sourceId: string, targetId: string) {
    if (!sourceId.startsWith("step:") || !targetId.startsWith("step:")) return;
    const from = Number(sourceId.split(":")[1]), to = Number(targetId.split(":")[1]);
    if (!found.some(link => link.from === from && link.to === to)) changeSource(to, undefined, from);
  }

  // An empty Recipe starts with one obvious action: add the first tool.
  if (editable && onAdd && !steps.length) return <section className={s.canvas} aria-label={t("Analysis flow")}>
    <div className={s.empty}>
      <button type="button" className={s.firstTool} disabled={!!addBlocked} onClick={onAdd}><Plus size={18} />{t("Add analysis tool")}</button>
      {addBlocked && <p role="status">{addBlocked}</p>}
    </div>
  </section>;

  return <section className={s.canvas} aria-label={t("Analysis flow")}>
    {(editable || notice) && <div className={s.toolbar}>
      {editable && onAdd && <button type="button" className={s.add} onClick={onAdd}><Plus size={14} />{t("Add step")}</button>}
      {notice && <p className={s.notice} role="alert">{notice}</p>}
    </div>}
    <FlowGraph label={t("Analysis flow")} nodes={nodes} edges={edges} selected={selectedId} editable={editable} minHeight={editable ? 480 : 0}
      pickedEdge={detailId} onEdgePick={pickEdge}
      onSelect={id => id !== "input" && onSelect(id === "outcome" ? OUTCOME : Number(id.split(":")[1]))}
      onBackground={() => onSelect(-1)}
      onConnect={editable ? connect : undefined} />
    <ResultHandoffDetails detail={detailLink ? {
      status: "planned", source: stepTitle(detailLink.from), target: stepTitle(detailLink.to), output: hint?.output || detailLink.label,
      input: [inputLabel || inputName, hint?.member && titleFor(hint.member)].filter(Boolean).join(" · "),
    } : undefined} onClose={() => setDetailId(null)}>
      {hint?.member && objects.some(object => object.ref === hint.member) && <p><CubeLink semanticRef={hint.member} /></p>}
      {editable && detailLink && <div className={s.edgeEdit}>
        <label>{t("Change source step")} <select value="" onChange={event => { if (event.target.value !== "") changeSource(detailLink.to, detailLink.from, Number(event.target.value)); }}>
          <option value="">{t("Choose an earlier step")}</option>
          {steps.slice(0, detailLink.to).map((step, index) => index !== detailLink.from && step.id
            && <option key={step.id} value={index}>{stepTitle(index)}</option>)}
        </select></label>
        <button type="button" className={s.add} onClick={() => changeSource(detailLink.to, detailLink.from)}>{t("Disconnect")}</button>
      </div>}
    </ResultHandoffDetails>
  </section>;
}
