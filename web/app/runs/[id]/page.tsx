"use client";
import { SourceEvidence, MethodMarkdown } from "@/features/methods/method-content";
import { InspectorDialog } from "@/components/inspector-dialog";
import { WorkspaceTabs } from "@/components/workspace-tabs";
import { SkillQueryActivity } from "@/features/runs/skill-query-activity";
import { LoadingState } from "@/components/loading-indicator";

import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ArrowLeft, BookPlus, History, Pencil, X } from "lucide-react";

import { readableInstruction } from "@/features/recipes/wiring";
import { CubeLink } from "@/components/cube-link";
import { ArtifactView, ResultView } from "@/components/result";
import { RunGraph } from "@/features/runs/run-graph";
import { RunAnswer } from "@/features/runs/run-answer";
import { RunGoals } from "@/features/runs/run-goals";
import { RunRemediations } from "@/features/runs/run-remediation";
import { RunTitle, runTitleText } from "@/features/runs/run-title";
import { RunActions } from "@/features/runs/run-delete";
import { RunProcedure } from "@/features/runs/run-procedure";
import { runDisplayStatus } from "@/features/runs/run-status";
import { queryBudgetStop } from "@/features/runs/run-query-budget";
import { RunResultChart } from "@/features/runs/run-result-chart";
import { recordedQueryCount, runPeriod } from "@/features/runs/run-facts";
import { AuthorInfo, RunQueries, RunSettings, RunSources, readableValue } from "@/features/runs/run-evidence";
import { api, MethodManifest, Run } from "@/lib/api";
import { useApi, useCatalog } from "@/lib/hooks";
import { semanticName } from "@/lib/semantic-name";
import { isRoutineSkillNotice, useRuntimeMessage } from "@/lib/runtime-messages";
import { useT } from "@/lib/i18n";
import { AskAgent, runPrompt } from "@/features/agent/agent-handoff";
import { methodName, MethodNamesProvider } from "@/lib/method-name";
import { runOriginLabel } from "@/lib/run-origin";
import { isSourcePurpose, stepFinding, stepPurpose } from "@/lib/run-story";
import styles from "../../library.module.css";

export default function RunPage() {
  const t = useT();
  const runtime = useRuntimeMessage();
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { data: run, error, reload } = useApi<Run>(`/runs/${id}`);
  const { data: manifests } = useApi<MethodManifest[]>("/methods");
  const { objects, byRef, reload: reloadCatalog } = useCatalog();
  const { data: me } = useApi<{ subject: string }>("/me");
  const [open, setOpen] = useState<number | null>(null);
  const [tab, setTab] = useState<string>("result");
  const [snapshotOpen, setSnapshotOpen] = useState(false);
  const [referenceGuide, setReferenceGuide] = useState<number | null>(null);
  const shareDialog = useRef<HTMLDialogElement>(null);
  const stepDetail = useRef<HTMLElement>(null);
  const mine = !!me && me.subject === run?.caller.subject;
  useEffect(() => {                                   // Refresh while the server or a connected AI client continues the Run.
    if (!run?.running && !run?.active_skill_step && !(run?.status === "open" && run.awaiting_wiring)) return;
    const t = setTimeout(reload, 2000);
    return () => clearTimeout(t);
  }, [run, reload]);

  if (error) return <div className={styles.page}><p className={styles.error} role="alert">{error.message}</p><Link className={styles.back} href="/runs"><ArrowLeft size={15} />{t("Runs")}</Link></div>;
  if (!run) return <div className={styles.page}><LoadingState /></div>;
  const recipe = run.recipe_snapshot;
  const displayStatus = runDisplayStatus(run);
  const current = open ?? run.steps.length - 1;
  const lastStatus = run.needs_input ? "needs_input" : run.steps.at(-1)?.result.status;
  const stopped = run.status === "open" && !run.running && (lastStatus === "refused" || lastStatus === "needs_input");
  const reusableSteps = run.steps.flatMap((step, index) => step.result.status === "success" ||
    step.result.status === "refused" && step.result.primary != null && step.result.validation.some(item => item.status === "fail") ? [index] : []);
  const rejectedCalculations = reusableSteps.filter(index => run.steps[index].result.status === "refused").length;
  const candidateParams = new URLSearchParams({ from_run: run.id });
  reusableSteps.forEach((index) => candidateParams.append("step", String(index)));
  const hasAdditionalAnalysis = !!run.recipe_invocation && run.steps.some(record => !record.invocation_id);
  const showRegistration = !run.plan.recipe || hasAdditionalAnalysis;
  const scope = run.plan.scope;
  const period = runPeriod(run);
  const periodLabel = period?.dates?.join(" ~ ") ?? t(period ? "All periods" : scope.period?.mode === "unresolved" || run.needs_input ? "Period needs confirming" : "No period choice recorded");
  const queryCount = recordedQueryCount(run);
  const timeTitle = scope.time_dimension ? semanticName(scope.time_dimension, byRef) ?? t("Date dimension name needs checking") : null;
  const directMetrics = recipe ? [] : [...new Set(run.steps.map(record => record.step.bindings.metric)
    .filter((ref): ref is string => typeof ref === "string" && ref.includes("://")))].map(ref => semanticName(ref, byRef) ?? ref);
  const canShare = mine && !run.preview && !run.caller.subject?.startsWith("service:");
  const selectedStep = run.steps[current];
  const selectedFinding = selectedStep ? stepFinding(selectedStep, t) : "";
  const queryArtifacts = new Set(selectedStep?.skill?.queries.flatMap(query => query.result?.primary ? [JSON.stringify(query.result.primary)] : []) ?? []);
  const additional = selectedStep?.result.artifacts.filter(artifact => (!Array.isArray(artifact.data) || artifact.data.length > 0) && !queryArtifacts.has(JSON.stringify(artifact))) ?? [];
  const stepChecks = selectedStep?.result.validation.filter(item => item.status !== "pass" || !isRoutineSkillNotice(item.message)) ?? [];
  const stepWarnings = selectedStep?.result.warnings.filter(warning => !isRoutineSkillNotice(warning)) ?? [];
  const registrationVisible = mine && !run.preview && !run.running && showRegistration && reusableSteps.length > 0;
  // Review → improve: open the Recipe editor on the step this Run used, linked back to this Run.
  const waitingIndex = run.steps.findIndex(record => record.skill?.status === "awaiting_agent");
  const recipeStepIndex = (record?: Run["steps"][number]) => !recipe || !record ? -1 : recipe.mode === "pipeline"
    ? recipe.steps?.findIndex(item => item.id && item.id === record.step.id) ?? -1 : recipe.allowed_methods?.indexOf(record.step.method) ?? -1;
  const improveHref = (record?: Run["steps"][number]) => {
    if (!recipe || recipe.mode !== "pipeline" || recipe.authoring !== "natural") return null;
    const index = recipeStepIndex(record);
    return `/recipes/${encodeURIComponent(recipe.name)}?edit=1&run=${encodeURIComponent(run.id)}${index >= 0 ? `&step=${index}` : ""}`;
  };
  const budget = queryBudgetStop(run);
  const budgetMessage = budget && (budget.step !== null
    ? budget.limit !== null
      ? t("Step {step} reached this Run's limit of {limit} query attempts.", { step: budget.step, limit: budget.limit })
      : t("Step {step} reached this Run's query limit.", { step: budget.step })
    : budget.limit !== null
      ? t("This Run reached its limit of {limit} query attempts.", { limit: budget.limit })
      : t("This Run reached its query limit."));
  const warnings = [...new Map([...run.validation, ...run.steps.flatMap((step) => step.result.validation)]
    .filter((item) => item.status !== "pass" && !(budget && item.code === "QUERY_BUDGET_EXCEEDED")).map((item) => [`${item.code}:${item.message}`, item])).values()];
  return <MethodNamesProvider methods={manifests ?? []}><div className={`${styles.page} ${styles.runPage}`}>
    <Link className={styles.back} href="/runs"><ArrowLeft size={15} />{t("Runs")}</Link>
    <header className={styles.runOverview} aria-label={t("Question and run details")}>
    <div className={styles.runMeta}>{run.preview && <span>{t("Preview")}</span>}<span>{runOriginLabel(run.origin, t)}</span><time dateTime={run.created_at}>{new Date(run.created_at).toLocaleString()}</time><span className={`${styles.badge} ${run.status === "failed" || (stopped && !run.active_skill_step) ? styles.badgeFailed : displayStatus === "partial" || run.status === "open" ? styles.badgeOpen : ""}`}>{displayStatus === "partial" ? t("Stopped · conclusion saved") : run.status === "completed" ? t("Done") : run.active_skill_step || (run.awaiting_wiring && run.status === "open") ? t("Waiting for AI") : run.status === "failed" ? t("Failed") : stopped ? lastStatus === "needs_input" ? t("Input needed") : t("Stopped") : run.running ? t("In progress") : run.steps.length ? t("Awaiting conclusion") : t("Waiting")}</span></div>
    <div className={styles.runHeading}>
      <RunTitle run={run} mine={mine} onSaved={reload} />
      {mine && <RunActions run={run} onDeleted={() => router.push("/runs")} onShare={canShare ? () => shareDialog.current?.showModal() : undefined} />}
    </div>
    <div className={styles.runScopeLine}>
      {period && <span>{t(period.label)} <strong>{periodLabel}</strong>{period.source && ` · ${t(period.source)}`}</span>}
      <RunProcedure run={run} detailed reviews={!run.steps.length} />
      {directMetrics.length > 0 && <span>{directMetrics.join(" · ")}</span>}
      {queryCount > 0 && <span>{t("{count} query attempts", { count: queryCount })}</span>}
    </div>
    {run.team_notes && run.team_notes.length > 0 && <section><h2>{t("Earlier Notes recorded with this analysis")} ({run.team_notes.length})</h2>{run.team_notes.map(note => <div key={note.id}><strong>{note.title}</strong><small> · {t("Revision {revision}", { revision: note.revision })}</small><p>{note.body}</p></div>)}</section>}
    </header>
    {run.plan.question && run.plan.question.trim() !== runTitleText(run) && <section className={styles.runQuestion} aria-label={t("Original user question")}><h2>{t("Original user question")}</h2><p>{run.plan.question}</p></section>}
    <InspectorDialog title={t("Referenced Skill instructions")} open={referenceGuide !== null} onClose={() => setReferenceGuide(null)}>{referenceGuide !== null && run.method_guides?.[referenceGuide] && <><p>v{run.method_guides[referenceGuide].version}</p><MethodMarkdown content={run.method_guides[referenceGuide].markdown} /><p className={styles.contentHash}>SHA-256 {run.method_guides[referenceGuide].sha256}</p></>}</InspectorDialog>
    {run.active_skill_step && !run.running && (mine ? <section className={styles.runHandoff} aria-label={t("Continue in Claude")}>
      <div><h2>{t("Step {number} is waiting for the AI", { number: waitingIndex + 1 })}</h2>
        <p>{t("This step was written as instructions, so Claude runs its queries. This page updates as each query is recorded.")}</p></div>
      <AskAgent prompt={runPrompt(run, t, waitingIndex + 1)} label={t("Continue in Claude")} />
    </section> : <p className={styles.runNotice} role="status">{t("Waiting for AI. The owner of this Run continues it in Claude.")}</p>)}
    {run.awaiting_wiring && !run.running && run.status === "open" && (mine ? <section className={styles.runHandoff} aria-label={t("Continue in Claude")}>
      {Object.keys(run.awaiting_wiring.selections ?? {}).length > 0
        ? <div><h2>{t("Waiting for the AI to choose ranked candidates")}</h2><p>{t("The AI chooses ranked candidates once per Run in MCP.")}</p></div>
        : <div><h2>{t("Step {number} is waiting for the AI to connect it", { number: run.awaiting_wiring.step_index + 1 })}</h2>
          <p>{t("This step leaves its inputs to the AI. Claude reads the instruction and the earlier results, connects the inputs and the Run continues.")}</p></div>}
      <AskAgent prompt={runPrompt(run, t)} label={t("Continue in Claude")} />
    </section> : <p className={styles.runNotice} role="status">{t("Waiting for AI. The owner of this Run continues it in Claude.")}</p>)}
    {run.running && <p className={styles.runNotice} role="status">{t("Running /")} {run.running.method ? methodName(run.running.method, t) : run.running.kind} · {new Date(run.running.started_at).toLocaleTimeString()}  {t("Started")}</p>}
    {budgetMessage ? <p className={styles.error} role="alert">{budgetMessage}</p>
      : run.error && <p className={styles.error} role="alert">{runtime(run.error.message)}  {t("/ Error code")} {run.error.code}</p>}
    {(!run.needs_input || run.steps.length > 0) && <><RunAnswer run={run} warnings={warnings} onSelect={index => {
      setOpen(index);
      setTab("result");
      stepDetail.current?.focus({ preventScroll: true });
      stepDetail.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }} />
    <RunRemediations run={run} mine={mine} objects={objects} onDone={() => { reload(); reloadCatalog(); }} />
    </>}
    <div className={styles.runWorkspace} data-graph={!!(run.recipe_snapshot || run.steps.length > 1) || undefined}>
    {(run.recipe_snapshot || run.steps.length > 1) && <RunGraph run={run} methods={manifests ?? []} titles={byRef} selected={current} onSelect={(index, linked) => { setOpen(index); setTab(linked ? "settings" : "result"); stepDetail.current?.focus({ preventScroll: true }); stepDetail.current?.scrollIntoView({behavior:"smooth",block:"start"}); }} />}
    {selectedStep ? <section ref={stepDetail} id="run-step-detail" tabIndex={-1} aria-labelledby="run-step-heading" className={styles.runStepDetail}><span>{t("{current} / {total} steps", { current: current + 1, total: run.steps.length })}</span><h2 id="run-step-heading">{manifests?.find(m=>m.name===selectedStep.step.method)?.label || methodName(selectedStep.step.method, t)}</h2><p className={styles.runPurpose}><span>{t("Analysis purpose")}</span>{readableInstruction(stepPurpose(selectedStep.step, t, run), objects)}</p>
      {mine && !run.preview && improveHref(selectedStep) && <Link className={styles.runStepEdit} href={improveHref(selectedStep)!}><Pencil size={13} />{selectedStep.result.status === "success" ? t("Improve this step in the Recipe") : t("Fix this step in the Recipe")}</Link>}
      {isSourcePurpose(selectedStep.step, run) && selectedStep.step.purpose && <div className={styles.runPurposeContext}><p><strong>{t("Period for this run")}</strong> {periodLabel}</p><p><strong>{t("Step description when registered")}</strong> {selectedStep.step.purpose}</p><span>{t("Original step description. See this Run's dates and settings for its actual scope.")}</span></div>}
      {selectedStep.skill && (selectedStep.skill.status !== "completed" || selectedStep.skill.queries.some(query => query.error || query.status === "interrupted")) && <div className={styles.executionStrip} aria-label={t("Skill execution status")}><span>{selectedStep.skill.status === "awaiting_agent" ? t("Waiting for AI") : selectedStep.skill.status === "refused" ? t("Analysis stopped") : t("Query step complete")}</span><span>{t("Recorded queries")} {selectedStep.skill.queries.length}</span>
        {selectedStep.skill.queries.some(query => query.error || query.status === "interrupted") && <button type="button" onClick={() => setTab("queries")}>{t("Inspect failed queries")}</button>}
      </div>}
      {selectedStep.skill && tab !== "queries" && selectedStep.skill.queries.some(query => query.error) && <p role="alert" className={styles.runQueryFailure}>{runtime(selectedStep.skill.queries.find(query => query.error)?.error?.message ?? "")}</p>}
      <WorkspaceTabs id="run" label={t("Analysis step details")} value={tab} onChange={setTab} items={([
        ['result', t("Result")], ...(additional.length || stepChecks.length || stepWarnings.length ? [['additional', additional.length ? t("Checks and additional results ({count})", { count: additional.length }) : t("Run validation")]] : []),
        ['settings', t("Settings used")], ['queries', t("{n} queries", { n: selectedStep.skill ? selectedStep.skill.queries.length : selectedStep.result.provenance.queries.length })], ['sources', t("Sources")]
      ]).map(([value,label]) => ({value,label}))} />
      <div id={`run-panel-${tab}`} role="tabpanel" aria-labelledby={`run-tab-${tab}`} className={styles.runTabPanel}>
        {tab === "result" && <>{selectedFinding && selectedFinding !== t("View result") && selectedFinding !== selectedStep.result.primary?.title ? <strong className={styles.runFinding}>{selectedFinding}</strong> : null}<RunResultChart artifact={selectedStep.result.primary} />
          <ResultView result={selectedStep.skill && selectedStep.result.primary ? { ...selectedStep.result, primary: { ...selectedStep.result.primary, title: t("Query results") } } : selectedStep.result} titles={byRef} showRunLink={false} showEvidence={false} expanded /></>}
        {tab === "settings" && <><RunSettings record={selectedStep} titles={byRef} manifest={manifests?.find(m => m.name === selectedStep.step.method)} /><div className={styles.runTechnical}><h3>{t("Shared analysis scope")}</h3><dl><div><dt>{t("Analysis period")}</dt><dd>{periodLabel}</dd></div><div><dt>{t("Date basis")}</dt><dd>{timeTitle || t("Not set")} {scope.time_dimension && byRef.has(scope.time_dimension) && <CubeLink semanticRef={scope.time_dimension} />}</dd></div></dl></div>{scope.filters?.length ? <div className={styles.runFilterSummary}><strong>{t("Shared filters")}</strong><p>{readableValue(scope.filters, byRef, t)}</p></div> : null}</>}
        {tab === "queries" && (selectedStep.skill ? <SkillQueryActivity key={current} skill={selectedStep.skill} titles={byRef} /> : <RunQueries result={selectedStep.result} />)}
        {tab === "additional" && <>{stepChecks.length > 0 && <section className={styles.runChecks}><h3>{t("Run validation")}</h3><ul>{stepChecks.map((item, index) => <li key={index}><span>{item.status === "pass" ? t("Passed") : item.status === "warning" ? t("Caution") : t("Not met")}</span><p>{runtime(item.message)}</p></li>)}</ul></section>}{stepWarnings.length > 0 && <section className={styles.runChecks}><h3>{t("Notes for interpretation")}</h3><ul>{stepWarnings.map((warning, index) => <li key={index}><p>{runtime(warning)}</p></li>)}</ul></section>}{additional.map((artifact, index) => <ArtifactView key={index} artifact={artifact} titles={byRef} expanded />)}</>}
        {tab === "sources" && <><RunProcedure run={run} detailed /><div className={styles.runSourceActions}>{run.method_guides?.map((guide,index) => <button type="button" key={guide.name} className="ghost" onClick={() => setReferenceGuide(index)}>{t("Referenced Skill instructions")}</button>)}<button type="button" className="ghost" onClick={() => setSnapshotOpen(true)}>{selectedStep.skill ? t("View execution-time instructions") : t("Execution-time Python code")}</button></div><RunSources result={selectedStep.result} titles={byRef} author={selectedStep.author} />{run.author && JSON.stringify(run.author) !== JSON.stringify(selectedStep.author) && <AuthorInfo author={run.author} label={t("Product that started the analysis")} />}{run.conclusion_author && JSON.stringify(run.conclusion_author) !== JSON.stringify(selectedStep.author) && <AuthorInfo author={run.conclusion_author} label={t("Product and model that wrote the conclusion")} />}<div className={styles.runTechnical}><dl><div><dt>{t("Run ID")}</dt><dd>{run.id}</dd></div><div><dt>{t("Started at")}</dt><dd>{new Date(run.created_at).toLocaleString()}</dd></div></dl></div></>}
      </div>
    </section> : !run.needs_input && <div className={styles.placeholder}><History size={20} />{t("No analysis steps have run yet.")}</div>}
    </div>
    <InspectorDialog title={selectedStep?.skill ? t("Execution-time Skill instructions") : t("Execution-time Python code")} open={snapshotOpen} onClose={() => setSnapshotOpen(false)}>
      {selectedStep?.skill ? <><p>v{selectedStep.skill.guide.version}  {t("/ instructions saved at execution")}</p><MethodMarkdown content={selectedStep.skill.guide.markdown} /><p className={styles.contentHash}>SHA-256 {selectedStep.skill.guide.sha256}</p></> : <SourceEvidence source={selectedStep?.code} historical />}
    </InspectorDialog>
    <RunGoals run={run} onSelect={index => { setOpen(index); setTab("result"); }} />
    {mine && run.status === "open" && !run.running && !run.active_skill_step && !run.awaiting_wiring &&
      <section className={styles.runHandoff} aria-label={t("Continue in AI")}>
        <div><h2>{t(run.needs_input ? "Period needs confirming" : "Next action")}</h2></div>
        <AskAgent prompt={runPrompt(run, t)} label={t("Continue in AI")} />
      </section>}
    {registrationVisible && <section className={styles.runRecipeDecision} aria-label={t("Make a Recipe from this Run")}>
      <Link className={styles.runPrimary} href={`/recipes/new?${candidateParams.toString()}`}><BookPlus size={16} />{t("Make a Recipe from this Run")}</Link>
      {rejectedCalculations > 0 && <p className={styles.runActionNote}>{t("Calculations that did not pass validation")} {rejectedCalculations}{t("are saved with their settings and checks. Failed checks stop a rerun; no fallback comparison is used.")}</p>}
    </section>}
    {canShare && <dialog ref={shareDialog} className={styles.runDialog} aria-label={t("Sharing settings")}><header><h2>{t("Share run")}</h2><button type="button" aria-label={t("Close")} title={t("Close")} onClick={() => shareDialog.current?.close()}><X size={18} /></button></header><Share run={run} onDone={() => { reload(); shareDialog.current?.close(); }} /></dialog>}
  </div></MethodNamesProvider>;
}

function Share({ run, onDone }: { run: Run; onDone: () => void }) {
  const t = useT();
  const [text, setText] = useState(run.shared_with.join(", "));
  const [err, setErr] = useState<string | null>(null);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api(`/runs/${run.id}:share`, { body: { subjects: text.split(",").map((x) => x.trim()).filter(Boolean) } });
      onDone();
    } catch (x) { setErr((x as Error).message); }
  }
  return (
    <form onSubmit={save} className={styles.shareForm}>
      <label htmlFor="run-share-subjects">{t("User IDs to share with")}</label>
      <input id="run-share-subjects" value={text} onChange={(e) => setText(e.target.value)} placeholder={t("e.g. {example}", { example: "analyst@company.com" })} />
      <button type="submit" className="ghost">{t("Save sharing settings")}</button>
      <span className="hint">{t("Only users with metric access can view this Run.")}</span>
      {err && <span className={styles.inlineError}>{err}</span>}
    </form>
  );
}
