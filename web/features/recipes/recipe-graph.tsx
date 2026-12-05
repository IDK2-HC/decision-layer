"use client";

import type { ReactNode } from "react";
import styles from "@/components/analysis-canvas.module.css";
import type { MethodManifest, PlanStep, Recipe, ResultHandoffPreview } from "@/lib/api";
import { useT } from "@/lib/i18n";


import { InvestigationMap } from "./investigation-map";
import { RecipeCanvas } from "./recipe-canvas";
import { recipeFlow } from "./recipe-flow";
export { recipeSteps } from "./recipe-flow";


export function RecipeGraph({ recipe, projectedHandoffs, steps, methods, titleFor, selected, onSelect, actions, editing, onChange, onAdd, addBlocked }: {
  recipe: Recipe;
  projectedHandoffs?: ResultHandoffPreview[];
  steps: PlanStep[];
  methods: MethodManifest[] | null | undefined;
  titleFor: (ref: string) => string;
  selected: number;
  onSelect: (index: number, field?: string) => void;
  editing?: boolean;
  actions?: ReactNode;
  /** Editable canvas: connecting steps writes the link into the Recipe. */
  onChange?: (recipe: Recipe) => void;
  onAdd?: () => void;
  /** Why tools cannot be added yet (no team chosen, no tools in it). */
  addBlocked?: string;
}) {
  const t = useT();
  if (recipe.mode === "pipeline") {
    return <RecipeCanvas recipe={recipe} projectedHandoffs={projectedHandoffs} steps={steps} methods={methods}
      titleFor={titleFor} selected={selected} onSelect={onSelect} onChange={onChange} onAdd={onAdd} addBlocked={addBlocked} />;
  }
  const byName = new Map(methods?.map(method => [method.name, method]));
  const pure = steps.length > 0 && steps.every(step => byName.get(step.method)?.source_free);
  const metric = recipe.semantic_scope.primary_metric ? titleFor(recipe.semantic_scope.primary_metric) : pure ? t("Procedure inputs") : t("Choose a metric");
  const flow = recipeFlow(recipe, steps, methods ?? [], t, metric, editing);
  const toolbar = <>
    <button type="button" className={styles.recipeScope} aria-pressed={selected === -1}
      aria-label={t("Analysis subject · {metric}", { metric })} onClick={() => onSelect(-1)}>{t("Primary metric")} <strong>{metric}</strong></button>
    {actions}
  </>;
  return <section className={styles.recipeGraph} aria-label={t("Recipe graph")}>
    <InvestigationMap {...flow} selected={selected} onSelect={onSelect} toolbar={toolbar} />
  </section>;
}
