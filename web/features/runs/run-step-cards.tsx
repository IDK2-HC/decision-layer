"use client";

import Link from "next/link";
import { AlertTriangle, CircleX, Info, Pencil } from "lucide-react";
import type { ReactNode } from "react";
import { ResultView } from "@/components/result";
import { useT } from "@/lib/i18n";
import { semanticName } from "@/lib/semantic-name";
import type { Run, SemanticObject } from "@/lib/api";
import { CopyRunError } from "./run-header";
import { RunQueries } from "./run-evidence";
import type { RunIssue } from "./run-issues";
import { RunResultChart } from "./run-result-chart";
import { SkillQueryActivity } from "./skill-query-activity";
import styles from "./run-step-cards.module.css";

type Step = Run["steps"][number];
type Titles = Map<string, SemanticObject>;

export function StepFailureCard({ step, issues, runId, editHref }: {
  step: Step; issues: RunIssue[]; runId: string; editHref?: string | null;
}) {
  const t = useT();
  const stopped = step.result.status === "failed" || step.result.status === "refused";
  if (!stopped && !issues.length) return null;
  const danger = stopped || issues.some(issue => issue.severity === "error");
  const noQueries = !step.result.provenance.queries.length && !step.skill?.queries.length;
  const cube = issues.some(issue => issue.severity === "error" && /\bcube\b/i.test(issue.message));
  return <section className={styles.card} data-tone={danger ? "error" : "warning"} aria-labelledby="run-step-issue-heading">
    <header><h3 id="run-step-issue-heading">{t(step.result.status === "failed" ? "This step failed"
      : step.result.status === "refused" ? "This step stopped because a condition was not met" : "Items to check")}</h3>
      {editHref && <Link href={editHref}><Pencil size={13} aria-hidden="true" />{t("Fix this step in the Recipe")}</Link>}</header>
    <div className={styles.body}>
      {issues.length > 0 && <ul className={styles.issues}>{issues.map((issue, index) => {
        const Icon = issue.severity === "error" ? CircleX : AlertTriangle;
        return <li key={index}><Icon size={16} aria-hidden="true" /><div>
          <pre tabIndex={0}>{issue.message}</pre>{issue.code && <small>{issue.code}</small>}
        </div></li>;
      })}</ul>}
      {stopped && noQueries && <p className={styles.note}><Info size={16} aria-hidden="true" />{t(cube
        ? "No SQL was recorded because the step failed at the Cube request stage, before SQL generation/execution."
        : "No queries were recorded for this step.")}</p>}
      {issues.length > 0 && <div className={styles.actions}><CopyRunError text={["Run " + runId, ...issues.map(issue => issue.message)].join("\n")} /></div>}
    </div>
  </section>;
}

export function StepResultCard({ step, finding, titles }: { step: Step; finding: string; titles: Titles }) {
  const t = useT();
  const { result } = step;
  if (!result.primary && !result.artifacts.some(artifact => !Array.isArray(artifact.data) || artifact.data.length)) return null;
  const shown = step.skill && result.primary ? { ...result, primary: { ...result.primary, title: t("Query results") } } : result;
  return <section className={styles.card} aria-labelledby="run-step-result-heading">
    <header><h3 id="run-step-result-heading">{t("Result summary")}</h3></header>
    <div className={styles.body}>
      {finding && finding !== t("View result") && finding !== result.primary?.title && <strong>{finding}</strong>}
      <RunResultChart artifact={result.primary} />
      <ResultView result={shown} titles={titles} showRunLink={false} showEvidence={false} expanded />
    </div>
  </section>;
}

export function StepQueryCard({ step, titles }: { step: Step; titles: Titles }) {
  const t = useT();
  const queries = step.result.provenance.queries;
  const count = step.skill ? step.skill.queries.length : queries.length;
  const elapsed = queries.reduce((total, query) => total + query.elapsed_ms, 0);
  const rows = queries.reduce((total, query) => total + query.rows, 0);
  if (!count && step.result.status !== "success" && !step.skill) return null;
  if (!count && ["failed", "refused"].includes(step.result.status)) return null;
  return <section id="run-step-queries" className={styles.card} aria-labelledby="run-step-query-heading" tabIndex={-1}>
    <header><h3 id="run-step-query-heading">{t("Queries and SQL")}</h3>
      {count > 0 && <small>{step.skill ? t("{n} queries", { n: count })
        : t("{n} queries · {rows} rows · {elapsed}", { n: count, rows, elapsed: elapsed >= 1000 ? `${(elapsed / 1000).toFixed(1)} s` : `${elapsed} ms` })}</small>}</header>
    <div className={styles.bodyFlush}>
      {step.skill ? <SkillQueryActivity skill={step.skill} titles={titles} embedded />
        : count ? <RunQueries result={step.result} sqlFirst /> : <div className={styles.body}><p className={styles.note}>{t("No queries were recorded for this step.")}</p></div>}
    </div>
  </section>;
}

export function StepEvidenceCard({ step, method, recipe, titles, children }: {
  step: Step; method: string; recipe?: string; titles: Titles; children: ReactNode;
}) {
  const t = useT();
  const version = step.step.method_version ?? step.method?.split("@")[1] ?? step.result.provenance.method?.split("@")[1];
  const refs = step.result.provenance.semantic_refs ?? [];
  return <section id="run-step-evidence" className={styles.card} aria-labelledby="run-step-evidence-heading" tabIndex={-1}>
    <header><h3 id="run-step-evidence-heading">{t("Checks and evidence")}</h3>
      <div className={styles.chips}><span>{method}{version && ` v${version}`}</span>{recipe && <span>{recipe}</span>}
        {refs.slice(0, 4).map(ref => <span key={ref} title={ref}>{semanticName(ref, titles) ?? ref}</span>)}
        {refs.length > 4 && <span>{t("and {count} more", { count: refs.length - 4 })}</span>}</div>
    </header>
    <div className={styles.bodyFlush}>{children}</div>
  </section>;
}
