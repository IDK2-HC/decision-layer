"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, Gauge } from "lucide-react";
import { api, type MethodManifest, type Recipe } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { estimatedQueries, pinnedSteps } from "./recipe-facts";
import s from "./recipe-notes.module.css";

export function RecipeNotes({ recipe, methods, onFollowLatest }: {
  recipe: Recipe; methods: MethodManifest[];
  /** Editor only: drop a step's pin so it follows the installed tool. */
  onFollowLatest?: (index: number) => void;
}) {
  const t = useT();
  const pinned = pinnedSteps(recipe, methods);
  // A pinned version other than the installed one runs only if that version is still installed.
  const [checked, setChecked] = useState<{ key: string; missing: Set<string>; manifests: MethodManifest[] }>();
  const pinKey = pinned.map(({ step }) => `${step.method}@${step.method_version}`).join(",");
  useEffect(() => {
    let live = true;
    Promise.all(pinned.map(({ step }) => api<MethodManifest>(`/methods/${encodeURIComponent(step.method)}?version=${encodeURIComponent(step.method_version!)}`)
      .catch(() => `${step.method}@${step.method_version}`)))
      .then(found => live && setChecked({
        key: pinKey,
        missing: new Set(found.filter((item): item is string => typeof item === "string")),
        manifests: found.filter((item): item is MethodManifest => typeof item !== "string"),
      }));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pinKey]);
  if (recipe.mode !== "pipeline" || !recipe.steps.length) return null;
  const versions = checked?.key === pinKey ? checked : undefined;
  const estimate = onFollowLatest ? estimatedQueries(recipe, [...(versions?.manifests ?? []), ...methods]) : 0;
  const overBudget = estimate > recipe.limits.max_queries;
  if (!pinned.length && !overBudget) return null;
  const label = (index: number) => methods.find(item => item.name === recipe.steps[index].method)?.label || recipe.steps[index].method;

  return <section className={s.notes} aria-label={t("Recipe execution notices")}>
    {overBudget && <p data-warn><Gauge size={14} aria-hidden="true" /><span>{t("Estimated {queries} queries · Recipe limit of {limit} per Run", { queries: estimate, limit: recipe.limits.max_queries })}</span></p>}
    {pinned.map(({ step, index, latest }) => {
      const gone = versions?.missing.has(`${step.method}@${step.method_version}`);
      return <p key={index} data-warn={gone || undefined}><AlertTriangle size={14} aria-hidden="true" /><span>
        {t(gone ? "Step {number} ({tool}) is fixed to v{pinned}, which is no longer installed: this step fails when it runs." : "Step {number} ({tool}) is fixed to v{pinned}; the installed tool is v{latest}.",
          { number: index + 1, tool: label(index), pinned: step.method_version!, latest: latest!.version })}
        {onFollowLatest && <button type="button" onClick={() => onFollowLatest(index)}>{t("Follow the latest tool")}</button>}</span></p>;
    })}
  </section>;
}
