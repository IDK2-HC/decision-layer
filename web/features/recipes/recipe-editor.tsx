"use client";
import { useT } from "@/lib/i18n";

import { useMemo, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Plus, Save, Search, Trash2, Undo2, X } from "lucide-react";
import type { Space } from "@/lib/access";
import type { SourceConfig } from "@/lib/api";
import { InspectorDialog } from "@/components/inspector-dialog";
import { MentionTextarea } from "@/components/mention-textarea";
import { MethodDetails } from "@/features/methods/method-details";
import { api, ApiError, type MethodManifest, type PlanStep, type Recipe, type RecipeCandidate, type RecipeCompileResult } from "@/lib/api";
import { useApi, useCatalog } from "@/lib/hooks";
import { methodName } from "@/lib/method-name";
import { stepDependencies } from "@/lib/step-dependencies";
import s from "@/components/analysis-canvas.module.css";

import { blank, newName, explainError, validationField, type FieldError } from "./editor-model";
import { OUTCOME } from "./investigation-map";
import { OutcomeSettings } from "./recipe-outcome";
import { RecipeGraph } from "./recipe-graph";
import { AnswerPanel } from "./recipe-periods";
import { StepPanel } from "./step-panel";
import { RecipePlanReview } from "./recipe-plan-review";
import { catalogMentionChoices, contract, readableInstruction, resultSources } from "./wiring";
import { RecipeNotes } from "./recipe-notes";
import { withoutStep } from "./step-order";

import {AuthoringStart} from "./authoring-start";

function recipePayload(recipe: Recipe): Recipe {
  const { selections, steps, handoffs: _handoffs, ...fields } = recipe;
  return { ...fields, steps: steps.map(({uses, ...step}) => uses?.length ? { ...step, uses } : step),
    ...(selections && Object.keys(selections).length ? {selections} : {}) };
}

type RecipeEditorProps = {
  initial?: Recipe;
  base?: Recipe;
  initialMethods?: MethodManifest[] | null;
  initialStep?: number;
  onExit?: (saved?: Recipe) => void;
};

export function RecipeEditor(props: RecipeEditorProps) {
  const t = useT();
  const initial = props.initial;
  if (initial && (initial.authoring !== "natural" || initial.mode !== "pipeline")) {
    return <div className={s.workspace}>
      <p>{t("View this saved Recipe and its Run history.")}</p>
      {props.onExit ? <button type="button" onClick={() => props.onExit?.()}>{t("Close editor")}</button>
        : <Link href={`/recipes/${encodeURIComponent(initial.name)}`}>{t("View Recipe")}</Link>}
    </div>;
  }
  return <NaturalRecipeEditor {...props} />;
}

function NaturalRecipeEditor({ initial, base, initialMethods, initialStep = -1, onExit }: RecipeEditorProps) {
  const t = useT();
  const router = useRouter();
  const { objects, byRef, loaded: catalogReady, error: catalogError } = useCatalog();
  const mentionChoices = useMemo(() => catalogMentionChoices(objects.filter(object => object.public !== false)), [objects]);
  const { data: allMethods, error: methodsError, reload: reloadMethods } = useApi<MethodManifest[]>("/methods");
  const methods = useMemo(() => (allMethods ?? initialMethods)?.filter(method => method.implementation !== "skill" || method.agent_executable), [allMethods, initialMethods]);
  const { data: source } = useApi<SourceConfig>("/sources/current");
  const { data: spaces } = useApi<Space[]>(source?.deployment_mode === "shared" ? "/spaces" : null);
  const { data: permissions } = useApi<{ caller?: { role?: string }; spaces: { space_id: string; space_name: string; manage: boolean }[] }>(source?.deployment_mode === "shared" ? "/me/permissions" : null);
  const [recipe, setRecipe] = useState<Recipe>(() => initial || blank());
  const [saved, setSaved] = useState<Recipe | undefined>(base ?? initial);
  const [methodPanel, setMethodPanel] = useState<string | null>(null);
  const [edited, setEdited] = useState(false);
  const [selected, setSelected] = useState(initialStep);
  const [adding, setAdding] = useState(false);
  const [search, setSearch] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reviewNotes, setReviewNotes] = useState<string[]>([]);
  const [drafting, setDrafting] = useState(false);
  const [fieldError, setFieldError] = useState<FieldError | null>(null);
  const liveRecipe = useRef(recipe);
  liveRecipe.current = recipe;
  const [planResult, setPlanResult] = useState<RecipeCompileResult | null>(null);
  const [staleHandoffs, setStaleHandoffs] = useState<NonNullable<Recipe["handoffs"]>>([]);
  const [planError, setPlanError] = useState("");
  const [compiling, setCompiling] = useState(false);
  const [pendingMention, setPendingMention] = useState(false);
  const inspector = useRef<HTMLElement>(null);
  const editorBar = useRef<HTMLDivElement>(null);
  const embedded = !!onExit;
  useEffect(() => {
    if (embedded) editorBar.current?.focus();
  }, [embedded]);
  const initializedFromLink = useRef(false);
  const dirty = !saved || JSON.stringify(recipe) !== JSON.stringify(saved);
  const unsavedEdits = saved ? dirty : edited;
  const steps = recipe.steps;
  const active = steps[selected];
  const checkedHandoffs = planResult?.plan?.handoffs;
  const handoffs = checkedHandoffs ?? recipe.compiled_plan?.handoffs ?? recipe.handoffs ?? [];
  const invalidOutcome = !!recipe.synthesis && (!recipe.synthesis.title.trim() || !Object.values(recipe.synthesis.contributions).some(value => value.trim()));
  const title = (ref: string) => byRef.get(ref)?.title || t("Name needs checking");
  const latestManifest = methods?.find(method => method.name === active?.method);
  const needsPinnedManifest = !!active && (!latestManifest || !!active.method_version && latestManifest.version !== active.method_version);
  const { data: pinnedManifest, error: pinnedError, reload: reloadPinnedManifest } = useApi<MethodManifest>(needsPinnedManifest ? `/methods/${encodeURIComponent(active.method)}${active.method_version ? `?version=${encodeURIComponent(active.method_version)}` : ""}` : null);
  const activeManifest = needsPinnedManifest ? pinnedManifest : latestManifest;
  const settingsError = needsPinnedManifest ? pinnedError : methodsError;
  const addable = (method: MethodManifest) => method.implementation !== "skill" || !!method.agent_executable;
  const toolCount = (space: string | null) => (allMethods || methods || []).filter(m => !m.retired_by && addable(m) && (m.space ?? null) === space).length;
  const teams = spaces ? spaces.filter(space => permissions?.spaces.some(item => item.space_id === space.id && item.manage)) : null;
  // A saved editor is opened only after GET /edit checks publisher access.
  const canEdit = !!initial || source?.deployment_mode === "local" || source?.deployment_mode === "demo"
    || permissions?.caller?.role === "admin" || !!permissions?.spaces.some(item => item.manage && item.space_id === recipe.space);
  const orgWideTools = toolCount(null);
  const teamRequired = !!teams && !recipe.space && orgWideTools === 0;
  const teamless = !!teams && !teams.length && orgWideTools === 0;
  const addBlocked = teamless ? t("You cannot make procedures in any team. Ask a team manager for permission.")
    : teamRequired ? t("Choose a team first. Its tools appear here.")
    : teams && toolCount(recipe.space ?? null) === 0 ? t("This team has no analysis tools yet. Register a tool under Methods first.") : undefined;
  const choices = (allMethods || methods || []).filter(m => !m.retired_by && addable(m)
    && (!teams || (m.space ?? null) === (recipe.space ?? null))
    && `${m.label ?? ""} ${m.name} ${m.description}`.toLowerCase().includes(search.toLowerCase()));
  const displayMethod = (name: string) => methods?.find(method => method.name === name)?.label || methodName(name, t);
  useEffect(() => {
    if (initial || initializedFromLink.current) return;
    const params = new URLSearchParams(window.location.search);
    const sourceRun = params.get("from_run");
    if (sourceRun) {
      initializedFromLink.current = true;
      const indices = params.getAll("step");
      const query = new URLSearchParams();
      for (const index of indices) query.append("indices", index);
      void api<RecipeCandidate>(`/runs/${encodeURIComponent(sourceRun)}/recipe-candidate?${query}`).then(candidate => {
        setRecipe({ ...candidate.recipe, authoring: "natural", mode: "pipeline" });
        setReviewNotes(candidate.review_notes);
      }).catch(cause => setError(explainError(cause, t)));
      return;
    }
    const method = params.get("method");
    if (method && !methods) return;
    initializedFromLink.current = true;
    const manifest = methods?.find(item => item.name === method);
    if (method && !manifest) { setError(t("Method unavailable. Choose another Method.")); return; }
    setRecipe(current => {
      const metric = current.semantic_scope.primary_metric || params.get("metric") || "";
      return {
        ...current,
        name: current.name || (metric ? newName(metric) : ""),
        semantic_scope: { ...current.semantic_scope, primary_metric: metric },
        steps: method && manifest ? [{ id: "step_1", method, bindings: manifest.roles.metric ? { metric: "$scope.primary_metric" } : {}, params: {} }] : [],
      };
    });
  }, [initial, methods]);
  useEffect(() => {
    if (saved || recipe.space || !teams || recipe.steps.length) return;
    const withTools = teams.filter(space => toolCount(space.id) > 0);
    if (withTools.length === 1 && orgWideTools === 0) setRecipe(current => current.space ? current : { ...current, space: withTools[0].id });
  }, [teams?.length, allMethods?.length, saved]);
  useEffect(() => { if (!unsavedEdits) return; const warn = (e: BeforeUnloadEvent) => e.preventDefault(); window.addEventListener("beforeunload", warn); return () => window.removeEventListener("beforeunload", warn); }, [unsavedEdits]);
  useEffect(() => {
    if (!fieldError) return;
    const path = fieldError.field.replace(/^(steps\[\d+\])\.(bindings|params).*$/, "$1.purpose");
    const field = [...document.querySelectorAll<HTMLElement>("[data-recipe-field]")].find(element => element.dataset.recipeField === path);
    const control = field?.querySelector<HTMLElement>("input, select, textarea");
    if (control) { control.scrollIntoView({ block: "center" }); control.focus(); }
  }, [fieldError]);
  function clearReview() { setPlanResult(null); setPlanError(""); }
  function change(next: Recipe) {
    const nextById = new Map(next.steps.map(step => [step.id, step]));
    const unchanged = new Set(steps.flatMap(step => {
      const updated = nextById.get(step.id);
      return step.id && updated && JSON.stringify(step) === JSON.stringify(updated) ? [step.id] : [];
    }));
    const context = (value: Recipe) => [value.semantic_scope, value.space, value.mode, value.selections,
      value.method_parameters, value.inputs, value.periods, value.evaluation_week, value.default_scope];
    const sameContext = JSON.stringify(context(recipe)) === JSON.stringify(context(next));
    const preview = handoffs.filter(handoff => sameContext && unchanged.has(handoff.from_step_id) && unchanged.has(handoff.to_step_id));
    const stale = handoffs.filter(handoff => !preview.includes(handoff));
    if (stale.length) setStaleHandoffs(previous => [...new Map([...previous, ...stale].map(edge =>
      [JSON.stringify([edge.from_step_id, edge.to_step_id, edge.target_input]), edge])).values()]);
    setEdited(true);
    setRecipe({ ...next, compiled_plan: null, handoffs: preview });
    setError(""); setFieldError(null); clearReview();
  }
  async function compilePlan(candidate = recipeForRequest()): Promise<RecipeCompileResult | null> {
    if (pendingMention) return null;
    const sourceRecipe = recipe;
    setCompiling(true); setPlanError("");
    try {
      const result = await api<RecipeCompileResult>("/recipes:compile", { body: { recipe: candidate } });
      if (liveRecipe.current !== sourceRecipe) return null;
      setPlanResult(result);
      if (result.status === "valid") setStaleHandoffs([]);
      return result;
    } catch (cause) {
      if (liveRecipe.current === sourceRecipe) {
        setPlanResult(null);
        setPlanError(explainError(cause, t));
      }
      return null;
    } finally { setCompiling(false); }
  }
  function add(method: string) {
    let id = 1;
    while (steps.some(step => step.id === `step_${id}`)) id++;
    change({ ...recipe, name: recipe.name || newName("procedure"), steps: [...steps, { id: `step_${id}`, method, bindings: {}, params: {} }] });
    setSelected(steps.length);
    setAdding(false);
  }
  function withoutContribution(key?: string | null) {
    if (!key || !recipe.synthesis?.contributions[key]) return recipe.synthesis;
    const contributions = { ...recipe.synthesis.contributions };
    delete contributions[key];
    return Object.keys(contributions).length ? { ...recipe.synthesis, contributions } : null;
  }
  function updateSteps(next: PlanStep[]) {
    const seen = new Set<string>();
    for (const step of next) {
      const inputs = stepDependencies(step, recipe.selections);
      const planned = handoffs.filter(handoff => handoff.to_step_id === step.id).map(handoff => handoff.from_step_id);
      if ([...inputs.keys(), ...(resultSources(step.purpose) ?? planned)].some(id => !seen.has(id))) { setError(t("Update dependent steps before reordering or deleting.")); return false; }
      if (step.id) seen.add(step.id);
    }
    const removed = recipe.steps.find(step => !next.some(candidate => candidate.id === step.id && candidate.method === step.method));
    const selections = recipe.selections && Object.fromEntries(Object.entries(recipe.selections).filter(([, selection]) => next.some(step => step.id === selection.step_id)));
    change({ ...recipe, steps: next, selections, synthesis: withoutContribution(removed?.id) }); return true;
  }
  function moveStep(offset: number) {
    const target = selected + offset;
    if (target < 0 || target >= recipe.steps.length) return;
    const reordered = [...recipe.steps];
    [reordered[selected], reordered[target]] = [reordered[target], reordered[selected]];
    if (updateSteps(reordered)) setSelected(target);
  }
  function chooseStep(index: number, field?: string) {
    setSelected(index);
    setAdding(false);
    if (field === "purpose" || window.matchMedia("(max-width: 1100px)").matches) {
      requestAnimationFrame(() => inspector.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
    }
  }
  function openMethods() {
    setAdding(true);setSearch("");
    if(window.matchMedia("(max-width: 1100px)").matches)requestAnimationFrame(()=>inspector.current?.scrollIntoView({behavior:"smooth",block:"start"}));
  }
  function recipeForRequest() {
    const clean = (items: string[]) => items.map(item => item.trim()).filter(Boolean);
    return {
      ...recipePayload(recipe),
      routing: { ...recipe.routing, use_for: clean(recipe.routing.use_for), do_not_use_for: clean(recipe.routing.do_not_use_for) },
      semantic_scope: { ...recipe.semantic_scope, primary_metric: recipe.semantic_scope.primary_metric || undefined },
    } as Recipe;
  }
  function writeError(cause: unknown) {
    const field = validationField(cause);
    if (cause instanceof ApiError && cause.details && typeof cause.details === "object"
      && "diagnostics" in cause.details && Array.isArray(cause.details.diagnostics)) {
      setPlanResult({ status: "blocked", diagnostics: cause.details.diagnostics });
      const firstStep = cause.details.diagnostics.find(item => item.step_id);
      const index = firstStep ? steps.findIndex(step => step.id === firstStep.step_id) : -1;
      if (index >= 0) chooseStep(index, "purpose");
    } else if (field) {
      setFieldError(field); setAdding(false);
      const match = /^steps\[(\d+)\]/.exec(field.field);
      setSelected(match ? Number(match[1]) : -1);
    } else {
      setError(explainError(cause, t));
    }
  }
  async function save() {
    if (!canEdit || !dirty || busy || pendingMention || !recipe.name) return;
    const pending = recipe;
    setBusy(true); setError(""); setFieldError(null);
    try {
      const value = await api<Recipe>(`/recipes/${encodeURIComponent(recipe.name)}`, {
        method: "PUT",
        body: { recipe: recipeForRequest(), base_version: saved?.version ?? null },
      });
      if (liveRecipe.current !== pending) {
        setSaved(value);
        return;
      }
      if (onExit) { onExit(value); return; }
      if (!saved) { router.replace(`/recipes/${encodeURIComponent(value.name)}`); return; }
      setRecipe(value); setSaved(value); clearReview();
    } catch (cause) { writeError(cause); } finally { setBusy(false); }
  }
  function exitEditor() {
    if (!dirty || window.confirm(t("Discard unsaved Recipe changes?"))) onExit?.();
  }
  return <div className={`${s.page} ${embedded ? s.embedded : ""}`}>
    {!embedded && <header className={s.header}>
      <div><Link className={s.back} href="/recipes"><ArrowLeft size={14} />{t("Recipes")}</Link>
      <h1>{saved ? t("Edit analysis procedure") : t("New analysis procedure")}</h1></div>
    </header>}
    <div className={s.editorBar} ref={editorBar} tabIndex={-1}>
      <div className={s.actions}>
        {unsavedEdits ? <span className={s.editorStatus} role="status">{t("Unsaved changes")}</span> : saved && <span className={s.editorStatus} role="status">{t("Saved · v{version}", { version: saved.version })}</span>}
        {dirty && saved && <button type="button" className={s.secondary} title={t("Revert to the saved version")} onClick={() => { setRecipe(saved); setSelected(-1); setFieldError(null); clearReview(); }}><Undo2 size={16} />{t("Revert")}</button>}
        {!saved && !embedded && <button type="button" className={s.secondary} onClick={() => setDrafting(true)}>{t("Ask AI for a Recipe proposal")}</button>}
        {embedded && <button type="button" className={s.secondary} disabled={busy} onClick={exitEditor}>{t("Close editor")}</button>}
        <button type="button" disabled={!canEdit || !dirty || busy || compiling || pendingMention || invalidOutcome || !steps.length} onClick={() => void save()}>
          <Save size={16} />{t(busy ? "Saving…" : "Save Recipe")}
        </button>
      </div>
    </div>
    {(catalogError || methodsError) && <p className={s.error} role="alert">{catalogError?.message || methodsError?.message} <Link href="/sources">{t("Check connection")}</Link>{methodsError && <button type="button" className={s.secondary} onClick={reloadMethods}>{t("Retry")}</button>}</p>}
    {error && <p className={s.error} role="alert">{error}</p>}
    {!!recipe.origin_runs?.length && <div className={s.reviewNotice}><strong>{t("Analysis procedure taken from a run")}</strong><Link href={`/runs/${recipe.origin_runs[0]}`}>{t("View original run")} <ArrowRight size={14} /></Link><p>{recipe.steps.length}{t("steps / dates are chosen at execution")}</p>{!!reviewNotes.length && <p>{t("Review fixed groups and dates. Use a previous result to select groups on each run.")}</p>}</div>}
    {invalidOutcome && <p role="status">{t("Enter a result title and connect at least one Method.")}</p>}
    {fieldError && <p className={s.error} role="alert">{t("Check before saving:")} {fieldError.message}</p>}
    <div className={`${s.workspace} ${!steps.length ? s.emptyWorkspace : ""}`}>
      <RecipeGraph recipe={recipe} checkedHandoffs={checkedHandoffs} steps={steps} methods={allMethods ?? methods} titleFor={title} selected={selected} onSelect={chooseStep} onChange={canEdit ? change : undefined} onAdd={canEdit ? openMethods : undefined} addBlocked={addBlocked} />
      <aside ref={inspector} className={s.inspector} aria-label={t("Step settings")}>
        {adding ? <><h2>{t("Choose a Method")}</h2><label className={s.search}><Search size={16} /><input aria-label={t("Search Methods")} value={search} placeholder={t("trend, by group, matched")} onChange={e => setSearch(e.target.value)} /></label><div className={s.choices}>{choices.map(method => {
          const { takes, gives } = contract(method, t);
          return <button key={method.name} type="button" onClick={() => add(method.name)}>
            <span>{displayMethod(method.name)}</span>
            <Plus size={16} aria-hidden="true" />
            <small>{method.description}</small>
            <small className={s.contract}>
              <span><b>{t("Method input")}</b>{" "}{takes}</span>
              <span><b>{t("Method result")}</b>{" "}{gives}</span>
            </small>
          </button>;
        })}</div>
          {!choices.length && <p className={s.nodeStatus}>{search ? t("No tool matches the search.") : t("No tool of this Recipe's team can be added. Tools of another team are used in that team's procedures.")}</p>}<button className={s.secondary} onClick={() => setAdding(false)}>{t("Cancel")}</button></> : selected === OUTCOME ? (!recipe.synthesis ? <AnswerPanel recipe={recipe} methods={allMethods || methods || []} onChange={change} onOpen={setMethodPanel} /> : <OutcomeSettings recipe={recipe} steps={steps} nameFor={displayMethod} onChange={change} />) : !active ? <div className={s.fields}>
          <h2>{t("Analysis procedure details")}</h2>
          {recipe.guides?.map(guide=><div key={guide.name}><span>{t("Referenced Skill instructions")} · {guide.name} v{guide.version}</span><button type="button" aria-label={t("Remove {name} guide", { name: guide.name })} onClick={()=>change({...recipe,guides:recipe.guides?.filter(g=>g.name!==guide.name)})}><X size={14}/></button></div>)}
          {recipe.semantic_scope.catalog_selections?.map(pick=><p className={s.nodeStatus} key={pick.ref+pick.model}>{pick.title} · {pick.model}</p>)}
            <label data-recipe-field="title">{t("Title")}<input maxLength={60} value={recipe.title ?? ""} placeholder={t("e.g. Weekly sales review")} onChange={e => change({ ...recipe, title: e.target.value })} />
              </label>
            <div data-recipe-field="description"><label htmlFor="recipe-description">{t("Description")}</label>
              <MentionTextarea id="recipe-description" label={t("Description")} rows={2} maxLength={600} value={recipe.description} objects={mentionChoices} placeholder={t("e.g. Compare weekly sales and identify the categories that changed most.")}
                onChange={description => change({ ...recipe, description, routing: { ...recipe.routing, objective: !recipe.origin_runs?.length && recipe.routing.objective === recipe.description ? "" : recipe.routing.objective } })} />
              <small className={s.nodeStatus}>{t("Describe the recurring question this procedure answers.")}</small></div>

            {saved ? <p className={s.nodeStatus}>{t("Team")} · {spaces?.find(space => space.id === recipe.space)?.name ?? (recipe.space || t("Organization-wide Recipes"))}</p>
            : teams && (teams.length > 0 || orgWideTools > 0) && <label data-recipe-field="space">{t("Team")}<select disabled={recipe.steps.length > 0} title={recipe.steps.length ? t("The team follows the tools in this procedure.") : undefined} aria-label={t("Recipe team")} value={recipe.space || ""} onChange={e => change({ ...recipe, space: e.target.value || null })}>
              <option value="">{orgWideTools > 0 ? `${t("Organization-wide Recipes")} (${t("{count} tools", { count: orgWideTools })})` : t("Choose a team")}</option>
              {teams.map(space => <option key={space.id} value={space.id}>{space.name} ({t("{count} tools", { count: toolCount(space.id) })})</option>)}</select>
              {recipe.steps.length > 0 && <small className={s.nodeStatus}>{t("The team follows the tools in this procedure. Remove the tools to choose another team.")}</small>}</label>}
            <RecipeNotes recipe={recipe} methods={allMethods || methods || []} onFollowLatest={index => change({ ...recipe, steps: recipe.steps.map((step, i) => i === index ? { ...step, method_version: null } : step) })} />
            {teamless && <p className={s.error} role="status">{t("You cannot make procedures in any team. Ask a team manager for permission.")}</p>}

        </div> : <div className={s.fields}>
          <div className={s.stepHeader}><div className={s.stepIdentity}>
            <span className={s.stepNumber}>{selected + 1}</span>
            <div className={s.stepTitle}><h2 tabIndex={-1}>{displayMethod(active.method)}</h2><div className={s.stepMeta}>
              <span>{activeManifest && t(activeManifest.implementation === "skill" ? "Analysis instructions" : "Python function")}{activeManifest && ` · v${active.method_version || latestManifest?.version || activeManifest.version}`}{activeManifest && ` · ${t(active.method_version ? "fixed version" : "follows the latest tool")}`}</span>
              <button type="button" className={s.metaLink} onClick={() => setMethodPanel(active.method)}>{t("View analysis tool")}</button>
            </div></div>
          </div>{canEdit && <div className={s.stepTools}>
            <button type="button" className={s.icon} aria-label={t("Move step up")} disabled={selected <= 0} onClick={() => moveStep(-1)}><ArrowUp size={16} /></button>
              <button type="button" className={s.icon} aria-label={t("Move step down")} disabled={selected >= steps.length - 1} onClick={() => moveStep(1)}><ArrowDown size={16} /></button>
            <button className={s.icon} title={t("Delete step")} aria-label={t("Delete step")} onClick={() => { if (updateSteps(withoutStep(steps, selected, recipe.selections))) setSelected(-1); }}><Trash2 size={16} /></button>
          </div>}</div>
          {needsPinnedManifest && pinnedError && <p className={s.error} role="alert">{pinnedError.message} <button type="button" className={s.secondary} onClick={reloadPinnedManifest}>{t("Retry")}</button></p>}
          {active.method_version && latestManifest && active.method_version !== latestManifest.version && <button type="button" className={s.secondary} disabled={busy} onClick={() => {
            const updated = { ...recipe, steps: recipe.steps.map((step,index) => index === selected ? { ...step, method_version: null } : step) };
            change(updated);
          }}>{t("Follow the latest tool")} (v{latestManifest.version})</button>}
          {!recipe.evaluation_week && recipe.synthesis && active.id && <label>{t("Use in the final result")}
            <textarea rows={2} maxLength={240} value={recipe.synthesis.contributions[active.id] ?? ""}
              placeholder={t("Describe the use of this result to connect it")} onChange={event => {
                const key = active.id!;
                const contributions = { ...recipe.synthesis!.contributions };
                if (event.target.value.trim()) contributions[key] = event.target.value;
                else delete contributions[key];
                change({ ...recipe, synthesis: { ...recipe.synthesis!, contributions } });
              }}/></label>}
          {activeManifest ? <StepPanel key={`${selected}-${active.method}`} step={active} stepIndex={selected} manifest={activeManifest}
            recipe={recipe} checkedHandoffs={checkedHandoffs}
            evidenceStep={planResult?.recipe?.steps[selected]} periods={planResult?.plan?.steps?.[selected]?.periods}
            staleHandoffs={staleHandoffs}
            methods={allMethods ?? methods ?? []} objects={objects} catalogReady={catalogReady}
            needsReview={edited && !planResult?.recipe?.compiled_plan && JSON.stringify(active) !== JSON.stringify(saved?.steps[selected])}
            onPendingMention={setPendingMention}
            onRecipeChange={canEdit ? change : undefined} /> : !settingsError && <p role="status">{t("Loading analysis settings…")}</p>}

        </div>}
      </aside>
    </div>
    {steps.length > 0 && <RecipePlanReview recipe={recipe} result={planResult} error={planError} compiling={compiling}
      busy={busy || pendingMention} titleFor={ref => byRef.get(ref)?.title || ref} methodFor={displayMethod}
      onCheck={() => void compilePlan()}
      onEditStep={index => {
        chooseStep(index);
        requestAnimationFrame(() => inspector.current?.querySelector<HTMLTextAreaElement>(`[data-recipe-field="steps[${index}].purpose"] textarea`)?.focus());
      }} />}
    <InspectorDialog title={t("Ask AI for a Recipe proposal")} open={drafting} onClose={() => setDrafting(false)}>
      {drafting && <AuthoringStart onOpen={proposal => { change(proposal); setSelected(-1); setDrafting(false); }} />}
    </InspectorDialog>
    <InspectorDialog title={t("Analysis tool")} size="sheet" open={methodPanel !== null} onClose={() => setMethodPanel(null)}>
      {methodPanel && <MethodDetails key={methodPanel} name={methodPanel} embedded />}
    </InspectorDialog>
  </div>;
}
