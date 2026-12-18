"use client";
import { SourceEvidence, MethodMarkdown } from "@/features/methods/method-content";
import { Disclosure } from "@/components/disclosure";
import { InspectorDialog } from "@/components/inspector-dialog";
import { WorkspaceTabs } from "@/components/workspace-tabs";
import { LoadingState } from "@/components/loading-indicator";

import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ArrowLeft, BookPlus, CheckCircle2, History, Pencil, X } from "lucide-react";

import { readableInstruction } from "@/features/recipes/wiring";
import { CubeLink } from "@/components/cube-link";
import { ArtifactView, ResultView } from "@/components/result";
import { RunGraph, runGraphStepCount } from "@/features/runs/run-graph";
import { RunAnswer } from "@/features/runs/run-answer";
import { RunGoals } from "@/features/runs/run-goals";
import { RunRemediations } from "@/features/runs/run-remediation";
import { runHeadingText } from "@/features/runs/run-title";
import { RunFailureBanner, RunMetaChips, RunStatusPill, RunSummaryHeader, RunTime } from "@/features/runs/run-header";
import { RunQuestion } from "@/features/runs/run-question";
import { StepEvidenceCard, StepFailureCard, StepQueryCard, StepResultCard } from "@/features/runs/run-step-cards";
import { collectRunIssues } from "@/features/runs/run-issues";
import { RunActions } from "@/features/runs/run-delete";
import { RunProcedure } from "@/features/runs/run-procedure";
import { runDisplayStatus, stepStatusPill } from "@/features/runs/run-status";
import { queryBudgetStop } from "@/features/runs/run-query-budget";
import { runPeriod } from "@/features/runs/run-facts";
import { AuthorInfo, RunQueries, RunSettings, RunSources, readableValue } from "@/features/runs/run-evidence";
import { api, MethodManifest, Run, type Validation } from "@/lib/api";
import { useApi, useCatalog } from "@/lib/hooks";
import { semanticName } from "@/lib/semantic-name";
import { isRoutineSkillNotice, useRuntimeMessage } from "@/lib/runtime-messages";
import { useT } from "@/lib/i18n";
import { AskAgent, runPrompt } from "@/features/agent/agent-handoff";
import { methodName, MethodNamesProvider } from "@/lib/method-name";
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
  const [tab, setTab] = useState<string | null>(null);
  const [snapshotOpen, setSnapshotOpen] = useState(false);
  const [referenceGuide, setReferenceGuide] = useState<number | null>(null);
  const shareDialog = useRef<HTMLDialogElement>(null);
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
  const timeTitle = scope.time_dimension ? semanticName(scope.time_dimension, byRef) ?? t("Date dimension name needs checking") : null;
  const canShare = mine && !run.preview && !run.caller.subject?.startsWith("service:");
  const selectedStep = run.steps[current];
  const selectedFinding = selectedStep ? stepFinding(selectedStep, t) : "";
  const queryArtifacts = new Set(selectedStep?.skill?.queries.flatMap(query => query.result?.primary ? [JSON.stringify(query.result.primary)] : []) ?? []);
  const additional = selectedStep?.result.artifacts.filter(artifact => (!Array.isArray(artifact.data) || artifact.data.length > 0) && !queryArtifacts.has(JSON.stringify(artifact))) ?? [];
  const passedChecks = selectedStep?.result.validation?.filter(item => item.status === "pass" && !isRoutineSkillNotice(item.message)) ?? [];
  const hasAdditionalEvidence = additional.length > 0 || passedChecks.length > 0;
  const evidenceTab = tab === "sources" || tab === "settings" || (tab === "additional" && hasAdditionalEvidence)
    ? tab : hasAdditionalEvidence ? "additional" : "settings";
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
  function validationMessage(item: Validation) {
    const { latest, end } = item.details ?? {};
    return item.code === "DATA_STALE" && typeof latest === "string" && typeof end === "string"
      ? t("Data ends on {latest}; results through {end} may be incomplete.", { latest, end }) : runtime(item.message);
  }
  const issues = collectRunIssues(run, {
    budgetMessage, budgetStep: budget?.step ?? null, runtime, validationMessage, isRoutine: isRoutineSkillNotice,
  });
  const bannerIssues = !run.running && (run.status === "failed" || stopped || displayStatus === "partial")
    ? issues.filter(issue => issue.severity === "error") : [];
  const visibleIssueKeys = new Set(issues.filter(issue => issue.stepIndex != null || bannerIssues.includes(issue))
    .map(issue => `${issue.code}:${issue.message}`));
  const warnings = [...new Map([...run.validation, ...run.steps.flatMap(record => record.result.validation ?? [])]
    .filter(item => item.status !== "pass" && !(budget && item.code === "QUERY_BUDGET_EXCEEDED") &&
      !visibleIssueKeys.has(`${item.code}:${validationMessage(item)}`))
    .map(item => [`${item.code}:${item.message}`, item])).values()];
  const stepIssues = issues.filter(issue => issue.stepIndex === current);
  const question = run.plan.question ?? "";
  const showQuestion = question.trim() && (question.trim() !== runHeadingText(run, t) || /[\r\n]/.test(question));
  const methodLabel = selectedStep && (manifests?.find(m => m.name === selectedStep.step.method)?.label || methodName(selectedStep.step.method, t));
  const failedStep = selectedStep?.result.status === "failed" || selectedStep?.result.status === "refused";
  const editHref = mine && !run.preview ? improveHref(selectedStep) : null;
  const graphSteps = runGraphStepCount(run);

  function jump(id: string) {
    requestAnimationFrame(() => {
      const section = document.getElementById(id);
      section?.focus({ preventScroll: true });
      section?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  }
  function selectStep(index: number, linked = false) {
    setOpen(index);
    setTab(linked ? "settings" : null);
    jump(linked ? "run-step-evidence" : "run-step-detail");
  }

  return <MethodNamesProvider methods={manifests ?? []}><div className={`${styles.page} ${styles.runPage}`}>
    <Link className={styles.back} href="/runs"><ArrowLeft size={15} />{t("Runs")}</Link>
    <RunSummaryHeader run={run} mine={mine} onSaved={reload}
      actions={mine && <RunActions run={run} onDeleted={() => router.push("/runs")} onShare={canShare ? () => shareDialog.current?.showModal() : undefined} />}>
      <RunMetaChips run={run} titles={byRef} />
      {!run.steps.length && !!run.recipe_review?.length && <RunProcedure run={run} detailed reviews />}
      {run.team_notes && run.team_notes.length > 0 && <section><h2>{t("Earlier Notes recorded with this analysis")} ({run.team_notes.length})</h2>
        {run.team_notes.map(note => <div key={note.id}><strong>{note.title}</strong><small> · {t("Revision {revision}", { revision: note.revision })}</small><p>{note.body}</p></div>)}</section>}
      <RunFailureBanner issues={bannerIssues} run={run} onJump={selectStep} />
    </RunSummaryHeader>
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
    {run.running && <p className={styles.runNotice} role="status">{t("Running /")} {run.direct_query ? t("Direct Cube query") : run.running.method ? methodName(run.running.method, t) : run.running.kind} · <RunTime value={run.running.started_at} />  {t("Started")}</p>}
    {showQuestion && <RunQuestion key={run.id} question={question} />}
    {run.direct_query && <section className={styles.runStepDetail} aria-labelledby="direct-cube-heading">
      <div className={styles.runStepHeading}><h2 id="direct-cube-heading">{t("Direct Cube query")}</h2></div>
      {run.direct_query.result && <ResultView result={run.direct_query.result} titles={byRef}
        showRunLink={false} showEvidence={false} showPrimaryTitle={false} />}
      <Disclosure summary={t("Original query request")}><pre>{JSON.stringify(run.direct_query.spec, null, 2)}</pre></Disclosure>
      {run.direct_query.result && <RunQueries result={run.direct_query.result} />}
    </section>}
    {!run.direct_query && (!run.needs_input || run.steps.length > 0) && <><RunAnswer run={run} warnings={warnings}
      hideEmptySummary={bannerIssues.length > 0} onSelect={selectStep} />
    <RunRemediations run={run} mine={mine} objects={objects} onDone={() => { reload(); reloadCatalog(); }} />
    </>}
    <div className={styles.runWorkspace} data-graph={graphSteps >= 3 || undefined}>
    {graphSteps > 0 && <RunGraph run={run} methods={manifests ?? []} titles={byRef} selected={current} onSelect={selectStep} />}
    {selectedStep && methodLabel ? <section id="run-step-detail" tabIndex={-1} aria-labelledby="run-step-heading" className={styles.runStepDetail}>
      {run.steps.length > 1 && <span>{t("{current} / {total} steps", { current: current + 1, total: run.steps.length })}</span>}
      <div className={styles.runStepHeading}><h2 id="run-step-heading">{methodLabel}</h2><RunStatusPill pill={stepStatusPill(selectedStep)} /></div>
      <p className={styles.runPurpose}><span>{t("Analysis purpose")}</span>{readableInstruction(stepPurpose(selectedStep.step, t, run), objects)}</p>
      {!failedStep && editHref && <Link className={styles.runStepEdit} href={editHref}><Pencil size={13} />{t("Improve this step in the Recipe")}</Link>}
      {isSourcePurpose(selectedStep.step, run) && selectedStep.step.purpose && <div className={styles.runPurposeContext}><p><strong>{t("Period for this run")}</strong> {periodLabel}</p><p><strong>{t("Step description when registered")}</strong> {selectedStep.step.purpose}</p><span>{t("Original step description. See this Run's dates and settings for its actual scope.")}</span></div>}
      {selectedStep.skill && (selectedStep.skill.status !== "completed" || selectedStep.skill.queries.some(query => query.error || query.status === "interrupted")) && <div className={styles.executionStrip} aria-label={t("Skill execution status")}><span>{selectedStep.skill.status === "awaiting_agent" ? t("Waiting for AI") : selectedStep.skill.status === "refused" ? t("Analysis stopped") : t("Query step complete")}</span><span>{t("Recorded queries")} {selectedStep.skill.queries.length}</span>
        {selectedStep.skill.queries.some(query => query.error || query.status === "interrupted") && <button type="button" onClick={() => jump("run-step-queries")}>{t("Inspect failed queries")}</button>}
      </div>}
      <StepFailureCard step={selectedStep} issues={stepIssues} runId={run.id} editHref={failedStep ? editHref : null} />
      <StepResultCard step={selectedStep} finding={selectedFinding} titles={byRef} />
      <StepQueryCard key={current} step={selectedStep} titles={byRef} />
      <StepEvidenceCard step={selectedStep} method={methodLabel} titles={byRef}
        recipe={recipe ? `${recipe.name}@${recipe.version}` : run.plan.recipe?.replace(/^recipe:\/\//, "")}>
        <WorkspaceTabs id="run" flush label={t("Analysis step details")} value={evidenceTab} onChange={setTab} items={[
          ...(hasAdditionalEvidence ? [{ value: "additional", label: additional.length ? t("Checks and additional results ({count})", { count: additional.length }) : t("Run validation") }] : []),
          { value: "settings", label: t("Settings used") }, { value: "sources", label: t("Sources") },
        ]} />
        <div id={`run-panel-${evidenceTab}`} role="tabpanel" aria-labelledby={`run-tab-${evidenceTab}`} className={styles.runTabPanel}>
        {evidenceTab === "settings" && <><RunSettings record={selectedStep} titles={byRef} manifest={manifests?.find(m => m.name === selectedStep.step.method)} /><div className={styles.runTechnical}><h3>{t("Shared analysis scope")}</h3><dl><div><dt>{t("Analysis period")}</dt><dd>{periodLabel}</dd></div><div><dt>{t("Date basis")}</dt><dd>{timeTitle || t("Not set")} {scope.time_dimension && byRef.has(scope.time_dimension) && <CubeLink semanticRef={scope.time_dimension} />}</dd></div></dl></div>{scope.filters?.length ? <div className={styles.runFilterSummary}><strong>{t("Shared filters")}</strong><p>{readableValue(scope.filters, byRef, t)}</p></div> : null}</>}
        {evidenceTab === "additional" && <>{passedChecks.length > 0 && <Disclosure summary={t("{count} passed checks", { count: passedChecks.length })}
          className={additional.length ? styles.passedChecksWithResults : undefined}>
          <ul className={styles.passedChecksList}>{passedChecks.map((item, index) => <li key={index}>
            <CheckCircle2 size={14} aria-hidden="true" /><span>{runtime(item.message)}</span>
          </li>)}</ul></Disclosure>}
          {additional.map((artifact, index) => <ArtifactView key={index} artifact={artifact} titles={byRef} expanded />)}</>}
        {evidenceTab === "sources" && <><RunProcedure run={run} detailed /><div className={styles.runSourceActions}>{run.method_guides?.map((guide,index) => <button type="button" key={guide.name} className="ghost" onClick={() => setReferenceGuide(index)}>{t("Referenced Skill instructions")}</button>)}<button type="button" className="ghost" onClick={() => setSnapshotOpen(true)}>{selectedStep.skill ? t("View execution-time instructions") : t("Execution-time Python code")}</button></div><RunSources result={selectedStep.result} titles={byRef} author={selectedStep.author} />{run.author && JSON.stringify(run.author) !== JSON.stringify(selectedStep.author) && <AuthorInfo author={run.author} label={t("Product that started the analysis")} />}{run.conclusion_author && JSON.stringify(run.conclusion_author) !== JSON.stringify(selectedStep.author) && <AuthorInfo author={run.conclusion_author} label={t("Product and model that wrote the conclusion")} />}<div className={styles.runTechnical}><dl><div><dt>{t("Run ID")}</dt><dd>{run.id}</dd></div><div><dt>{t("Started at")}</dt><dd><RunTime value={run.created_at} /></dd></div></dl></div></>}
        </div>
      </StepEvidenceCard>
    </section> : !run.direct_query && !run.needs_input && <div className={styles.placeholder}><History size={20} />{t("No analysis steps have run yet.")}</div>}
    </div>
    <InspectorDialog title={selectedStep?.skill ? t("Execution-time Skill instructions") : t("Execution-time Python code")} open={snapshotOpen} onClose={() => setSnapshotOpen(false)}>
      {selectedStep?.skill ? <><p>v{selectedStep.skill.guide.version}  {t("/ instructions saved at execution")}</p><MethodMarkdown content={selectedStep.skill.guide.markdown} /><p className={styles.contentHash}>SHA-256 {selectedStep.skill.guide.sha256}</p></> : <SourceEvidence source={selectedStep?.code} historical />}
    </InspectorDialog>
    <RunGoals run={run} onSelect={selectStep} />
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
