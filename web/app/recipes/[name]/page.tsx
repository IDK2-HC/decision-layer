"use client";
import { CubeLink } from "@/components/cube-link";
import { LoadingState } from "@/components/loading-indicator";
import { recipeSummary, recipeTitle } from "@/lib/recipe-title";
import { RecipeNotes } from "@/features/recipes/recipe-notes";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, ArrowRight, PanelRightOpen, Pencil } from "lucide-react";

import { ApiError, api, type MethodManifest, type Recipe, type SemanticObject } from "@/lib/api";
import { RecipeRecentRuns, RecipeRunActions } from "@/features/recipes/recipe-run-card";
import { AnswerPanel } from "@/features/recipes/recipe-periods";
import { RecipeHistory } from "@/features/recipes/recipe-history";
import { WorkspaceTabs } from "@/components/workspace-tabs";
import { InspectorDialog } from "@/components/inspector-dialog";
import { MethodDetails } from "@/features/methods/method-details";
import { RecipeEditor } from "@/features/recipes/recipe-editor";
import { RecipeGraph, recipeSteps } from "@/features/recipes/recipe-graph";
import { OUTCOME } from "@/features/recipes/investigation-map";
import { parameterLabel } from "@/features/recipes/editor-model";
import { StepReadCard } from "@/features/recipes/step-read-card";
import { useApi, useCatalog } from "@/lib/hooks";
import { type Translate, useT } from "@/lib/i18n";
import styles from "../../library.module.css";
import { methodName, methodSummary, methodTitle } from "@/lib/method-name";
import { stepDependencies } from "@/lib/step-dependencies";

function titleFor(ref: string, objects: SemanticObject[], t: Translate) {
  return objects.find((object) => object.ref === ref)?.title ?? t("Name needs checking");
}

export default function RecipePage() {
  const { name } = useParams<{ name: string }>();
  return <RecipeDetails key={name} name={name} />;
}

function RecipeDetails({ name }: { name: string }) {
  const t = useT();
  const router = useRouter();
  const requestedVersion = useSearchParams().get("version");
  const path = `/recipes/${encodeURIComponent(name)}`;
  const { data: recipe, error, loading, reload } = useApi<Recipe>(name === "new" ? null :
    path + (requestedVersion ? `?version=${encodeURIComponent(requestedVersion)}` : ""));
  const { data: modelStatus } = useApi<{status:"current"|"review"|"unverified";affected_members?:string[];message?:string}>(
    recipe?.authoring === "natural" && !requestedVersion ? `/recipes/${encodeURIComponent(name)}/model-status` : null,
  );
  const { data: methods } = useApi<MethodManifest[]>(name === "new" ? null : "/methods");
  const methodByName = useMemo(() => new Map(methods?.map(method => [method.name, method])), [methods]);
  const answer = recipe?.answer;
  const answerPin = answer?.version && methodByName.get(answer.method)?.version !== answer.version ? answer.version : null;
  const { data: exactAnswer } = useApi<MethodManifest>(answerPin && answer
    ? `/methods/${encodeURIComponent(answer.method)}?version=${encodeURIComponent(answerPin)}` : null);
  const readingMethods = useMemo(() => {
    if (!answerPin || !answer) return methods;
    const available = (methods ?? []).filter(method => method.name !== answer.method);
    return exactAnswer?.name === answer.method && exactAnswer.version === answerPin
      ? [...available, exactAnswer] : available;
  }, [answer, answerPin, exactAnswer, methods]);
  const { objects, loaded: catalogReady } = useCatalog();
  const [activeTab, setActiveTab] = useState("procedure");
  const [selected, setSelected] = useState(0);
  const selectedPlanStep = recipe?.steps[selected];
  const installedMethod = selectedPlanStep && methodByName.get(selectedPlanStep.method);
  const pinnedVersion = selectedPlanStep?.method_version !== installedMethod?.version ? selectedPlanStep?.method_version : undefined;
  const { data: selectedManifest } = useApi<MethodManifest>(selectedPlanStep && pinnedVersion
    ? `/methods/${encodeURIComponent(selectedPlanStep.method)}?version=${encodeURIComponent(pinnedVersion)}` : null);
  const [field, setField] = useState<string>();
  const [editRecipe, setEditRecipe] = useState<Recipe | null>(null);
  const [editBase, setEditBase] = useState<Recipe>();
  const [openingEditor, setOpeningEditor] = useState(false);
  const [editError, setEditError] = useState("");
  const [methodPanel, setMethodPanel] = useState<{ name: string; version?: string | null } | null>(null);
  const inspector = useRef<HTMLElement>(null);
  const editButton = useRef<HTMLButtonElement>(null);
  const metric = recipe ? titleFor(recipe.semantic_scope.primary_metric, objects, t) : "";

  // Keep links from older Run reviews pointed at the same step.
  const linked = useRef<{ edit: boolean; step: number | null } | null>(null);
  if (linked.current === null) {
    const params = new URLSearchParams(typeof window === "undefined" ? "" : window.location.search);
    const step = Number(params.get("step"));
    linked.current = { edit: params.get("edit") === "1", step: params.has("step") && Number.isInteger(step) && step >= 0 ? step : null };
  }
  useEffect(() => {
    if (!recipe || !linked.current?.edit || editRecipe) return;
    linked.current = { ...linked.current, edit: false };
    const url = new URL(window.location.href);
    for (const key of ["edit", "step", "run", "pin"]) url.searchParams.delete(key);
    window.history.replaceState(window.history.state, "", url);
    if (linked.current.step !== null) setSelected(linked.current.step);
    void openEditor();
  }, [recipe]);

  async function openEditor() {
    setOpeningEditor(true);
    setEditError("");
    try {
      const latest = await api<Recipe>(`${path}/edit`);
      setEditBase(latest);
      setEditRecipe(requestedVersion && recipe && recipe.version !== latest.version ? recipe : latest);
    } catch (cause) {
      setEditError(cause instanceof ApiError && cause.status === 403
        ? t("You can view this step. To change it, ask for team edit access.")
        : cause instanceof Error ? cause.message : t("Could not open the Recipe editor."));
    } finally {
      setOpeningEditor(false);
    }
  }

  function closeEditor(published?: Recipe) {
    setEditRecipe(null);
    if (published) {
      setSelected(0);
      if (requestedVersion) router.replace(path);
      else reload();
    } else {
      requestAnimationFrame(() => editButton.current?.focus());
    }
  }

  function selectStep(index: number, input?: string) {
    setField(input);
    setSelected(index);
    if (window.matchMedia("(max-width: 1240px)").matches) {
      inspector.current?.scrollIntoView({ block: "nearest" });
    }
  }

  if (error && !editRecipe) return <div className={styles.page}><p className={styles.error} role="alert">{t("Could not load the Recipe.")} {error.message}</p><Link className={styles.back} href="/recipes"><ArrowLeft size={15} />{t("Recipe list")}</Link></div>;
  if (name === "new") return <RecipeEditor />;
  if (!recipe) return <div className={styles.page}><LoadingState /></div>;

  const pipeline = recipe.mode === "pipeline";
  const legacyWiring = recipe.authoring !== "natural" &&
    (Object.keys(recipe.selections ?? {}).length > 0 || recipe.steps.some(step => !!step.uses?.length));
  const procedure = recipeSteps(recipe);
  const step = procedure[selected];
  const manifest = pinnedVersion
    ? selectedManifest?.name === step?.method && selectedManifest?.version === step?.method_version ? selectedManifest : undefined
    : step && methodByName.get(step.method);
  const incoming = recipe.result_links?.filter(link => link.to_method === step?.method && (!field || field === link.parameter)) ?? [];
  const outgoing = recipe.result_links?.filter(link => link.from_method === step?.method) ?? [];
  const dependencies = step && stepDependencies(step, recipe.selections);
  const version = step?.method_version || manifest?.version;
  const methodType = manifest && t(manifest.agent_executable ? "Skill · AI execution" : manifest.implementation === "skill" ? "Skill instructions" : "Python function");

  const editableSteps = editRecipe ? recipeSteps(editRecipe) : [];
  const initialStep = selected === OUTCOME ? OUTCOME : step?.id ? editableSteps.findIndex(candidate => candidate.id === step.id && candidate.method === step.method)
    : !pipeline && step ? editableSteps.findIndex(candidate => candidate.method === step.method)
    : editRecipe?.version === recipe.version && step ? selected : -1;
  if (loading && !editRecipe) return <div className={styles.page}><LoadingState /></div>;
  const tabs = [
    { value: "procedure", label: t("Analysis procedure") },
    ...(recipe.instructions ? [{ value: "instructions", label: t("Analysis instructions") }] : []),
    { value: "history", label: t("Versions and history") },
  ];
  const view = tabs.some(tab => tab.value === activeTab) ? activeTab : "procedure";

  const summary = recipeSummary(recipe);
  return <div className={styles.page}>
    {!editRecipe && <Link className={styles.back} href="/recipes"><ArrowLeft size={15} />{t("Recipe list")}</Link>}
    <header className={`${styles.heading} ${styles.recipeHeading}`}>
      <div><div className={styles.recipeTitle}><h1>{recipeTitle(recipe)}</h1><span>v{recipe.version}</span></div>
        {summary && <p className={styles.intro}>{summary}</p>}
      </div>
      {!editRecipe && <div className={styles.recipeHeaderActions}>
        {recipe.authoring === "natural" && <button ref={editButton} className="dl-btn dl-btn-secondary" type="button" disabled={openingEditor} onClick={() => void openEditor()}>
          <Pencil size={14} />{t(requestedVersion ? "Restore this version" : "Edit Recipe")}
        </button>}
        {!legacyWiring && <RecipeRunActions recipe={recipe} />}
      </div>}
    </header>
    {!editRecipe && modelStatus && modelStatus.status !== "current" && <div className={styles.intro} role="status">
      <strong>{t(modelStatus.status === "review" ? "Check Cube changes before running" : "Cube model definition could not be confirmed")}</strong>
      {modelStatus.message && <p>{modelStatus.message}</p>}
      {!!modelStatus.affected_members?.length && <p>{modelStatus.affected_members.map(ref => objects.find(object => object.ref === ref)?.title ?? ref).join(" · ")}</p>}
    </div>}
    {editRecipe ? <RecipeEditor initial={editRecipe} base={editBase} initialMethods={methods} initialStep={initialStep} onExit={closeEditor} /> : <>
    {tabs.length > 1 && <WorkspaceTabs id="recipe-detail" label={t("Recipe information")} value={view} onChange={setActiveTab} items={tabs} />}
    <div className={styles.recipeDetailPanel} role={tabs.length > 1 ? "tabpanel" : undefined} id={`recipe-detail-panel-${view}`} aria-labelledby={tabs.length > 1 ? `recipe-detail-tab-${view}` : undefined}>
    {view === "procedure" && <>
    <div className={styles.recipeWorkspace}>
      <div className={styles.recipeCanvas}>
        <RecipeGraph recipe={recipe} steps={procedure} methods={readingMethods} titleFor={ref => titleFor(ref, objects, t)} selected={selected} onSelect={selectStep}
          />
        {editError && <p className={styles.error} role="alert">{editError}</p>}
      </div>
      <div className={styles.recipeSide}>
      <aside ref={inspector} className={styles.recipeInspector} aria-label={t("Selected analysis details")}>
        {selected === OUTCOME && recipe.answer ? <AnswerPanel recipe={recipe} methods={readingMethods ?? []}
          onOpen={name => setMethodPanel({ name, version: recipe.answer?.version })} />
        : selected === OUTCOME && recipe.synthesis ? <>
          <h2>{recipe.synthesis.title}</h2>
          <dl>{Object.entries(recipe.synthesis.contributions).map(([id, reason]) => {
            const source = pipeline ? procedure.find(item => item.id === id)?.method : id;
            return <div key={id}><dt><strong>{methodByName.get(source ?? "")?.label || source || id}</strong></dt><dd>{reason}</dd></div>;
          })}</dl>

        </> : step ? <>
          <div className={styles.recipeStepHeading}>
            <h2 aria-live="polite">{manifest ? methodTitle(manifest, t) : methodName(step.method, t)}</h2>
            <button type="button" onClick={() => setMethodPanel({ name: step.method, version: step.method_version })}><PanelRightOpen size={14} />{t("View analysis tool")}</button>
          </div>
          {(methodType || version) && <p className={styles.recipeMethodMeta}>{[methodType, version && `v${version}`].filter(Boolean).join(" · ")}</p>}
          <StepReadCard step={step} manifest={manifest} recipe={recipe} methods={methods ?? []} objects={objects}
            catalogReady={catalogReady} fallback={manifest && methodSummary(manifest, t)} />
          {!pipeline && manifest && !field && Object.keys(manifest.roles).length > 0 && <p className={styles.recipeDependency}>
            <strong>{t("Inputs at run time")}</strong><br/>
            {Object.entries(manifest.roles).map(([name, role]) => role.label || name).join(" · ")}
          </p>}
          {incoming.map(link => <p className={styles.recipeDependency} key={link.parameter}>
            <strong>{methodByName.get(link.from_method)?.label || link.from_method}</strong><br/>
            <code>{link.output}</code> → <code>{link.parameter}</code><br/>
            {link.label || link.output} · {t("Top {count}", { count: link.count })}
          </p>)}
          {outgoing.map(link => <p className={styles.recipeDependency} key={link.to_method + link.parameter}>
            <strong>{t("Output")}</strong> <code>{link.output}</code> → {methodByName.get(link.to_method)?.label || link.to_method} · {parameterLabel(link.parameter, t)}
          </p>)}

          {!(pipeline && recipe.compiled_plan?.handoffs) && procedure.slice(0, selected).map((prior, index) => {
            const fields = prior.id && dependencies?.get(prior.id);
            if (!fields) return null;
            const inputs = [...fields].map(field => manifest?.parameters?.[field]?.label || manifest?.roles?.[field]?.label || field);
            return <p key={prior.id} className={styles.recipeDependency}>
              <strong>{t("Result from step {number}", { number: index + 1 })}</strong>
              {" → "}{inputs.join(" · ")}
            </p>;
          })}
        </> : <>
          <h2 aria-live="polite">{t("Analysis subject")}</h2>
          <p>{recipe.semantic_scope.primary_metric ? metric : t("No metric chosen yet")} {catalogReady && objects.some(object => object.ref === recipe.semantic_scope.primary_metric) && <CubeLink semanticRef={recipe.semantic_scope.primary_metric} />}</p>
        </>}
      </aside>

      <RecipeNotes recipe={recipe} methods={methods ?? []} />
      <RecipeRecentRuns name={recipe.name} />
      </div>
    </div>
    <InspectorDialog title={t("Analysis tool")} size="sheet" open={methodPanel !== null} onClose={() => setMethodPanel(null)}>
      {methodPanel && <MethodDetails key={methodPanel.name} name={methodPanel.name} version={methodPanel.version} embedded />}
      {methodPanel && <Link className={styles.recipeToolPage} href={`/methods/${encodeURIComponent(methodPanel.name)}${methodPanel.version ? `?version=${encodeURIComponent(methodPanel.version)}` : ""}`}>
        {t("Open as a full page")} <ArrowRight size={13} />
      </Link>}
    </InspectorDialog></>}
    {view === "history" && <RecipeHistory name={recipe.name} />}
    {view === "instructions" && <section className={styles.recipeOverview} aria-label={t("Analysis instructions")}><p className={styles.recipeInstructions}>{recipe.instructions}</p></section>}
    </div></>}
  </div>;
}
