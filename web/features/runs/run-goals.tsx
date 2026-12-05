"use client";
import { type GoalOutcome, type Run } from "@/lib/api";
import { useT } from "@/lib/i18n";
import s from "./run-goals.module.css";
const labels:Record<string,string>={supported:"Evidence recorded",provisional:"Experimental answer recorded",needs_input:"Input needed",unsupported:"Not supported",blocked:"Execution blocked",inconclusive:"Unable to judge",pending:"Not yet answered"};
export function RunGoals({run,onSelect}:{run:Run;onSelect:(index:number)=>void}) {
 const t=useT();
 const goals=(run.goals||[]).filter(goal=>!['supported','provisional'].includes(run.conclusion?.goal_outcomes?.find(item=>item.goal_id===goal.id)?.status||'')&&!(run.remediations||[]).some(item=>item.goal_id===goal.id||item.related_goal_ids?.includes(goal.id)));
 if(!goals.length)return null;
 return <section className={s.section} aria-label={t("Unanswered questions")}><h2>{t("Unanswered questions")}</h2><ul className={s.goals}>{goals.map(goal=>{const outcome=run.conclusion?.goal_outcomes?.find(item=>item.goal_id===goal.id);return <li key={goal.id}><div><strong>{goal.description}</strong><span className={s.status}>{t(labels[outcome?.status||'pending'])}</span></div>{outcome?.reason&&<p>{outcome.reason}</p>}<div className={s.links}>{outcome?.step_indices.map(index=><button key={index} type="button" onClick={()=>onSelect(index)}>{t("Step {number}",{number:index+1})}</button>)}</div></li>})}</ul></section>;
}

export function suggestedOutcomes(run: Run): GoalOutcome[] {
  return (run.goals || []).map(goal => {
    const indices = run.steps.flatMap((record, index) => record.step.goal_ids?.includes(goal.id) && record.result.status === "success" && record.result.primary &&
      goal.semantic_refs.every(ref => record.result.provenance.semantic_refs.includes(ref)) ? [index] : []);
    const provided = new Set(indices.flatMap(index => run.steps[index].result.provides || []));
    const refs = new Set(indices.flatMap(index => run.steps[index].result.provenance.semantic_refs));
    const supported = indices.length > 0 && goal.required_capabilities.every(capability => provided.has(capability)) && goal.semantic_refs.every(ref => refs.has(ref));
    return { goal_id: goal.id, status: supported ? "supported" : "inconclusive", step_indices: indices, reason: "" };
  });
}
