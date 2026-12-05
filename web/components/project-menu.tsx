"use client";
import { useT } from "@/lib/i18n";

import Link from "next/link";
import { FolderOpen } from "lucide-react";
import { useApi } from "@/lib/hooks";

/** Console context belongs in navigation, not in every page's content. */
export function ProjectMenu() {
  const t = useT();
  const { data } = useApi<{ name: string; path: string }>("/project");
  if (!data?.name) return null;
  return <Link className="app-project" href="/sources" aria-label={t("Project {name}", { name: data.name })} title={data.path || data.name}>
    <FolderOpen size={15} aria-hidden="true" /><span>{data.name}</span>
  </Link>;
}
