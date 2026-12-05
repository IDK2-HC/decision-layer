"use client";

import { useId, useRef, useState } from "react";
import { LoaderCircle, Share2, Trash2 } from "lucide-react";
import { ActionMenu } from "@/components/action-menu";
import { api, type Run } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { runTitleText } from "./run-title";
import s from "./run-delete.module.css";

export function RunActions({ run, onDeleted, onShare }: { run: Run; onDeleted: () => void; onShare?: () => void }) {
  const t = useT();
  const dialog = useRef<HTMLDialogElement>(null);
  const id = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const label = runTitleText(run) || run.recipe_snapshot?.title || t("this run");

  function close() {
    if (!busy) dialog.current?.close();
  }

  async function remove() {
    setBusy(true);
    setError("");
    try {
      await api(`/runs/${encodeURIComponent(run.id)}`, { method: "DELETE" });
      dialog.current?.close();
      onDeleted();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("Could not delete the run."));
    } finally {
      setBusy(false);
    }
  }

  return <>
    <ActionMenu label={t("Run actions")}>{closeMenu => <>
      {onShare && <button type="button" onClick={() => { closeMenu(); onShare(); }}><Share2 size={16} />{t("Sharing settings")}</button>}
      <button type="button" className={s.delete} title={t(run.running ? "You can delete it when the analysis finishes" : "Delete run")}
        disabled={!!run.running} onClick={() => { closeMenu(); setError(""); dialog.current?.showModal(); }}>
        <Trash2 size={16} />{t("Delete record")}
      </button>
    </>}</ActionMenu>
    <dialog ref={dialog} className={s.dialog} aria-labelledby={id} aria-describedby={`${id}-description`}
      onCancel={event => { if (busy) event.preventDefault(); }}>
      <h2 id={id}>{t("Delete this run?")}</h2>
      <p className={s.name}>{label}</p>
      <p id={`${id}-description`}>{t("Results, queries and checks will be deleted. Recipes are kept.")}</p>
      {error && <p className={s.error} role="alert">{error}</p>}
      <div className={s.actions}><button type="button" disabled={busy} onClick={close} autoFocus>{t("Cancel")}</button>
        <button type="button" className={s.danger} disabled={busy} onClick={remove}>{busy ? <LoaderCircle size={16} /> : <Trash2 size={16} />}{t(busy ? "Deleting…" : "Delete record")}</button></div>
    </dialog>
  </>;
}
