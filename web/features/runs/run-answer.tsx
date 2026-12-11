"use client";

import { useRef, useState } from "react";
import { ArrowUpRight, FileText, X } from "lucide-react";
import type { Run, Validation } from "@/lib/api";
import { formatKst } from "@/lib/format-time";
import { useT } from "@/lib/i18n";
import { useMethodName } from "@/lib/method-name";
import { InspectorDialog } from "@/components/inspector-dialog";
import { stepFinding } from "@/lib/run-story";
import { ArtifactView, ValidationList, ResultView } from "@/components/result";
import { pipelineOutputs } from "./pipeline-outputs";
import styles from "@/app/library.module.css";

export function RunAnswer({ run, warnings, onSelect, hideEmptySummary = false }: { run: Run; warnings: Validation[]; hideEmptySummary?: boolean; onSelect: (index: number) => void }) {
  const t = useT();
  const methodLabel = useMethodName(t);
  const original = useRef<HTMLDialogElement>(null);
  const [historyOpen,setHistoryOpen] = useState(false);
  const authored = run.conclusion && run.conclusion.source !== "execution" ? run.conclusion : null;
  const findings: {text:string;step_indices:number[];trial_ids?:string[]}[] = authored?.findings ?? run.steps.map((record, index) => ({ text: stepFinding(record, t), step_indices: [index] }));
  const outputs = pipelineOutputs(run);
  if (!authored && outputs.length) return <section id="run-answer" tabIndex={-1} className={styles.runAnswer} aria-label={t("Analysis answer")}>
    {outputs.map(({index, artifact}, i) => <ArtifactView key={index+":"+i} artifact={artifact} titles={new Map()} expanded />)}
    {warnings.length > 0 && <ValidationList items={warnings} />}
  </section>;
  if (!authored && !run.summary) return warnings.length > 0 ? <section className={styles.runProgressSummary} aria-label={t("Analysis answer")}><ValidationList items={warnings} /></section> : null;
  return <section id="run-answer" tabIndex={-1} className={styles.runAnswer} aria-label={t("Analysis answer")}>
    <div className={styles.runAnswerHeading}><h2>{t(authored ? "Analysis conclusion" : run.steps.length ? "Summary of step results" : "Analysis status")}</h2>{authored && <span>{run.conclusion_author?.client_name === "Decision Layer Web" ? t("Written by a user") : run.origin === "mcp" && run.conclusion_author?.client_name ? t("Written by AI") : ""}</span>}</div>
    {authored ? <p>{authored.answer}</p> : !hideEmptySummary && <p>{t(run.running ? "The analysis is in progress." : run.steps.length ? "No structured conclusion to the question was recorded. You can review the results of the steps that ran." : "No analysis steps have run yet.")}</p>}
    {findings.length > 0 && <div className={styles.runDiscovery}><h3>{t("Key findings")}</h3><ol className={styles.runFindings}>{findings.map((finding, index) => <li key={index}><span className={styles.runFindingNumber} aria-hidden="true">{index + 1}</span><div><p>{finding.text}</p><div>{finding.step_indices.filter(i => i >= 0 && i < run.steps.length).map(i => <button key={i} type="button" onClick={() => onSelect(i)}>{t("Step {number}", { number: i + 1 })} · {methodLabel(run.steps[i].step.method)}<ArrowUpRight size={13} aria-hidden="true" /></button>)}{finding.trial_ids?.map(id=><button type="button" key={id} onClick={()=>document.getElementById(`trial-${id}`)?.scrollIntoView({behavior:"smooth"})}>{t("Experimental calculation")}</button>)}</div></div></li>)}</ol></div>}
    {!!authored?.limitations.length && <div className={styles.runLimitations}><h3>{t("Limits of interpretation")}</h3><ul>{authored.limitations.map((text, index) => <li key={index}>{text}</li>)}</ul></div>}
    {!authored && run.summary && <><button type="button" className={styles.runOriginalButton} onClick={() => original.current?.showModal()}><FileText size={14} />{t("View original conclusion")}</button>
      <dialog ref={original} className={styles.runDialog} aria-label={t("Original conclusion")}><header><h2>{t("Original conclusion")}</h2><button type="button" aria-label={t("Close")} title={t("Close")} onClick={() => original.current?.close()}><X size={18} /></button></header><p className={styles.runOriginalText}>{run.summary}</p></dialog></>}
    {!!run.experimental_results?.length && <div className={styles.runLimitations}><h3>{t("Experimental calculations")}</h3>{run.experimental_results.map(trial=><section id={`trial-${trial.id}`} key={trial.id}><strong>{trial.title} · v{trial.version}</strong><p>{t("Recorded trial result from an earlier analysis.")}</p><ResultView titles={new Map()} result={trial.result} showRunLink={false} showEvidence={false} expanded /></section>)}</div>}
    {!!run.conclusion_history?.length && <button type="button" className={styles.runOriginalButton} onClick={()=>setHistoryOpen(true)}>{t("Conclusion review history")}</button>}
    <InspectorDialog title={t("Conclusion review history")} open={historyOpen} onClose={()=>setHistoryOpen(false)}>
      {run.conclusion_history?.map((item,index)=><section className={styles.runRevision} key={index}>
        <h3>{t("Revision {revision}",{revision:index+1})} · {formatKst(item.at)}</h3><p><strong>{t("Correction reason")}</strong> {item.reason}</p>
        <p>{item.conclusion?.answer||item.summary}</p>{item.conclusion?.findings?.length? <ul>{item.conclusion.findings.map((finding,i)=><li key={i}>{finding.text}</li>)}</ul>:null}
      </section>)}
    </InspectorDialog>
    {warnings.length > 0 && <ValidationList items={warnings} />}
  </section>;
}
