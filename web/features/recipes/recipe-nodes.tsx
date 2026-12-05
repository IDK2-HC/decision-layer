"use client";
import { Handle, Position, type NodeProps } from "@xyflow/react";
import { GitBranch, Workflow } from "lucide-react";
import s from "@/components/analysis-canvas.module.css";

function RecipeNode({id,data,selected}:NodeProps) {
  return <button type="button" data-workflow-step={id} aria-current={selected?"step":undefined} className={`${s.node} ${selected?s.selected:""}`} aria-label={data.kind ? `${String(data.kind)} · ${String(data.label)}` : String(data.label)}>
    {(!!data.connected || !!data.incoming)&&!data.scope&&<Handle type="target" position={data.flowIn as Position||Position.Left} isConnectable={false}/>}
    {!!data.kind && <span className={s.nodeKind}>{data.scope ? <GitBranch size={14} aria-hidden="true" /> : <Workflow size={14} aria-hidden="true" />} {String(data.kind)}</span>}
    <strong>{String(data.label)}</strong>{!!data.detail && <span className={s.nodeStatus}>{String(data.detail)}</span>}
    {!!data.status && <span className={s.nodeStatus}>{String(data.status)}</span>}
    {(!!data.connected || !!data.outgoing) && <Handle type="source" position={data.flowOut as Position||Position.Right} isConnectable={false}/>}
    {!!data.connected && <>
      <Handle type="source" id="selection-out" position={Position.Right} style={{ top: "65%" }} isConnectable={false}/>
      <Handle type="target" id="selection-in" position={Position.Right} style={{ top: "35%" }} isConnectable={false}/>
    </>}
  </button>;
}
export const nodeTypes={recipe:RecipeNode};
