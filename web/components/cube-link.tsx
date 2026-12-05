"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { useT } from "@/lib/i18n";
import { useApi } from "@/lib/hooks";
import type { SourceConfig } from "@/lib/api";

export function cubeCatalogHref(ref?: string | null): string | null {
  if (!ref || !/^cube:\/\/[^/?#]+\/[^/?#]+\/[^/?#]+$/.test(ref)) return null;
  return `/catalog?ref=${encodeURIComponent(ref)}`;
}

/** The exact member remains in Decision Layer's caller-scoped catalog. */
export function CubeLink({ semanticRef, className, children }: { semanticRef?: string | null; className?: string; children?: ReactNode }) {
  const t = useT();
  const href = cubeCatalogHref(semanticRef);
  if (!href) return null;
  return <Link className={className} href={href} prefetch={false}
    title={children ? t("View in Cube catalog") : undefined}>{children ?? t("View in Cube catalog")}</Link>;
}

/** Studio opens the configured model screen and handles its own login. */
export function CubeStudioLink({ className }: { className?: string }) {
  const t = useT();
  const { data: source } = useApi<SourceConfig>("/sources/current");
  const url = source?.cube_studio_url;
  if (!url) return null;
  try {
    const target = new URL(url);
    if (target.protocol !== "https:" || target.username || target.password || target.search || target.hash.includes("?")) return null;
  } catch {
    return null;
  }
  return <a className={className} href={url} target="_blank" rel="noopener noreferrer">{t("Open Cube Studio")}</a>;
}
