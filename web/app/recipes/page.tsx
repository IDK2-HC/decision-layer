"use client";
import { RequestError } from "@/components/request-error";
import { LoadingState } from "@/components/loading-indicator";

import { useState } from "react";
import Link from "next/link";
import { ArrowRight, BookOpen, Plus, Search, X } from "lucide-react";

import type { Recipe, SourceConfig } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useT } from "@/lib/i18n";
import { RecipeDelete } from "@/features/recipes/recipe-delete";
import { recipeSummary, recipeTitle } from "@/lib/recipe-title";
import styles from "../library.module.css";

export default function RecipesPage() {
  const { data, error, loading, reload } = useApi<Recipe[]>("/recipes");
  const [deleted, setDeleted] = useState("");
  const onDeleted = (recipe: Recipe) => { setDeleted(t("{name} archived", { name: recipeTitle(recipe) })); reload(); };
  const [search, setSearch] = useState("");
  const t = useT();
  const { data: source } = useApi<SourceConfig>("/sources/current");
  const { data: spaces } = useApi<{ id: string; name: string }[]>(source?.deployment_mode === "shared" ? "/spaces" : null);
  const term = search.trim().toLowerCase();
  const rows = (data ?? []).filter(recipe =>
    [recipeTitle(recipe), recipe.name, recipe.description, recipe.semantic_scope.primary_metric, ...recipe.routing.use_for]
      .filter(Boolean).join(" ").toLowerCase().includes(term));
  return <div className={styles.page}>
    <div className={styles.libraryHeader}>
      <h1>{t("Recipes")}</h1>
      <Link className={styles.createLink} href="/recipes/new"><Plus size={16} />{t("New analysis procedure")}</Link>
    </div>
    {deleted && <p role="status">{deleted}</p>}
    {error && <RequestError title={t("Could not load the analysis procedures")} error={error} retry={reload} />}
    {error && !data ? null : data && !data.length && !loading ? <section className={styles.empty}>
      <BookOpen size={24} /><h2>{t("No analysis procedures yet")}</h2>
      <p>{t(source?.deployment_mode === "shared" ? "Analyze in your AI client, then save a procedure you want to reuse." : "Connect a semantic layer and choose a metric to start.")}</p>
      <div className={styles.emptyActions}><Link href="/catalog">{t("Explore metrics")} <ArrowRight size={15} /></Link>{source?.deployment_mode === "shared" && <Link href="/sources">{t("Connect AI")} <ArrowRight size={15} /></Link>}</div>
    </section> : <section className={styles.libraryList} aria-label={t("Recipes")}>
      <div className={styles.libraryToolbar}>
        <label className={styles.librarySearch}><Search size={17} /><input aria-label={t("Search analyses")} value={search} onChange={(event) => setSearch(event.target.value)} placeholder={t("Search by title or description")} />
          {search && <button type="button" onClick={() => setSearch("")} aria-label={t("Clear search")} title={t("Clear search")}><X size={15} /></button>}
        </label>
        <span className={styles.libraryCount}>{data ? t("{count} results", { count: rows.length }) : t("Loading…")}</span>
      </div>
      <div className={`${styles.libraryColumns} ${styles.recipeRow}`} aria-hidden="true"><span>{t("Analysis procedure")}</span><span>{t("Team")}</span><span /></div>
      {loading && !data ? <LoadingState label={t("Loading analyses")} /> : rows.map(recipe => <div key={recipe.name} className={styles.libraryItem}><Link className={`${styles.libraryRow} ${styles.recipeRow}`} href={`/recipes/${encodeURIComponent(recipe.name)}`}>
        <span className={styles.libraryName}><strong>{recipeTitle(recipe)}</strong>{recipeSummary(recipe) && <small className={styles.recipeSummary} title={recipe.description}>{recipeSummary(recipe)}</small>}<small>v{recipe.version}</small></span>
        <span className={styles.libraryMetric}>{recipe.space ? spaces?.find(space => space.id === recipe.space)?.name ?? "" : t("Organization-wide Recipes")}</span>
        <ArrowRight size={17} className={styles.libraryArrow} />
      </Link><RecipeDelete recipe={recipe} onDeleted={() => onDeleted(recipe)} /></div>)}
      {!loading && !error && rows.length === 0 && <div className={styles.libraryNoResults}><strong>{t("No matching analyses")}</strong><button type="button" className="ghost" onClick={() => setSearch("")}>{t("Clear search")}</button></div>}
    </section>}

  </div>;
}
