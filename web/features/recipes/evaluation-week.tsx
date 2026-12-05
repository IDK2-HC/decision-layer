"use client";
import type {Recipe} from "@/lib/api";
import {useT} from "@/lib/i18n";
import styles from "./evaluation-week.module.css";

const day = 86400000;
export function weekContaining(value: string): [string,string] | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const time = Date.parse(value+"T00:00:00Z");
  if (!Number.isFinite(time)) return null;
  const monday = time - ((new Date(time).getUTCDay()+6)%7)*day;
  const iso=(milliseconds:number)=>new Date(milliseconds).toISOString().slice(0,10);
  return [iso(monday),iso(monday+6*day)];
}
export function lastCompleteWeek() {
  const now=new Date();
  const local=new Date(now.valueOf()-now.getTimezoneOffset()*60000).toISOString().slice(0,10);
  const start=weekContaining(local)![0];
  return weekContaining(new Date(Date.parse(start)-day).toISOString().slice(0,10))![0];
}
export function WeekField({recipe,value,onChange}:{recipe:Recipe;value:string;onChange:(day:string)=>void}) {
  const t = useT();
  const week=weekContaining(value);
  const key=recipe.evaluation_week?.history_parameter;
  const span=key && recipe.steps.find(step=>typeof step.params[key]==="number")?.params[key];
  return <div className={styles.field}><label>{t("Evaluation week")}<input aria-label={t("Evaluation week")} type="date" value={value}
    onInput={event=>onChange(event.currentTarget.value)} onChange={event=>onChange(event.currentTarget.value)}/></label>
    {week && <small>{week.join(" – ")}{typeof span==="number" ? ` · ${t("Compared with the previous {weeks} weeks", { weeks: span })}` : ""}</small>}</div>;
}
