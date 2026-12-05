"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Activity, ArrowRight, CalendarDays, Database, Info, Search, Shapes } from "lucide-react";

import { cubeCatalogHref, CubeStudioLink } from "@/components/cube-link";
import { LoadingIndicator } from "@/components/loading-indicator";
import { api, getSourceCallerToken, type Kind, type SemanticCatalog, type SemanticObject, type SourceReadiness } from "@/lib/api";
import { useT } from "@/lib/i18n";
import styles from "../catalog.module.css";

type CatalogField = SemanticObject & { checks?: SourceReadiness["metrics"][number]["checks"] };
const types = { measure: "Measure", dimension: "Dimension", time_dimension: "Time dimension" } as const;
const icons = { measure: Activity, dimension: Shapes, time_dimension: CalendarDays };

function modelRef(ref: string) {
  return ref.slice(0, ref.lastIndexOf("/"));
}

export default function CatalogPage() {
  return <Suspense fallback={<div className={styles.loading}><LoadingIndicator /></div>}><Catalog /></Suspense>;
}

function Catalog() {
  const t = useT();
  const router = useRouter();
  const requestedRef = useSearchParams().get("ref");
  const [fields, setFields] = useState<CatalogField[]>([]);
  const detail = useRef<HTMLElement>(null);
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState<Kind | "">("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  async function loadCatalog() {
    setLoading(true);
    setError("");
    const callerToken = getSourceCallerToken();
    try {
      const [catalog, readiness] = await Promise.all([
        api<SemanticCatalog>("/semantic/catalog", { callerToken }),
        api<SourceReadiness>("/sources/current/readiness", { callerToken }).catch(() => null),
      ]);
      const checks = new Map((readiness?.metrics ?? []).map(item => [item.metric.ref, item.checks]));
      setFields(catalog.objects.filter(object => object.public !== false).map(object => ({ ...object, checks: checks.get(object.ref) })));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("Could not load the metric catalog."));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void loadCatalog(); }, []);

  const shown = useMemo(() => {
    const term = search.trim().toLowerCase();
    return fields.filter(field => (!kind || field.kind === kind) &&
      `${field.title} ${field.ref} ${field.description ?? ""}`.toLowerCase().includes(term));
  }, [fields, kind, search]);
  const groups = useMemo(() => {
    const models = new Map<string, CatalogField[]>();
    for (const field of shown) {
      const model = modelRef(field.ref);
      const members = models.get(model) ?? [];
      members.push(field);
      models.set(model, members);
    }
    return models;
  }, [shown]);
  const selected = shown.find(field => field.ref === requestedRef);
  const unavailable = requestedRef !== null && !fields.some(field => field.ref === requestedRef);

  useEffect(() => {
    if (!requestedRef || !selected || !window.matchMedia("(max-width: 860px)").matches) return;
    detail.current?.focus({ preventScroll: true });
    detail.current?.scrollIntoView({ block: "start" });
  }, [requestedRef, selected?.ref]);

  function selectField(ref: string) {
    router.replace(cubeCatalogHref(ref) ?? `/catalog?ref=${encodeURIComponent(ref)}`);
  }

  return <div className={styles.page}>
    <div className={styles.heading}>
      <div><h1>{t("Cube catalog")}</h1><p className={styles.intro}>{t("Review the fields and definitions in the connected semantic layer.")}</p></div>
      <div className={styles.headingActions}>
        <CubeStudioLink className={styles.sourceLink} />
        <Link className={styles.sourceLink} href="/sources"><Database size={16} />{t("Data connection settings")}</Link>
      </div>
    </div>

    {error ? <section className={styles.empty} role="alert">
      <Info size={22} /><h2>{t("Cannot connect to the catalog")}</h2><p>{error}</p>
      <p>{t("Check the connection address and access permissions, then try again.")}</p>
      <div className={styles.actions}><Link className={styles.primaryButton} href="/sources">{t("Open connection settings")} <ArrowRight size={16} /></Link><button className={styles.secondaryButton} onClick={() => void loadCatalog()}>{t("Retry")}</button></div>
    </section> : loading ? <div className={styles.loading} role="status"><LoadingIndicator />{t("Loading the Cube catalog…")}</div> : fields.length === 0 && requestedRef === null ? <section className={styles.empty}>
      <Database size={24} /><h2>{t("No visible Cube fields")}</h2><p>{t("Check metric definitions and your access in the semantic model.")}</p>
      <Link className={styles.primaryButton} href="/sources">{t("Check connection")} <ArrowRight size={16} /></Link>
    </section> : <section className={styles.catalog} aria-label={t("Cube catalog")}>
      <div className={styles.toolbar}>
        <label className={styles.search}><Search size={17} /><input aria-label={t("Search fields")} value={search} onChange={event => setSearch(event.target.value)} placeholder={t("Search by name, description or model")} /></label>
        <select className={styles.kind} aria-label={t("Field type")} value={kind} onChange={event => setKind(event.target.value as Kind | "")}>
          <option value="">{t("All field types")}</option>
          {(Object.keys(types) as Kind[]).map(value => <option key={value} value={value}>{t(types[value])}</option>)}
        </select>
        <span className={styles.total}>{t("{count} fields", { count: shown.length })}</span>
      </div>
      <div className={styles.metricWorkspace}>
        {(selected || unavailable) && <section ref={detail} id="metric-detail" tabIndex={-1} className={styles.detail} aria-label={t("Field details")}>
          {selected ? <><h2 aria-live="polite">{selected.title}</h2><FieldDetail field={selected} /></> : <p role="status">{t("This Cube field is unavailable in your catalog.")}</p>}
        </section>}
        <div className={styles.metricList}>{groups.size ? [...groups].map(([model, members]) => {
          const cube = model.split("/").at(-1);
          return <section className={styles.group} key={model} aria-label={t("{model} fields", { model: cube ?? model })}>
            <h2><Database size={15} />{cube}<span>{members.length}</span></h2>
            {members.map(field => {
              const Icon = icons[field.kind];
              return <button type="button" key={field.ref} className={styles.row} aria-pressed={selected?.ref === field.ref} aria-controls={selected || unavailable ? "metric-detail" : undefined} onClick={() => selectField(field.ref)}>
                <span className={styles.metricIcon}><Icon size={17} /></span>
                <span className={styles.metricCopy}><strong>{field.title}</strong><small>{[t(types[field.kind]), field.description].filter(Boolean).join(" · ")}</small></span>
                <ArrowRight size={16} className={styles.metricArrow} aria-hidden="true" />
              </button>;
            })}
          </section>;
        }) : <div className={styles.noResults}><Search size={22} /><strong>{t("No fields match")}</strong><button onClick={() => { setSearch(""); setKind(""); }}>{t("Reset search")}</button></div>}</div>
      </div>
    </section>}
  </div>;
}

function FieldDetail({ field }: { field: CatalogField }) {
  const t = useT();
  const { checks } = field;
  return <>
    {field.description && <p className={styles.description}>{field.description}</p>}
    {checks && <>
      <div className={styles.readinessTitle}><Info size={16} /><strong>{t("Confirmed in the model")}</strong></div>
      <ul className={styles.checks}>
        <li><span>{t("Time dimension")}</span><strong>{t(checks.time.status === "ready" ? "Registered" : "Not confirmed")}</strong></li>
        {(field.metric_kind === "ratio" || checks.decomposition.status !== "not_applicable") && <li><span>{t("Numerator / denominator")}</span><strong>{t(checks.decomposition.status === "ready" ? "Registered" : "Not confirmed")}</strong></li>}
      </ul>
    </>}
    <dl className={styles.technical}>
      <div><dt>{t("Field type")}</dt><dd>{t(types[field.kind])}</dd></div>
      <div><dt>{t("Field reference")}</dt><dd><code>{field.ref}</code></dd></div>
      {!!field.ratio_parts?.length && <div><dt>{t("Numerator / denominator")}</dt><dd>{field.ratio_parts.map(ref => <code key={ref}>{ref}</code>)}</dd></div>}
      {field.entity && <div><dt>{t("Analysis unit reference")}</dt><dd><code>{field.entity}</code></dd></div>}
    </dl>
    {field.kind === "measure" && <Link className={styles.primaryButton} href={`/recipes/new?method=analysis.metric_lookup&metric=${encodeURIComponent(field.ref)}`}>{t("Create Recipe")} <ArrowRight size={16} /></Link>}
  </>;
}
