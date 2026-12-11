"use client";

import type { ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import styles from "./disclosure.module.css";

export function Disclosure({ summary, meta, variant = "box", defaultOpen, className, children }: {
  summary: ReactNode;
  meta?: ReactNode;
  variant?: "box" | "row" | "plain";
  defaultOpen?: boolean;
  className?: string;
  children: ReactNode;
}) {
  return <details className={[styles.root, styles[variant], className].filter(Boolean).join(" ")} open={defaultOpen}>
    <summary>
      <ChevronRight size={15} className={styles.chevron} aria-hidden="true" />
      <span className={styles.label}>{summary}</span>
      {meta != null && <span className={styles.meta}>{meta}</span>}
    </summary>
    <div className={styles.panel}>{children}</div>
  </details>;
}
