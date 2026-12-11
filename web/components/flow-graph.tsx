"use client";

// The shared Recipe and Run view keeps the camera separate from the dependency layout.

import { createContext, useCallback, useContext, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { BaseEdge, EdgeLabelRenderer, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, applyNodeChanges, getBezierPath, getViewportForBounds, useNodesInitialized, useReactFlow, useStore,
  type Connection, type Edge, type EdgeProps, type Node, type NodeChange, type NodeProps, type Rect } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { AlertTriangle, CalendarDays, CheckCircle2, CircleDashed, Clock3, Code2, Filter, Flag, HelpCircle, Link2Off, Maximize2, Minus, Plus, RotateCcw, Scan, Sparkles, XCircle } from "lucide-react";
import { useT } from "@/lib/i18n";
import { InspectorDialog } from "./inspector-dialog";
import s from "./flow-graph.module.css";

export type GraphStatus = "success" | "failed" | "refused" | "waiting" | "needs_input" | "skipped";
export type GraphNode = {
  id: string; kind: "input" | "step" | "result"; title: string;
  eyebrow?: string; meta?: string; icon?: "python" | "ai" | "calendar" | "flag" | "missing";
  status?: GraphStatus; badge?: string; canReceive?: boolean; canSend?: boolean; ariaLabel?: string; selectable?: boolean;
  /** One short line under the card: what the step hands on (ADR-168). */
  foot?: string;
};
export type GraphEdge = { id: string; from: string; to: string; kind: "input" | "narrow" | "data" | "result" | "ai" | "context" | "pending";
  label?: string; title?: string; canDisconnect?: boolean };
/** Shown on a card while a line is dragged from another one: whether the card can take it. */
export type ConnectHint = { kind: "narrow" | "ai" | "context"; text: string };

// The card a line is being dragged from, and how each other card would take it.
const Dragging = createContext<{ from: string | null; hint?: (from: string, to: string) => ConnectHint | null }>({ from: null });

const ICONS = { python: Code2, ai: Sparkles, calendar: CalendarDays, flag: Flag, missing: AlertTriangle };
const STATUS = { success: CheckCircle2, failed: XCircle, refused: AlertTriangle, waiting: Clock3, needs_input: HelpCircle, skipped: CircleDashed };
const STEP_H = 104, PILL_H = 46, GAP_Y = 56, GAP_X = 18, PAD = 20, MIN_W = 168, MAX_W = 248;
const MIN_ZOOM = 0.12;
const EDGE_LABEL_WIDTH = 164;

type Data = GraphNode & { width: number; editable: boolean; dim: boolean; active: boolean };

function StepCard({ id, data }: NodeProps<Node<Data>>) {
  const Icon = ICONS[data.icon ?? "python"];
  const dragging = useContext(Dragging);
  const hint = dragging.from && dragging.from !== id && dragging.hint ? dragging.hint(dragging.from, id) : null;
  const Status = data.status ? STATUS[data.status] : null;
  return <div className={s.step} style={{ width: data.width }} data-status={data.status} data-icon={data.icon}
    data-selected={data.active || undefined} data-dim={data.dim || undefined} title={data.title}>
    <Handle type="target" position={Position.Top} className={s.handle} data-side="target" data-live={(data.editable && data.canReceive) || undefined} isConnectable={data.editable && !!data.canReceive} />
    <span className={s.icon} aria-hidden="true"><Icon size={16} /></span>
    <span className={s.text}>
      {data.eyebrow && <span className={s.eyebrow}>{data.eyebrow}</span>}
      <strong>{data.title}</strong>
      {data.meta && <span className={s.meta}>{data.meta}</span>}
      {data.foot && <span className={s.foot}>{data.foot}</span>}
    </span>
    {hint && <span className={s.hint} data-kind={hint.kind}>{hint.text}</span>}
    {Status && <span className={s.status} data-status={data.status} aria-hidden="true"><Status size={16} /></span>}
    {data.badge && <span className={s.badge}>{data.badge}</span>}
    <Handle type="source" position={Position.Bottom} className={s.handle} data-live={(data.editable && data.canSend) || undefined} isConnectable={data.editable && !!data.canSend} />
  </div>;
}

function Pill({ data }: NodeProps<Node<Data>>) {
  const Icon = ICONS[data.icon ?? (data.kind === "input" ? "calendar" : "flag")];
  return <div className={s.pill} style={{ width: data.width }} data-kind={data.kind} data-status={data.status}
    data-selected={data.active || undefined} data-dim={data.dim || undefined} title={data.meta ? `${data.title} · ${data.meta}` : data.title}>
    {data.kind === "result" && <Handle type="target" position={Position.Top} className={s.handle} isConnectable={false} />}
    <Icon size={15} aria-hidden="true" />
    <strong>{data.title}</strong>{data.meta && <span>{data.meta}</span>}
    {data.kind === "input" && <Handle type="source" position={Position.Bottom} className={s.handle} isConnectable={false} />}
  </div>;
}

type CardBounds = { id: string; left: number; right: number; top: number; bottom: number };
type EdgeData = GraphEdge & {
  onPick?: (id: string) => void; onDisconnect?: (id: string) => void;
  lit: boolean; picked: boolean; selectable: boolean; cards: CardBounds[];
};

/** A curve takes the nearest clear side when another card occupies the direct path. */
function edgePath(sourceX: number, sourceY: number, targetX: number, targetY: number, cards: CardBounds[]) {
  if (targetY - sourceY <= GAP_Y) return null;
  const low = Math.min(sourceX, targetX), high = Math.max(sourceX, targetX);
  const between = cards.filter(card => card.top < targetY - 12 && card.bottom > sourceY + 12);
  if (!between.some(card => card.left - 12 <= high && card.right + 12 >= low)) return null;
  const left = Math.min(low, ...between.map(card => card.left)) - 22;
  const right = Math.max(high, ...between.map(card => card.right)) + 22;
  const rail = sourceX + targetX - 2 * left + 4 < 2 * right - sourceX - targetX ? left : right;
  const topClearance = Math.min(...between.map(card => card.top)) - sourceY;
  const bottomClearance = targetY - Math.max(...between.map(card => card.bottom));
  const departure = Math.max(12, Math.min(44, topClearance - 8));
  const arrival = Math.max(12, Math.min(44, bottomClearance - 8));
  const exit = sourceY + departure, entry = targetY - arrival;
  const rounding = Math.min(28, Math.max(6, (entry - exit) / 4));
  const path = [
    `M ${sourceX},${sourceY}`,
    `C ${sourceX},${sourceY + departure * .72} ${rail},${sourceY + departure * .2} ${rail},${exit}`,
    `L ${rail},${entry - rounding}`,
    `C ${rail},${entry + arrival * .72} ${targetX},${targetY - arrival * .64} ${targetX},${targetY}`,
  ].join(" ");
  const labelSide = rail < low ? "left" : "right";
  return { path, rail, labelSide, x: rail + (labelSide === "left" ? -4 : 4), y: (exit + entry) / 2 };
}

function cardBounds(nodes: Node[]): CardBounds[] {
  return nodes.map(node => ({
    id: node.id, left: node.position.x, right: node.position.x + (node.measured?.width ?? node.initialWidth ?? MAX_W),
    top: node.position.y, bottom: node.position.y + (node.measured?.height ?? node.initialHeight ?? STEP_H),
  }));
}

function drawingBounds(cards: CardBounds[], edges: GraphEdge[]): Rect | null {
  if (!cards.length) return null;
  const byId = new Map(cards.map(card => [card.id, card]));
  let left = Math.min(...cards.map(card => card.left));
  let right = Math.max(...cards.map(card => card.right));
  let top = Math.min(...cards.map(card => card.top));
  let bottom = Math.max(...cards.map(card => card.bottom));
  for (const edge of edges) {
    const from = byId.get(edge.from), to = byId.get(edge.to);
    if (!from || !to) continue;
    const sourceX = (from.left + from.right) / 2, targetX = (to.left + to.right) / 2;
    const around = edgePath(sourceX, from.bottom, targetX, to.top, cards.filter(card => card.id !== edge.from && card.id !== edge.to));
    if (around) {
      left = Math.min(left, around.rail);
      right = Math.max(right, around.rail);
    }
    if (edge.label) {
      const x = around?.x ?? (sourceX + targetX) / 2, y = around?.y ?? (from.bottom + to.top) / 2;
      const leftInset = around?.labelSide === "left" ? EDGE_LABEL_WIDTH : around ? 0 : EDGE_LABEL_WIDTH / 2;
      const rightInset = around?.labelSide === "right" ? EDGE_LABEL_WIDTH : around ? 0 : EDGE_LABEL_WIDTH / 2;
      left = Math.min(left, x - leftInset);
      right = Math.max(right, x + rightInset + (edge.canDisconnect ? 32 : 0));
      top = Math.min(top, y - 14);
      bottom = Math.max(bottom, y + 14);
    }
  }
  const border = 10; // Arrowheads, handles, selected outlines, and turn joins.
  return { x: left - border, y: top - border, width: right - left + 2 * border, height: bottom - top + 2 * border };
}

function LabelledEdge({ id, source, target, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, markerEnd, data }: EdgeProps<Edge<EdgeData>>) {
  const t = useT();
  const selected = !!data?.picked;
  const [curve, labelX, labelY] = getBezierPath({ sourceX, sourceY, sourcePosition, targetX, targetY, targetPosition, curvature: 0.35 });
  const around = edgePath(sourceX, sourceY, targetX, targetY, (data?.cards ?? []).filter(card => card.id !== source && card.id !== target));
  const path = around?.path ?? curve;
  const x = around?.x ?? labelX, y = around?.y ?? labelY;
  const offset = around?.labelSide === "left" ? "-100%" : around ? "0%" : "-50%";
  const kind = data?.kind ?? "input";
  return <>
    <BaseEdge id={id} path={path} markerEnd={markerEnd} interactionWidth={16} className={`${s.edge} ${s[kind]} ${data?.lit || selected ? s.lit : ""}`} />
    {data?.label && <EdgeLabelRenderer>
      <div className={`${s.edgeActions} nodrag nopan`} data-selected={selected || undefined}
        style={{ maxWidth: EDGE_LABEL_WIDTH, transform: `translate(${offset}, -50%) translate(${x}px, ${y}px)` }}>
        <button type="button" className={s.edgeLabel} data-kind={kind} data-lit={data.lit || selected || undefined}
          aria-pressed={data.selectable ? selected : undefined} title={data.title || data.label} onClick={() => data.onPick?.(id)}>
          {(kind === "narrow" || kind === "ai" || kind === "pending") && <Filter size={11} aria-hidden="true" />}{data.label}
        </button>
        {data.onDisconnect && <button type="button" className={s.disconnectEdge} aria-label={t("Disconnect")} title={t("Disconnect")}
          onClick={event => { event.stopPropagation(); data.onDisconnect?.(id); }}>
          <Link2Off size={15} aria-hidden="true" />
        </button>}
      </div>
    </EdgeLabelRenderer>}
  </>;
}

// Own type names: React Flow styles its built-in "input"/"output"/"default" nodes.
const nodeTypes = { flowStep: StepCard, flowInput: Pill, flowResult: Pill };
const TYPE = { step: "flowStep", input: "flowInput", result: "flowResult" } as const;
const edgeTypes = { labelled: LabelledEdge };

/** Keep a Run's camera still when its results or evidence refresh. */
function GraphControls({ bounds, home, onReset, onReady }: { bounds: Rect | null; home: Rect | null; onReset: () => void; onReady: () => void }) {
  const t = useT();
  const initialized = useNodesInitialized();
  const { zoomIn, zoomOut, setViewport, viewportInitialized } = useReactFlow();
  const width = useStore(state => state.width), height = useStore(state => state.height);
  const lastFit = useRef<{ width: number; height: number } | null>(null);
  const fit = useCallback((drawing: Rect | null, duration = 0) => {
    if (!drawing || !width || !height) return;
    const camera = getViewportForBounds(drawing, width, height, MIN_ZOOM, 1, 0.12);
    void setViewport(camera, { duration }).then(onReady);
  }, [setViewport, width, height, onReady]);

  useLayoutEffect(() => {
    if (!initialized || !viewportInitialized || !bounds || !width || !height) return;
    if (lastFit.current?.width === width && lastFit.current.height === height) return;
    lastFit.current = { width, height };
    fit(bounds);
  }, [bounds, fit, height, initialized, viewportInitialized, width]);

  return <div className={s.zoomControls} role="group" aria-label={t("Flow navigation")}>
    <button type="button" title={t("Zoom out")} aria-label={t("Zoom out")} onClick={() => void zoomOut({ duration: 150 })}><Minus size={14} /></button>
    <button type="button" title={t("Zoom in")} aria-label={t("Zoom in")} onClick={() => void zoomIn({ duration: 150 })}><Plus size={14} /></button>
    <button type="button" title={t("Fit all")} aria-label={t("Fit all")} onClick={() => fit(bounds, 180)}><Scan size={14} /></button>
    <button type="button" title={t("Reset layout")} aria-label={t("Reset layout")} onClick={() => { onReset(); fit(home, 180); }}><RotateCcw size={14} /></button>
  </div>;
}

function GraphPane({ bounds, home, onReset, onSelect, full, editing, height, children }: {
  bounds: Rect | null; home: Rect | null; onReset: () => void; onSelect: (id: string) => void; full: boolean; editing: boolean; height?: number; children: ReactNode;
}) {
  const [ready, setReady] = useState(false);
  const reveal = useCallback(() => setReady(true), []);
  return <ReactFlowProvider>
    <div className={s.surface} data-fit={height != null || undefined} style={height == null ? undefined : { height: `clamp(220px, ${height}px, min(570px, 60dvh))` }} data-expanded={full || undefined} data-editing={editing || undefined} data-camera-ready={ready || undefined}
      onKeyDownCapture={event => {
        if (event.key !== "Enter" && event.key !== " ") return;
        const target = event.target as HTMLElement;
        const id = target.matches('.react-flow__node[role="button"]') && target.dataset.id;
        if (!id) return;
        event.preventDefault();
        event.stopPropagation();
        onSelect(id);
      }}>
      {children}
    </div>
    <GraphControls bounds={bounds} home={home} onReset={onReset} onReady={reveal} />
  </ReactFlowProvider>;
}

/** Use the deepest dependency chain as the center lane; supporting steps sit beside it. */
function rows(nodes: GraphNode[], edges: GraphEdge[]) {
  const byId = new Map(nodes.map(node => [node.id, node]));
  const parents = new Map<string, string[]>();
  for (const edge of edges) if (byId.has(edge.from)) parents.set(edge.to, [...(parents.get(edge.to) ?? []), edge.from]);
  const level = new Map<string, number>();
  const visit = (id: string, trail: Set<string>): number => {
    if (level.has(id)) return level.get(id)!;
    if (trail.has(id)) return 0;
    trail.add(id);
    const from = parents.get(id) ?? [];
    const value = from.length ? Math.max(...from.map(source => visit(source, trail))) + 1 : 0;
    level.set(id, value);
    return value;
  };
  nodes.forEach(node => visit(node.id, new Set()));
  const steps = nodes.filter(node => node.kind === "step");
  const main = new Set<string>();
  const deepest = (candidates: string[]) => candidates.reduce<string | undefined>((best, id) =>
    !best || level.get(id)! > level.get(best)! ? id : best, undefined);
  let cursor = deepest(steps.map(node => node.id));
  while (cursor && !main.has(cursor)) {
    main.add(cursor);
    cursor = deepest((parents.get(cursor) ?? []).filter(id => byId.get(id)?.kind === "step"));
  }
  if (main.size < 2) main.clear();
  const maxStep = Math.max(0, ...nodes.filter(node => node.kind !== "result").map(node => level.get(node.id) ?? 0));
  for (const node of nodes) {
    if (node.kind === "result") level.set(node.id, maxStep + 1);
    if (main.size && node.kind === "step" && !main.has(node.id)) {
      const related = edges.filter(edge => edge.from === node.id || edge.to === node.id)
        .map(edge => byId.get(edge.from === node.id ? edge.to : edge.from)?.kind);
      if (related.includes("result") && !related.includes("step")) level.set(node.id, maxStep);
    }
  }
  const grouped: GraphNode[][] = [];
  for (const node of nodes) (grouped[level.get(node.id)!] ??= []).push(node);
  return grouped.filter(Boolean).map(nodes => ({ nodes, center: nodes.find(node => main.has(node.id)) }));
}

export function FlowGraph({ nodes, edges, selected, onSelect, onEdgePick, pickedEdge, onEdgeDisconnect, onConnect, editable, label, footer, onBackground, minHeight = 0, fitContent = false, flush = false, connectHint }: {
  nodes: GraphNode[]; edges: GraphEdge[]; selected?: string | null; onSelect?: (id: string) => void; onBackground?: () => void;
  onEdgePick?: (id: string | null) => void; pickedEdge?: string | null; onConnect?: (from: string, to: string) => void;
  onEdgeDisconnect?: (id: string) => void;
  editable?: boolean; label: string; footer?: ReactNode;
  /** Height the canvas keeps even when the graph is small, so cards have room to be moved. */
  minHeight?: number;
  fitContent?: boolean;
  flush?: boolean;
  /** While a line is dragged, how each other card would take it (ADR-168). */
  connectHint?: (from: string, to: string) => ConnectHint | null;
}) {
  const t = useT();
  const [expanded, setExpanded] = useState(false);
  const expandButton = useRef<HTMLButtonElement>(null);
  const [draggingFrom, setDraggingFrom] = useState<string | null>(null);
  const dragging = useMemo(() => ({ from: draggingFrom, hint: connectHint }), [draggingFrom, connectHint]);
  const frame = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const element = frame.current;
    if (!element) return;
    const measure = () => setWidth(element.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  // Callers rebuild arrays on every render (a Run page refreshes while it runs). React Flow
  // forgets measured node sizes when it receives new node objects, so key layout on content.
  const nodesKey = JSON.stringify(nodes), edgesKey = JSON.stringify(edges);
  const pickRef = useRef(onEdgePick); pickRef.current = onEdgePick;
  const pick = useCallback((id: string | null) => pickRef.current?.(id), []);
  const disconnectRef = useRef(onEdgeDisconnect); disconnectRef.current = onEdgeDisconnect;
  const disconnect = useCallback((id: string) => disconnectRef.current?.(id), []);
  const canDisconnect = editable && !!onEdgeDisconnect;
  const layout = useMemo(() => {
    const grouped = rows(nodes, edges);
    const widest = Math.max(1, ...grouped.map(({ nodes, center }) => center ? 2 * Math.ceil((nodes.length - 1) / 2) + 1 : nodes.length));
    const available = Math.max(0, (width || 720) - 2 * PAD - (widest - 1) * GAP_X);
    const cardWidth = Math.round(Math.min(MAX_W, Math.max(MIN_W, available / widest)));
    const inner = Math.max(width || 720, 2 * PAD + widest * cardWidth + (widest - 1) * GAP_X);
    const placed: Node[] = [];
    let y = PAD;
    for (const { nodes: row, center } of grouped) {
      const heights = row.map(node => node.kind === "step" ? STEP_H : PILL_H);
      const widths = row.map(node => node.kind === "step" ? cardWidth : Math.min(cardWidth + 40, inner - 2 * PAD));
      const total = widths.reduce((sum, value) => sum + value, 0) + (row.length - 1) * GAP_X;
      let x = (inner - total) / 2;
      const top = Math.max(...heights);
      let side = 0;
      row.forEach((node, index) => {
        const lane = node === center ? 0 : (side % 2 ? 1 : -1) * (Math.floor(side++ / 2) + 1);
        const column = center ? inner / 2 + lane * (cardWidth + GAP_X) - widths[index] / 2 : x;
        const focusable = node.kind !== "input" && node.selectable !== false;
        placed.push({ id: node.id, type: TYPE[node.kind], position: { x: column, y: y + (top - heights[index]) / 2 },
          selectable: focusable, focusable, ariaRole: focusable ? "button" : undefined, ariaLabel: node.ariaLabel || node.title,
          initialWidth: widths[index], initialHeight: heights[index],
          data: { ...node, width: widths[index], editable: !!editable, dim: false, active: node.id === selected } satisfies Data });
        x += widths[index] + GAP_X;
      });
      y += top + GAP_Y;
    }
    return { placed, inner, height: y - GAP_Y + PAD };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nodesKey, edgesKey, width, selected, editable]);
  // Preserve each card the user moved. Everything else follows the current measured layout.
  const [flowNodes, setFlowNodes] = useState<Node[]>([]);
  const moved = useRef(new Set<string>());
  useLayoutEffect(() => {
    if (!width) return;
    setFlowNodes(previous => {
      const before = new Map(previous.map(node => [node.id, node]));
      return layout.placed.map(node => {
        const old = before.get(node.id);
        return {
          ...node,
          measured: old?.initialWidth === node.initialWidth ? old?.measured : undefined,
          position: old && moved.current.has(node.id) ? old.position : node.position,
        };
      });
    });
  }, [layout, width]);
  const onNodesChange = useCallback((changes: NodeChange[]) => {
    for (const change of changes) if (change.type === "position" && change.dragging) moved.current.add(change.id);
    // The page owns selection (it also drives the detail panel); ignore React Flow's own select changes.
    const kept = changes.filter(change => change.type !== "select");
    if (kept.length) setFlowNodes(current => applyNodeChanges(kept, current));
  }, []);
  const resetLayout = useCallback(() => {
    moved.current.clear();
    setFlowNodes(current => { const home = new Map(layout.placed.map(node => [node.id, node.position])); return current.map(node => ({ ...node, position: home.get(node.id) ?? node.position })); });
  }, [layout]);

  const cards = useMemo(() => cardBounds(flowNodes), [flowNodes]);
  const bounds = useMemo(() => drawingBounds(cards, edges), [cards, edgesKey]);
  const home = useMemo(() => drawingBounds(cardBounds(layout.placed), edges), [layout, edgesKey]);
  const flowEdges: Edge[] = useMemo(() => edges.map(edge => ({
    id: edge.id, source: edge.from, target: edge.to, type: "labelled",
    markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14 },
    data: {
      ...edge, cards, onPick: pick, picked: edge.id === pickedEdge,
      selectable: pickedEdge !== undefined && edge.kind !== "input" && edge.kind !== "result",
      onDisconnect: canDisconnect && edge.canDisconnect !== false && edge.from.startsWith("step:") && edge.to.startsWith("step:") ? disconnect : undefined,
      lit: !!selected && (edge.from === selected || edge.to === selected),
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
  })), [edgesKey, cards, pickedEdge, selected, pick, canDisconnect, disconnect]);

  function selectNode(id: string) { pick(null); onSelect?.(id); }
  const canvas = (full: boolean) => <GraphPane bounds={bounds} home={home} onReset={resetLayout} onSelect={selectNode} full={full} editing={minHeight > 0} height={fitContent && !full ? layout.height + 72 : undefined}>
    <Dragging.Provider value={dragging}>
      <ReactFlow nodes={flowNodes} edges={flowEdges} onNodesChange={onNodesChange}
        nodeTypes={nodeTypes} edgeTypes={edgeTypes} defaultViewport={{ x: 0, y: 0, zoom: 1 }}
        onNodeClick={(_, node) => selectNode(node.id)}
        onEdgeClick={(_, edge) => pick(edge.id)} onPaneClick={() => { pick(null); onBackground?.(); }}
        onConnect={editable && onConnect ? (connection: Connection) => connection.source && connection.target && onConnect(connection.source, connection.target) : undefined}
        // A line dropped anywhere on a card connects to it, not only on its small top dot.
        onConnectStart={editable && onConnect ? (_, params) => setDraggingFrom(params.nodeId ?? null) : undefined}
        onConnectEnd={editable && onConnect ? (event, state) => {
          setDraggingFrom(null);
          if (state.isValid || !state.fromNode) return;
          const point = "changedTouches" in event ? event.changedTouches[0] : event;
          const target = document.elementFromPoint(point.clientX, point.clientY)?.closest(".react-flow__node")?.getAttribute("data-id");
          if (target && target !== state.fromNode.id) onConnect(state.fromNode.id, target);
        } : undefined}
        connectionRadius={32}
        nodesDraggable selectNodesOnDrag={false} nodeDragThreshold={4} nodesConnectable={!!editable} elementsSelectable={false} panOnDrag panOnScroll={false}
        zoomOnScroll={false} zoomOnPinch zoomOnDoubleClick={false} minZoom={MIN_ZOOM} maxZoom={1.6} preventScrolling={false} deleteKeyCode={null}
        proOptions={{ hideAttribution: true }} />
    </Dragging.Provider>
  </GraphPane>;
  return <div ref={frame} className={s.frame} role="group" aria-label={label}>
    <div className={s.viewport} data-flush={flush || undefined}>
      <div className={s.controls}>
        <button type="button" ref={expandButton} className={s.expand} onClick={() => setExpanded(true)}><Maximize2 size={14} />{t("Expand flow")}</button>
      </div>
      {!expanded && canvas(false)}
    </div>
    <InspectorDialog title={label} open={expanded} size="wide" onClose={() => { setExpanded(false); expandButton.current?.focus(); }}>
      {expanded && canvas(true)}
    </InspectorDialog>
    {footer}
  </div>;
}
