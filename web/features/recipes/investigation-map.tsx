"use client";

import { useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ArrowDownToLine, FileText } from "lucide-react";
import { useT } from "@/lib/i18n";
import s from "./investigation-map.module.css";

import { OUTCOME, type FlowNode, type FlowEdge } from "./recipe-flow";
export { OUTCOME } from "./recipe-flow";

// Lay out consumers below their inputs. Methods feeding the same outcome share a row.
function layers(nodes: FlowNode[], edges: FlowEdge[]) {
  const depth = new Map<number, number>();
  const hasOutcome = nodes.some(node => node.index === OUTCOME);
  function visit(index: number, path: Set<number>): number {
    if (depth.has(index)) return depth.get(index)!;
    if (path.has(index)) return 0;
    const next = edges.filter(edge => edge.from === index);
    const terminalRank = hasOutcome && index !== OUTCOME ? 1 : 0;
    const distance = next.length ? 1 + Math.max(...next.map(edge => visit(edge.to, new Set([...path, index])))) : terminalRank;
    depth.set(index, distance);
    return distance;
  }
  const rows = new Map<number, FlowNode[]>();
  for (const node of nodes) {
    const rank = visit(node.index, new Set());
    const row = rows.get(rank) ?? [];
    row.push(node);
    rows.set(rank, row);
  }
  return [...rows].sort(([a], [b]) => b - a).map(([, row]) => row);
}

function Chips({ text }: { text: string }) {
  return <span className={s.chips}>{text.split(" · ").filter(Boolean).map(part => <span key={part} className={s.chip}>{part}</span>)}</span>;
}

export function InvestigationMap({ nodes, edges, selected, onSelect, toolbar, compactPath = false }: {
  nodes: FlowNode[]; edges: FlowEdge[]; selected: number; toolbar?: ReactNode; compactPath?: boolean;
  onSelect: (index: number, field?: string) => void;
}) {
  const t = useT();
  const root = useRef<HTMLDivElement>(null);
  const marker = useId().replace(/:/g, "");
  const [paths, setPaths] = useState<string[]>([]);
  const rows = layers(nodes, edges.filter(edge => !edge.extra));
  const topology = JSON.stringify([nodes, edges]);
  useLayoutEffect(() => {
    const graph = root.current;
    if (!graph) return;
    function measure() {
      if (!graph) return;
      const bounds = graph.getBoundingClientRect();
      const horizontal = getComputedStyle(graph).gridAutoFlow === "column";
      const positions = new Map(Array.from(graph.querySelectorAll<HTMLElement>("[data-flow-index]"),
        element => [Number(element.dataset.flowIndex), element.getBoundingClientRect()] as const));
      const next = edges.map((edge, i) => {
        const a = positions.get(edge.from), b = positions.get(edge.to);
        if (!a || !b) return "";
        const incoming = edges.filter(item => item.to === edge.to);
        if (horizontal) {
          const x = a.right - bounds.left, y = (a.top + a.bottom) / 2 - bounds.top;
          const endX = b.left - bounds.left, endY = (b.top + b.bottom) / 2 - bounds.top;
          if ([...positions.values()].some(box => box.left >= a.right && box.right <= b.left)) {
            const start = (a.left + a.right) / 2 - bounds.left, end = (b.left + b.right) / 2 - bounds.left;
            return `M ${start} ${a.bottom-bounds.top} V ${bounds.height-10} H ${end} V ${b.bottom-bounds.top}`;
          }
          const bend = Math.max(24, (endX - x) / 2);
          return `M ${x} ${y} C ${x + bend} ${y}, ${endX - bend} ${endY}, ${endX} ${endY}`;
        }
        const x = (a.left + a.right) / 2 - bounds.left, y = a.bottom - bounds.top;
        const endX = b.left - bounds.left + b.width * (incoming.indexOf(edge) + 1) / (incoming.length + 1);
        const endY = b.top - bounds.top;
        // Leave room beside wrapped/intervening cards for longer connections.
        const crosses = [...positions.values()].some(box => box.top >= a.bottom && box.bottom <= b.top && box.height > 0);
        if (crosses) {
          const obstacles=[...positions.values()].filter(box=>box.top>=a.bottom && box.bottom<=b.top);
          const rail=Math.max(5, Math.min(a.left,b.left,...obstacles.map(box=>box.left))-bounds.left-16-(i%4)*4);
          return `M ${x} ${y} v 8 Q ${x} ${y + 16} ${x - 8 * Math.sign(x - rail)} ${y + 16} H ${rail + 8} Q ${rail} ${y + 16} ${rail} ${y + 24} V ${endY - 24} Q ${rail} ${endY - 16} ${rail + 8} ${endY - 16} H ${endX - 8 * Math.sign(endX - rail)} Q ${endX} ${endY - 16} ${endX} ${endY - 8} V ${endY}`;
        }
        const bend = Math.max(18, (endY - y) / 2);
        return `M ${x} ${y} C ${x} ${y + bend}, ${endX} ${endY - bend}, ${endX} ${endY}`;
      });
      setPaths(old => old.length === next.length && old.every((d, i) => d === next[i]) ? old : next);
    }
    const observer = new ResizeObserver(measure);
    observer.observe(graph);
    graph.querySelectorAll("[data-flow-index]").forEach(el => observer.observe(el));
    measure();
    return () => observer.disconnect();
  }, [topology]);
  return <div className={s.map} data-run-map={compactPath || undefined}>
    {toolbar && <div className={s.toolbar}>{toolbar}</div>}
    <div ref={root} className={s.graph} data-inline={compactPath && rows.length > 1 && rows.length <= 3 && rows.every(row => row.length === 1) || undefined} role="group" aria-label={t("Analysis flow diagram")}>
      <svg className={s.wires} aria-hidden="true"><defs>
        {["input","order","outcome","unused"].map(kind => <marker key={kind} id={marker+kind} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto"><path data-ink={kind} d="M0 0 L8 4 L0 8 Z"/></marker>)}
      </defs>{edges.map((edge, i) => paths[i] && <g key={JSON.stringify([edge.from, edge.to, edge.kind, edge.field, i])}>
        <path d={paths[i]} data-wire={edge.kind} data-inactive={edge.inactive || undefined} data-from={edge.from} data-to={edge.to} markerEnd={`url(#${marker+(edge.inactive ? "unused" : edge.kind)})`}/>
        <path d={paths[i]} className={s.hit} onClick={edge.inactive ? undefined : () => onSelect(edge.to, edge.field)}><title>{edge.label}</title></path>
      </g>)}</svg>
      {rows.map(row => <div className={s.row} key={row.map(n => n.index).join("-")}>
        {row.map(node => {
          const inputs = edges.filter(edge => edge.to === node.index && edge.kind === "input");
          const outcome = node.index === OUTCOME;
          return <div key={node.index} data-flow-index={node.index} data-inactive={node.inactive || undefined} data-outcome={outcome || undefined} data-current={selected === node.index || undefined} className={s.card}>
            <button type="button" className={s.name} disabled={node.disabled} aria-label={node.ariaLabel} data-workflow-step={node.workflowId ?? (outcome ? "outcome" : `step:${node.index}`)}
              aria-current={selected === node.index ? "step" : undefined} onClick={() => onSelect(node.index)}>
              {node.kind && <small>{outcome ? <FileText size={13}/> : <span className={s.dot} data-status={node.status} aria-hidden="true"/>}{node.kind}</small>}<strong>{node.title}</strong>
              {node.inputText && <span className={s.port} data-kind="input"><b>{t("Input")}</b><Chips text={node.inputText}/></span>}
              {node.outputText && <span className={s.port} data-kind="output"><b>{t("Output")}</b><Chips text={node.outputText}/></span>}
              {node.use && !node.inputText && !node.outputText && <span>{node.use}</span>}
            </button>
            {!node.inputText && inputs.map(edge => <button type="button" className={s.input} disabled={edge.inactive || node.disabled} key={edge.from+":"+(edge.field ?? "")+":"+edge.label}
              aria-label={`${nodes.find(n => n.index === edge.from)?.title} → ${edge.label} → ${node.title}`}
              onClick={() => onSelect(node.index, edge.field)}><ArrowDownToLine size={13}/>{edge.label}</button>)}
          </div>;
        })}
      </div>)}
    </div>
  </div>;
}
