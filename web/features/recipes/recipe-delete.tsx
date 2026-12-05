"use client";

import { useEffect, useId, useRef, useState } from "react";
import { ActionMenu } from "@/components/action-menu";
import { recipeTitle } from "@/lib/recipe-title";
import { LoaderCircle, Trash2 } from "lucide-react";
import { api, type Recipe } from "@/lib/api";
import { useT } from "@/lib/i18n";
import s from "./recipe-delete.module.css";

export function RecipeDelete({ recipe, onDeleted }: { recipe: Recipe; onDeleted: () => void }) {
  const t = useT();
  const dialog = useRef<HTMLDialogElement>(null);
  const id = useId();
  const [open, setOpen] = useState(false);
  const [latest, setLatest] = useState<Recipe | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!open) return;
    dialog.current?.showModal();
    let active = true;
    setLatest(null); setError("");
    api<Recipe>(`/recipes/${encodeURIComponent(recipe.name)}`)
      .then(value => { if (active) setLatest(value); })
      .catch(cause => { if (active) setError(cause instanceof Error ? cause.message : t("Could not load the Recipe.")); });
    return () => { active = false; };
  }, [open, recipe.name, retry, t]);
  function close() { if (!busy) { dialog.current?.close(); setOpen(false); } }
  async function remove() {
    if (!latest) return;
    setBusy(true); setError("");
    try {
      const query = new URLSearchParams({ base_version: latest.version });
      await api(`/recipes/${encodeURIComponent(recipe.name)}?${query}`, { method: "DELETE" });
      dialog.current?.close(); setOpen(false); onDeleted();
    } catch (cause) { setError(t("{error} Check the list again before retrying.", { error: cause instanceof Error ? cause.message : t("Could not archive the Recipe.") })); }
    finally { setBusy(false); }
  }
  return <>
    <ActionMenu label={t("Recipe actions: {name}", { name: recipeTitle(recipe) })}>{closeMenu =>
      <button type="button" onClick={() => { closeMenu(); setOpen(true); }}><Trash2 size={16} />{t("Archive Recipe")}</button>
    }</ActionMenu>
    <dialog ref={dialog} className={s.dialog} aria-labelledby={id} aria-describedby={`${id}-description`} onCancel={event => { event.preventDefault(); close(); }} onClose={() => setOpen(false)}>
      <h2 id={id}>{t("Archive this Recipe?")}</h2>
      <p className={s.name}>{recipeTitle(recipe)}</p>
      <p id={`${id}-description`}>{t("Hide from lists and new runs. Saved versions and Runs are kept.")}</p>
      {!latest && !error && <p role="status">{t("Checking the latest version…")}</p>}
      {error && <p role="alert" className={s.error}>{error}</p>}
      <div className={s.actions}><button type="button" disabled={busy} onClick={close} autoFocus>{t("Cancel")}</button>
        {error && <button type="button" disabled={busy} onClick={() => setRetry(value => value + 1)}>{t("Reload")}</button>}
        <button type="button" className={s.danger} disabled={!latest || busy} onClick={remove}>{busy ? <LoaderCircle size={16} /> : <Trash2 size={16} />}{busy ? t("Archiving…") : t("Archive Recipe")}</button></div>
    </dialog>
  </>;
}
