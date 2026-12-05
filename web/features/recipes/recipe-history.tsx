"use client";
import Link from "next/link";
import { useApi } from "@/lib/hooks";
import { useT } from "@/lib/i18n";
import s from "./recipe-history.module.css";

type Entry = { action: string; version: string; at: string; note?: string | null; actor_name?: string | null; source_run?: string | null };

/** Why each version changed: the team's reasoning stays next to the procedure. */
export function RecipeHistory({ name }: { name: string }) {
  const t = useT();
  const { data } = useApi<Entry[]>(`/recipes/${encodeURIComponent(name)}/history`);
  if (!data?.length) return <p>{t("No version history recorded.")}</p>;
  return <section className={s.history} aria-label={t("Change history")}>
    <ol>{data.map(entry => <li key={entry.at + entry.version}>
      <div className={s.meta}><Link href={`/recipes/${encodeURIComponent(name)}?version=${encodeURIComponent(entry.version)}`}>v{entry.version}</Link><time dateTime={entry.at}>{new Date(entry.at).toLocaleDateString()}</time>
        {entry.actor_name && <span>{entry.actor_name}</span>}
        {entry.action !== "publish" && <span>{t(entry.action === "archive" ? "Archived" : "Restored")}</span>}</div>
      {entry.note && <p>{entry.note}</p>}
      {entry.source_run && <Link href={`/runs/${entry.source_run}`}>{t("From Run review")}</Link>}
    </li>)}</ol>
  </section>;
}
