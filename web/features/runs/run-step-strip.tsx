import { AlertTriangle, ArrowRight, CalendarDays, CheckCircle2, CircleX, Clock, Flag, SkipForward } from "lucide-react";
import type { GraphNode } from "@/components/flow-graph";
import { useT } from "@/lib/i18n";
import styles from "./run-step-strip.module.css";

const icons = { success: CheckCircle2, failed: CircleX, refused: AlertTriangle, needs_input: AlertTriangle, waiting: Clock, skipped: SkipForward };

export function RunStepStrip({ nodes, selected, onSelect }: {
  nodes: GraphNode[]; selected: string; onSelect: (id: string) => void;
}) {
  const t = useT();
  return <ol aria-label={t("Run steps")} className={styles.strip}>{nodes.map((node, index) => {
    const Icon = node.kind === "input" ? CalendarDays : node.kind === "result" ? Flag : icons[node.status ?? "waiting"];
    return <li key={node.id}>
      {index > 0 && <ArrowRight size={16} className={styles.arrow} aria-hidden="true" />}
      {node.kind === "step" ? <button type="button" data-status={node.status} aria-current={selected === node.id ? "step" : undefined}
        aria-label={node.ariaLabel} disabled={node.selectable === false} onClick={() => onSelect(node.id)}>
        <Icon size={19} aria-hidden="true" /><span><small>{node.eyebrow}</small><strong>{node.title}</strong></span>{node.meta && <small>{node.meta}</small>}
      </button> : node.kind === "result" ? <button type="button" className={styles.pill} onClick={() => onSelect(node.id)}>
        <Icon size={15} aria-hidden="true" />{node.title} {node.meta}</button>
      : <span className={styles.pill}><Icon size={15} aria-hidden="true" />{node.title} {node.meta}</span>}
    </li>;
  })}</ol>;
}
