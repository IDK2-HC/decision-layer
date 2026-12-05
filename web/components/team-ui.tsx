"use client";
import { useState } from "react";
import { InspectorDialog } from "@/components/inspector-dialog";
import { useT } from "@/lib/i18n";
import s from "@/app/access/access.module.css";

export interface AuditEntry { at: string; actor: string; actor_name?: string; actor_groups?: string[]; action?: string; reason?: string; after?: { revision?: number } }
export function Pagination({ page, hasNext, busy, onChange }: { page: number; hasNext: boolean; busy: boolean; onChange: (page: number) => void }) {
  const t = useT();
  if (page === 1 && !hasNext) return null;
  return <div className={s.paging}><button className={s.secondary} disabled={busy || page === 1} onClick={() => onChange(page - 1)}>{t("Previous")}</button><span>{page}</span><button className={s.secondary} disabled={busy || !hasNext} onClick={() => onChange(page + 1)}>{t("Next")}</button></div>;
}
export function AuditList({ entries }: { entries: AuditEntry[] }) {
  const t = useT();
  const [inspecting, setInspecting] = useState(false);
  const actions: Record<string, string> = { save_draft: "Draft saved", submit_review: "Submitted for review", submit_proposal: "Submitted for review", approve_improvement: "Approved", link_proposal: "Submitted for review", applied: "Applied", publish: "Published", submit: "Submitted for review", approved: "Approved", rejected: "Rejected", retired: "Retired" };
  if (!entries.length) return <p className={s.muted}>{t("No changes yet.")}</p>;
  return <>
    <ul className={s.audit}>{entries.map((entry, i) => <li key={`${entry.at}-${i}`}>
      <div className={s.auditTop}><strong>{entry.action ? t(actions[entry.action] || entry.action) : t("Permissions updated")}</strong><time dateTime={entry.at}>{new Date(entry.at).toLocaleString()}</time></div>
      {entry.actor_name && <p>{entry.actor_name}</p>}{entry.reason && <p>{entry.reason}</p>}
    </li>)}</ul>
    <div className={s.footer}><button className={s.textButton} aria-haspopup="dialog" onClick={() => setInspecting(true)}>{t("Record details")}</button></div>
    <InspectorDialog title={t("Record details")} open={inspecting} onClose={() => setInspecting(false)}><pre tabIndex={0}>{JSON.stringify(entries, null, 2)}</pre></InspectorDialog>
  </>;
}
