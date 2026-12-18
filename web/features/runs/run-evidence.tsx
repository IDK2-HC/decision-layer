"use client";

import { useId, useRef, useState } from "react";
import { Check, Copy, FileCode2, X } from "lucide-react";
import type { ExecutionAuthor, MethodManifest, Result, Run, SemanticObject } from "@/lib/api";
import { type Translate, useT } from "@/lib/i18n";
import { methodName } from "@/lib/method-name";
import { CubeLink, CubeStudioLink, cubeCatalogHref } from "@/components/cube-link";
import { Disclosure } from "@/components/disclosure";
import { semanticName } from "@/lib/semantic-name";
import { sourceLabel } from "@/features/recipes/step-input-source";
import s from "./run-evidence.module.css";

type Titles = Map<string, SemanticObject>;
const names: Record<string, string> = {
  metric: "Analysis metric", dimensions: "Dimensions to break down by", related: "Related metrics", conditions: "Comparison conditions",
  granularity: "Time unit", vs_previous: "Compare with previous period", top_n: "Groups to show", min_count: "Minimum group count",
  rank_by: "Ranked by", direction: "Sort direction", drill_path: "Selected scope", next_dimension: "Next breakdown dimension",
  current: "Analysis period", comparison: "Comparison period", subject: "Comparison subject", peers: "Peer group conditions",
  treatment: "Item to compare", target: "Target group", unit: "Analysis unit", ranges: "Condition ranges", selected_among: "Number of comparison candidates",
  treatment_measure: "Numeric item to compare", min_target_retention: "Minimum target sample retention", min_units_per_group: "Minimum sample per group",
};
const values: Record<string, string> = { month: "Month", week: "Week", day: "Day", quarter: "Quarter", year: "Year", desc: "Highest first", asc: "Lowest first", value: "Metric value", metric: "Metric value", change: "Amount of change", count: "Count" };
const sources = { method_default: "Method default", recipe: "Recipe setting", recipe_fixed: "Recipe fixed value", request: "Run request" };
const fieldName = (key: string, t: Translate) => names[key] ? t(names[key]) : key;

type ResolvedTable = { semantic_refs: Record<string, string>; period?: string[] | null; time_dimension?: string | null };

function savedTables(runtime: Result["provenance"]["runtime"]): [string, ResolvedTable][] {
  const payload = runtime?.["python.resolved_inputs"];
  if (!payload) return [];
  try {
    const parsed = JSON.parse(payload) as Record<string, ResolvedTable> | null;
    return Object.entries(parsed ?? {}).filter(([, item]) => item && item.semantic_refs);
  } catch { return []; }
}

function ResolvedTables({ tables, titles }: { tables: [string, ResolvedTable][]; titles: Titles }) {
  const t = useT();
  if (!tables.length) return null;
  return <div className={s.inputTables}>
    <h4>{t("Queried input tables")}</h4>
    {tables.map(([name, table]) => <div className={s.boundInput} key={name}>
      <h5><code>{name}</code></h5>
      <dl>
        {table.period?.length ? <div><dt>{t("Applied period")}</dt><dd>{table.period.join(" ~ ")}</dd></div> : null}
        {Object.entries(table.semantic_refs).map(([field, ref]) => <div key={field}>
          <dt><code>{field}</code></dt>
          <dd>{semanticName(ref, titles) ?? ref}{titles.has(ref) && <CubeLink semanticRef={ref} className={s.cubeLink} />}</dd>
        </div>)}
        {table.time_dimension && !Object.values(table.semantic_refs).includes(table.time_dimension) && <div>
          <dt>{t("Date dimension")}</dt><dd>{semanticName(table.time_dimension, titles) ?? table.time_dimension}
            {titles.has(table.time_dimension) && <CubeLink semanticRef={table.time_dimension} className={s.cubeLink} />}
          </dd>
        </div>}
      </dl>
    </div>)}
  </div>;
}

function StepData({ record, titles, manifest }: { record: Run["steps"][number]; titles: Titles; manifest?: MethodManifest }) {
  const t = useT();
  const tables = savedTables(record.result.provenance.runtime);
  const represented = new Set(tables.flatMap(([,table]) => [...Object.values(table.semantic_refs), table.time_dimension]));
  const refs = new Map<string, { roles: string[]; recorded: boolean }>();
  const other: { role: string; value: unknown }[] = [];
  for (const [name, value] of Object.entries(record.step.bindings)) {
    const role = manifest?.roles[name]?.label || fieldName(name, t);
    for (const item of Array.isArray(value) ? value : [value]) {
      if (typeof item !== "string" || !cubeCatalogHref(item)) {
        other.push({ role, value: item });
      } else if (!represented.has(item)) {
        const entry = refs.get(item) ?? { roles: [], recorded: false };
        entry.roles.push(role);
        refs.set(item, entry);
      }
    }
  }
  for (const ref of [...record.result.provenance.semantic_refs,
    ...(record.skill?.queries.flatMap(query => query.result?.provenance.semantic_refs ?? []) ?? [])]) {
    if (represented.has(ref) || !cubeCatalogHref(ref)) continue;
    refs.set(ref, { roles: refs.get(ref)?.roles ?? [], recorded: true });
  }
  if (!tables.length && !refs.size && !other.length) return null;
  return <section aria-label={t("Cube fields")}>
    <div className={s.fieldsHeading}><h3>{t("Cube fields")}</h3>
      {([...represented, ...refs.keys()].some(ref => ref && titles.has(ref))) && <CubeStudioLink />}
    </div>
    <ResolvedTables tables={tables} titles={titles} />
    {!!(refs.size || other.length) && <dl className={s.otherFields}>
      {[...refs].map(([ref, item]) => <div key={ref}>
        <dt>{item.roles.length ? [...new Set(item.roles)].join(" · ") : t("Recorded field")}</dt>
        <dd>{semanticName(ref, titles) ?? ref}{titles.has(ref) && <CubeLink semanticRef={ref} className={s.cubeLink} />}
          <small>{t(item.recorded ? "Recorded in this Run" : record.agent_wired ? "Input resolved for this Run" : "Configured input")}</small>
        </dd>
      </div>)}
      {other.map(({role, value}, index) => <div key={`${role}:${index}`}><dt>{role}</dt><dd>{readableValue(value, titles, t)}</dd></div>)}
    </dl>}
  </section>;
}

export function readableValue(value: unknown, titles: Titles, t: Translate): string {
  if (value == null) return t("Not configured");
  if (typeof value === "boolean") return t(value ? "Yes" : "No");
  if (typeof value === "number") return value.toLocaleString();
  if (typeof value === "string") return semanticName(value, titles) ?? (values[value] ? t(values[value]) : value);
  if (Array.isArray(value)) return value.length ? value.map(item => readableValue(item, titles, t)).join(" · ") : t("None");
  if (typeof value === "object") {
    const item = value as Record<string, unknown>;
    if (typeof item.member === "string") {
      const operators: Record<string, string> = { equals: "=", notEquals: "≠", gt: ">", gte: "≥", lt: "<", lte: "≤", contains: t("contains"), notContains: t("does not contain"), set: t("has a value"), notSet: t("has no value"), inDateRange: t("within period"), notInDateRange: t("outside period"), beforeDate: t("before"), afterDate: t("after") };
      return `${readableValue(item.member, titles, t)} ${operators[String(item.operator)] ?? item.operator ?? "="} ${readableValue(item.value ?? item.values, titles, t)}`;
    }
    return Object.entries(item).map(([key, child]) => `${fieldName(key, t)}: ${readableValue(child, titles, t)}`).join(" · ");
  }
  return String(value);
}

export function RunSettings({ record, titles, manifest }: { record: Run["steps"][number]; titles: Titles; manifest?: MethodManifest }) {
  const t = useT();
  const params = Object.entries(record.step.params).filter(([, value]) => value != null && (!Array.isArray(value) || value.length));
  const data = record.result.primary?.data;
  const period = data && typeof data === "object" && !Array.isArray(data) ? (data as Record<string, unknown>).analysis_period as { date_range?: string[] | null; source?: string } | undefined : undefined;
  return <div className={s.settings}>
    <StepData record={record} titles={titles} manifest={manifest} />
    {period && <section><h3>{t("Period actually queried")}</h3><dl><div><dt>{t("Applied period")}</dt><dd>{period.date_range?.join(" ~ ") ?? t("All periods")}<small>{t(period.source === "method_parameters" ? "Step setting" : "Run shared period")}</small></dd></div></dl></section>}
    {!!params.length && <section><h3>{t("Options applied")}</h3><dl>{params.map(([name, value]) => <div key={name}><dt>{manifest?.parameters[name]?.label || (manifest?.parameters[name]?.type === "group" ? t(name === "target" ? "Target group" : "Comparison group") : names[name] ? t(names[name]) : name.replaceAll("_", " "))}</dt><dd><span>{name === "min_target_retention" && typeof value === "number" ? `${value * 100}%` : readableValue(value, titles, t)}</span><small>{typeof record.requested_step?.params[name]==="string" && String(record.requested_step?.params[name]).startsWith("$steps.") ? t("Previous step result") : t(record.parameter_sources?.[name] ? sources[record.parameter_sources[name]] : "No origin recorded")}</small></dd></div>)}</dl></section>}
    {!!record.input_resolutions?.length && <section><h3>{t("Values selected in this run")}</h3><dl>{record.input_resolutions.map((item, index) => <div key={index}><dt>{manifest?.parameters[item.field.split(/[.[]/)[1] ?? ""]?.label || (names[item.field.split(".").at(-1) ?? ""] ? t(names[item.field.split(".").at(-1)!]) : item.field)}</dt><dd><span>{sourceLabel(item.source, t)}</span><strong>{readableValue(item.resolved, titles, t)}</strong></dd></div>)}</dl></section>}
  </div>;
}

export function AuthorInfo({ author, label }: { author?: ExecutionAuthor | null; label: string }) {
  const t = useT();
  const source = { protocol: "Reported via MCP", client_reported: "Self-reported by the client", runner: "Reported by the runner" };
  return <section className={s.author}><h3>{label}</h3><dl>
    <div><dt>{t("Product")}</dt><dd>{author?.client_name || t("Not provided")}{author?.client_version && ` · ${author.client_version}`}{author?.client_name && <small>{t(source[author.client_source ?? "client_reported"])}</small>}</dd></div>
    <div><dt>{t("AI model")}</dt><dd>{[author?.model_provider, author?.model_id].filter(Boolean).join(" · ") || t("Not provided")}{author?.model_id && <small>{t(source[author.model_source ?? "client_reported"])}</small>}</dd></div>
    {author?.model_revision && <div><dt>{t("Model revision")}</dt><dd>{author.model_revision}</dd></div>}
  </dl></section>;
}

export function RunSources({ result, titles, author }: { result: Result; titles: Titles; author?: ExecutionAuthor | null }) {
  const t = useT();
  const dialog = useRef<HTMLDialogElement>(null);
  const [rawOpen, setRawOpen] = useState(false);
  const reference = result.provenance.method ?? "";
  const [method, version] = reference.replace("method://", "").split("@");
  const label = methodName(method.replaceAll("/", "."), t);
  const kinds: Record<string, string> = { measure: "metric", dimension: "category", time_dimension: "Date dimension" };
  const connections = [...new Set(result.provenance.semantic_refs.map(ref => ref.split("://")[0]))];
  return <div className={s.sources}>
    <section className={s.sourceSection}><h3>{t("Method used")}</h3>
    {reference && <div className={s.method}><strong>{label}</strong><small>v{version || t("not recorded")}</small></div>}
    </section>
    <section className={s.sourceSection}><div className={s.fieldsHeading}><h3>{t("Data used")}{connections.length > 0 && <small>{connections.join(", ")}</small>}</h3>
      {result.provenance.semantic_refs.some(ref => cubeCatalogHref(ref) && titles.has(ref)) && <CubeStudioLink />}
    </div>
    <ul>{[...new Set(result.provenance.semantic_refs)].map(ref => {
      const object = titles.get(ref);
      return <li key={ref}><span>{t(object ? kinds[object.kind] ?? "Reference" : "Reference")}</span><div><strong>{semanticName(ref, titles) ?? t("Data name needs checking")}</strong>{object && <CubeLink semanticRef={ref} className={s.cubeLink} />}{object?.description && <small>{object.description}</small>}</div></li>;
    })}</ul>
    {!result.provenance.semantic_refs.length && <p className={s.muted}>{t("No data references were recorded.")}</p>}
    </section>
    <AuthorInfo author={author} label={t("Run request for this step")} />
    {result.provenance.runtime && Object.keys(result.provenance.runtime).length > 0 && <section className={s.author}><h3>{t("Analysis runtime")}</h3><dl>{Object.entries(result.provenance.runtime).map(([name, version]) => <div key={name}><dt>{name}</dt><dd>{version}</dd></div>)}</dl></section>}
    <button type="button" className={s.rawButton} onClick={() => { setRawOpen(true); dialog.current?.showModal(); }}><FileCode2 size={15} />{t("View raw record")}</button>
    <dialog ref={dialog} className={s.rawDialog} aria-label={t("Raw run record")} onClose={() => setRawOpen(false)}><header><h2>{t("Raw run record")}</h2><button type="button" aria-label={t("Close")} title={t("Close")} onClick={() => dialog.current?.close()}><X size={18} /></button></header>{rawOpen && <pre tabIndex={0}>{JSON.stringify(result, null, 2)}</pre>}</dialog>
  </div>;
}

export function QueryCode({ title, text, label, copyLabel }: { title: string; text: string; label: string; copyLabel: string }) {
  const t = useT();
  const [copyState, setCopyState] = useState<"" | "copied" | "failed">("");
  return <section className={s.queryCode} aria-label={title}>
    <div className={s.codeHeading}><h4>{title}</h4><button type="button" aria-label={copyLabel} title={copyLabel} onClick={async () => {
      try { await navigator.clipboard.writeText(text); setCopyState("copied"); }
      catch { setCopyState("failed"); }
    }}>{copyState === "copied" ? <Check size={16} /> : <Copy size={16} />}</button></div>
    <pre tabIndex={0} aria-label={label}>{text}</pre>
    {copyState && <p role={copyState === "failed" ? "alert" : "status"} className={s.copyFeedback}>{t(copyState === "copied" ? "Copied" : "Copy failed. Select the query text and copy it.")}</p>}
  </section>;
}

type RecordedQuery = Result["provenance"]["queries"][number];
type QueryTab = "request" | "sql";

function queryEvidence(query: RecordedQuery, number: number, t: Translate) {
  // _view is DL routing metadata, not a field accepted by the Cube API.
  const native = query.native_query;
  const request = query.provider === "cube" && native && typeof native === "object" && !Array.isArray(native)
    ? Object.fromEntries(Object.entries(native).filter(([key]) => key !== "_view")) : native;
  const requestText = typeof request === "string" ? request : JSON.stringify(request, null, 2) ?? "";
  const sql = typeof query.compiled_sql === "string" ? query.compiled_sql
    : query.compiled_sql == null ? null : JSON.stringify(query.compiled_sql, null, 2);
  const title = t("Query {number}", { number });
  const count = t("{rows} rows returned", { rows: query.rows.toLocaleString() });
  const source = [query.provider, query.instance].filter(Boolean).join(" · ");
  const elapsed = query.elapsed_ms >= 1000
    ? t("{seconds} s", { seconds: (query.elapsed_ms / 1000).toLocaleString(undefined, { maximumFractionDigits: 2 }) })
    : `${query.elapsed_ms.toLocaleString()} ms`;
  return { requestText, sql, title, source, stats: `${count} · ${elapsed}` };
}

function RunQueryRow({ query, index, compact = false }: { query: RecordedQuery; index: number; compact?: boolean }) {
  const t = useT();
  const baseId = useId();
  const [active, setActive] = useState<QueryTab>("request");
  const [copyState, setCopyState] = useState<"" | "copied" | "failed">("");
  const number = index + 1;
  const { requestText, sql, title, source, stats } = queryEvidence(query, number, t);
  const summary = compact ? t("Execution evidence") : source ? `${title} · ${source}` : title;
  const requestTitle = t(query.provider === "cube" ? "Cube request (JSON)" : "Provider request");
  const sqlTitle = t("Compiled SQL");
  const copyText = active === "request" ? requestText : (sql ?? "");
  const copyLabel = active === "request" ? t("Copy query {number}", { number }) : t("Copy SQL {number}", { number });
  const tabId = (key: QueryTab) => `${baseId}-tab-${key}`;
  const panelId = (key: QueryTab) => `${baseId}-panel-${key}`;

  function switchTab(next: QueryTab) {
    setActive(next);
    setCopyState("");
  }

  return <Disclosure variant="row" summary={summary} meta={stats} className={s.flatRow}>
    <div className={s.queryBar}>
      <div className={s.segmented} role="tablist" aria-label={title} onKeyDown={event => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const next = event.key === "Home" ? "request" : event.key === "End" ? "sql"
          : active === "request" ? "sql" : "request";
        switchTab(next);
        document.getElementById(tabId(next))?.focus();
      }}>
        <button type="button" role="tab" id={tabId("request")} aria-selected={active === "request"}
          aria-controls={panelId("request")} tabIndex={active === "request" ? 0 : -1}
          onClick={() => switchTab("request")}>{requestTitle}</button>
        <button type="button" role="tab" id={tabId("sql")} aria-selected={active === "sql"}
          aria-controls={panelId("sql")} tabIndex={active === "sql" ? 0 : -1}
          onClick={() => switchTab("sql")}>{sqlTitle}</button>
      </div>
      <button type="button" className={s.copyBtn} aria-label={copyLabel} title={copyLabel}
        disabled={active === "sql" && !sql} onClick={async () => {
          try { await navigator.clipboard.writeText(copyText); setCopyState("copied"); }
          catch { setCopyState("failed"); }
        }}>
        {copyState === "copied" ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
        <span>{t(copyState === "copied" ? "Copied" : "Copy")}</span>
      </button>
    </div>
    <div id={panelId(active)} role="tabpanel" aria-labelledby={tabId(active)} className={s.queryPanel}>
      {active === "request" ? (
        <pre tabIndex={0} aria-label={t("Query {number} raw request", { number })} className={s.queryPre}>{requestText}</pre>
      ) : sql ? (
        <pre tabIndex={0} aria-label={t("Compiled SQL {number}", { number })} className={compact ? `${s.queryPre} ${s.wrappedSql}` : s.queryPre}>{sql}</pre>
      ) : (
        <p className={s.missingSql}>{t("Compiled SQL was not recorded for this query.")}</p>
      )}
      {copyState && <p role={copyState === "failed" ? "alert" : "status"} className={s.copyFeedback}>
        {t(copyState === "copied" ? "Copied" : "Copy failed. Select the query text and copy it.")}
      </p>}
    </div>
  </Disclosure>;
}

export function RunQueries({ result, sqlFirst = false, startIndex = 0, compact = false }: { result: Result; sqlFirst?: boolean; startIndex?: number; compact?: boolean }) {
  const t = useT();
  const { queries } = result.provenance;
  if (!queries.length) return <p className={s.muted}>{t("No queries were recorded for this run.")}</p>;
  if (sqlFirst) return <div className={s.flatQueries}>
    {queries.map((query, index) => <RunQueryRow key={index} query={query} index={startIndex + index} compact={compact} />)}
  </div>;
  return <div className={s.queries}>{queries.map((query, index) => {
    const number = index + 1;
    const { requestText, sql, title, source, stats } = queryEvidence(query, number, t);
    const requestBlock = <QueryCode title={t(query.provider === "cube" ? "Cube query" : "Provider request")}
      text={requestText} label={t("Query {number} raw request", { number })} copyLabel={t("Copy query {number}", { number })} />;
    const sqlBlock = sql ? <QueryCode title={t("Compiled SQL")} text={sql} label={t("Compiled SQL {number}", { number })}
      copyLabel={t("Copy SQL {number}", { number })} /> : <p className={s.missingSql}>{t("Compiled SQL was not recorded for this query.")}</p>;
    return <section className={s.queryCard} key={index}>
      <header className={s.queryHeader}>{queries.length > 1 && <strong>{title}</strong>}
        <span>{source}</span><span>{stats}</span></header>
      {requestBlock}{sqlBlock}
    </section>;
  })}</div>;
}
