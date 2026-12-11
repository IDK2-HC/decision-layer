"use client";

import Link from "next/link";
import { useId, useState, type ReactNode } from "react";
import { AlertTriangle, ArrowDown, ArrowUpRight, BookOpen, CheckCircle2, Circle, CircleX, Clock, Compass, Copy, Sparkles } from "lucide-react";
import type { Run, SemanticObject } from "@/lib/api";
import { formatKst } from "@/lib/format-time";
import { useT } from "@/lib/i18n";
import { recipeTitle } from "@/lib/recipe-title";
import { runOriginLabel } from "@/lib/run-origin";
import { semanticName } from "@/lib/semantic-name";
import { recordedQueryCount, runPeriod } from "./run-facts";
import type { RunIssue } from "./run-issues";
import { runStatusPill, type RunPill } from "./run-status";
import { RunTitle } from "./run-title";
import styles from "./run-header.module.css";

const icons = { failed: CircleX, success: CheckCircle2, warning: AlertTriangle, running: Clock, waiting: Sparkles, neutral: Circle };

export function RunStatusPill({ pill }: { pill: RunPill }) {
  const t = useT();
  const Icon = icons[pill.tone];
  return <span className={styles.pill} data-tone={pill.tone}><Icon size={14} aria-hidden="true" />{t(pill.label)}</span>;
}

export function RunTime({ value }: { value: string }) {
  const text = formatKst(value);
  if (!text) return null;
  return <time dateTime={value} title={`${formatKst(value, { seconds: true })} · ${new Date(value).toISOString()}`}>{text}</time>;
}

export function RunSummaryHeader({ run, mine, onSaved, actions, children }: {
  run: Run; mine: boolean; onSaved: () => void; actions?: ReactNode; children?: ReactNode;
}) {
  const t = useT();
  return <header className={styles.header} aria-label={t("Question and run details")}>
    <div className={styles.meta}><RunStatusPill pill={runStatusPill(run)} /><span>{runOriginLabel(run.origin, t)}</span>
      <RunTime value={run.created_at} />{run.preview && <span>{t("Preview")}</span>}{actions && <div className={styles.actions}>{actions}</div>}
    </div>
    <RunTitle run={run} mine={mine} onSaved={onSaved} />
    {children}
  </header>;
}

const operators: Record<string, string> = {
  equals: "=", notEquals: "≠", gt: ">", gte: "≥", lt: "<", lte: "≤", contains: "contains", set: "is set", notSet: "is not set",
};

export function RunMetaChips({ run, titles }: { run: Run; titles: Map<string, SemanticObject> }) {
  const t = useT();
  const period = runPeriod(run);
  const count = recordedQueryCount(run);
  const snapshot = run.recipe_snapshot;
  const identity = run.plan.recipe?.replace(/^recipe:\/\//, "").split("@");
  const recipeName = snapshot?.name ?? identity?.[0];
  const version = identity?.[1] ?? snapshot?.version;
  const metrics = recipeName ? [] : [...new Set(run.steps.map(record => record.step.bindings.metric)
    .filter((ref): ref is string => typeof ref === "string" && ref.includes("://")))].map(ref => semanticName(ref, titles) ?? ref);
  const filters = (run.plan.scope.filters ?? []).flatMap(value => {
    if (!value || typeof value !== "object" || !("member" in value) || typeof value.member !== "string") return [];
    const operator = "operator" in value && typeof value.operator === "string" ? operators[value.operator] ?? value.operator : "";
    const values = "values" in value && Array.isArray(value.values) ? value.values.map(String) : [];
    return [{ member: value.member, label: semanticName(value.member, titles) || value.member.split("/").at(-1), operator, values }];
  });
  return <div className={styles.chips}>
    {period && <span className={styles.chip}>{t(period.label)} <strong>{period.dates?.join(" ~ ") ?? t("All periods")}</strong>
      {period.source && <span>· {t(period.source)}</span>}</span>}
    <span className={styles.chip}>{recipeName ? <><BookOpen size={14} aria-hidden="true" /><span>{t("Recipe")}</span>
      <Link href={`/recipes/${encodeURIComponent(recipeName)}`} title={recipeName}>{snapshot ? recipeTitle(snapshot, 48) : recipeName}<ArrowUpRight size={13} aria-hidden="true" /></Link>
      {version && <strong>v{version}</strong>}</> : <><Compass size={14} aria-hidden="true" />{t("Exploratory")}</>}</span>
    {filters.map(({ member, label, operator, values }, index) => <span className={styles.chip} data-filter key={member + index}
      title={[member, operator, ...values].join(" ")}><strong>{label} {t(operator)} {values.slice(0, 3).join(", ")}</strong>
      {values.length > 3 && <span>{t("and {count} more", { count: values.length - 3 })}</span>}</span>)}
    {count > 0 && <span className={styles.chip}>{t("{count} query attempts", { count })}</span>}
    {metrics.length > 0 && <span className={styles.chip}><strong title={metrics.join(" · ")}>{metrics.join(" · ")}</strong></span>}
  </div>;
}

export function CopyRunError({ text }: { text: string }) {
  const t = useT();
  const [copied, setCopied] = useState<"ok" | "error">();
  return <><button type="button" onClick={async () => {
    try { await navigator.clipboard.writeText(text); setCopied("ok"); }
    catch { setCopied("error"); }
  }}><Copy size={14} aria-hidden="true" />{t("Copy error")}</button>
    {copied && <span role="status">{t(copied === "ok" ? "Copied" : "Could not copy. Select and copy the text manually.")}</span>}</>;
}

export function RunFailureBanner({ issues, run, onJump }: { issues: RunIssue[]; run: Run; onJump: (step: number) => void }) {
  const t = useT();
  const id = useId();
  const [expanded, setExpanded] = useState(false);
  const [first, ...remaining] = issues;
  if (!first) return null;
  const failed = run.status === "failed";
  const Icon = failed ? CircleX : AlertTriangle;
  const title = first.source === "budget" ? t("Query limit reached")
    : first.stepIndex == null ? t("The analysis run failed")
    : t(failed ? "Step {number} failed" : "Step {number} stopped", { number: first.stepIndex + 1 });
  const jump = first.stepIndex ?? issues.find(issue => issue.stepIndex != null)?.stepIndex;
  return <section className={styles.banner} data-warning={!failed || undefined} role="alert" aria-labelledby={id}>
    <Icon size={20} aria-hidden="true" />
    <div>
      <header><h2 id={id}>{title}</h2>{first.code && <code title={t("Error code")}>{first.code}</code>}</header>
      <pre tabIndex={0}>{first.message}</pre>
      {expanded && remaining.map((issue, index) => <pre tabIndex={0} key={index}>{issue.message}</pre>)}
      {/query limit/i.test(first.message) && first.source !== "budget" &&
        <p>{t("Cube rejected this query. Narrow the period, grouping or row limit and run it again.")}</p>}
      <div className={styles.buttons}>
        {jump != null && <button type="button" data-tint onClick={() => onJump(jump)}>{t("Show step")}<ArrowDown size={14} aria-hidden="true" /></button>}
        <CopyRunError text={["Run " + run.id, ...issues.map(issue => issue.message)].join("\n")} />
        {remaining.length > 0 && <button type="button" aria-expanded={expanded} onClick={() => setExpanded(value => !value)}>
          {expanded ? t("Collapse") : t("and {count} more", { count: remaining.length })}</button>}
      </div>
    </div>
  </section>;
}
