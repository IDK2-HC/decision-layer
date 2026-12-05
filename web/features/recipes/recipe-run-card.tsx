"use client";

import { useState } from "react";
import Link from "next/link";
import { CalendarClock, Copy, ExternalLink, Play, Plug } from "lucide-react";
import { InspectorDialog } from "@/components/inspector-dialog";
import { AskAgent, desktopAgentClients, recipeMayRequestCandidates, recipePrompt, scheduledPrompt } from "@/features/agent/agent-handoff";
import { runDisplayStatus, type RunDisplayStatus } from "@/features/runs/run-status";
import type { Recipe, Run } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useLocale, useT } from "@/lib/i18n";
import s from "./recipe-run-card.module.css";

export function RecipeRunActions({ recipe }: { recipe: Recipe }) {
  const t = useT();
  const [view, setView] = useState<"run" | "schedule" | null>(null);

  return <>
    <button type="button" className="dl-btn dl-btn-primary" aria-haspopup="dialog" onClick={() => setView("run")}>
      <Play size={15} />{t("Run Recipe")}
    </button>
    {view === "run" && <InspectorDialog title={t("Run Recipe")} size="compact" open onClose={() => setView(null)}>
      <AskAgent prompt={recipePrompt(recipe, t)} label={t("Run in Claude")}
        hint={recipeMayRequestCandidates(recipe) ? t("If candidate selection is needed, the AI chooses them once in MCP.") : undefined} />
      <div className={s.runActions}>
        <Link className="dl-btn dl-btn-ghost" href="/sources"><Plug size={15} />{t("MCP Connection")}</Link>
        <button type="button" className="dl-btn dl-btn-ghost" onClick={() => setView("schedule")}>
          <CalendarClock size={15} />{t("Set up a schedule")}
        </button>
      </div>
    </InspectorDialog>}
    {view === "schedule" && <RecipeScheduleDialog recipe={recipe} onClose={() => setView(null)} />}
  </>;
}

function RecipeScheduleDialog({ recipe, onClose }: { recipe: Recipe; onClose: () => void }) {
  const t = useT();
  const { locale } = useLocale();
  const [frequency, setFrequency] = useState("weekly");
  const [weekday, setWeekday] = useState(0);
  const [time, setTime] = useState("09:00");
  const [copyState, setCopyState] = useState<"copied" | "failed" | null>(null);
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const weekdayFormatter = new Intl.DateTimeFormat(locale, { weekday: "long", timeZone: "UTC" });
  const weekdays = Array.from({ length: 7 }, (_, day) => weekdayFormatter.format(Date.UTC(2026, 0, 5 + day)));
  const cadence = frequency === "daily"
    ? t("Every day at {time} ({timeZone})", { time, timeZone })
    : t("Every {weekday} at {time} ({timeZone})", { weekday: weekdays[weekday], time, timeZone });
  const prompt = scheduledPrompt(recipe, t, cadence, window.location.origin + "/mcp");

  async function copyRequest() {
    try {
      await navigator.clipboard.writeText(prompt);
      setCopyState("copied");
    } catch {
      setCopyState("failed");
    }
  }

  return <InspectorDialog title={t("Set up a schedule")} size="compact" open onClose={onClose}>
    <form className={s.setup} onChange={() => setCopyState(null)} onSubmit={event => event.preventDefault()}>
      <div className={s.scheduleFields}>
        <label>
          {t("Frequency")}
          <select value={frequency} onChange={event => setFrequency(event.target.value)}>
            <option value="weekly">{t("Weekly")}</option>
            <option value="daily">{t("Daily")}</option>
          </select>
        </label>
        {frequency === "weekly" && <label>
          {t("Day of the week")}
          <select value={weekday} onChange={event => setWeekday(Number(event.target.value))}>
            {weekdays.map((day, index) => <option key={day} value={index}>{day}</option>)}
          </select>
        </label>}
        <label>
          {t("Time")}
          <input required type="time" value={time} onInput={event => { setTime(event.currentTarget.value); setCopyState(null); }} aria-describedby="recipe-schedule-timezone" />
        </label>
      </div>
      <p id="recipe-schedule-timezone" className={s.timeZone}>{t("Time zone · {timeZone}", { timeZone })}</p>
      <p>{t("Open your desktop app, send the request, and confirm that it appears in the schedule. The app must be running and able to connect to MCP at execution time.")}</p>
      <div className={s.scheduleClients}>
        {desktopAgentClients.map(client => time
          ? <a key={client.id} className="dl-btn dl-btn-secondary" href={client.href(prompt)}>
            {t("Open in {app}", { app: client.label })}<ExternalLink size={13} aria-hidden="true" />
          </a>
          : <button key={client.id} type="button" className="dl-btn dl-btn-secondary" disabled>{t("Open in {app}", { app: client.label })}</button>)}
        <button type="button" className="dl-btn dl-btn-ghost" disabled={!time} onClick={() => void copyRequest()}>
          <Copy size={14} aria-hidden="true" />{t("Copy request")}
        </button>
      </div>
      {copyState === "copied" && <p role="status">{t("Request copied. Paste it into your desktop app.")}</p>}
      {copyState === "failed" && <label>{t("Copy this request into your desktop app.")}
        <textarea className={s.copyFallback} readOnly rows={5} value={prompt} onFocus={event => event.target.select()} />
      </label>}
    </form>
  </InspectorDialog>;
}

const STATUS: Record<RunDisplayStatus, string> = {
  completed: "Completed", open: "In progress", failed: "Failed", partial: "Stopped · conclusion saved",
};

/** The caller's own Runs of this Recipe, newest first; shared Runs open from their links. */
export function RecipeRecentRuns({ name }: { name: string }) {
  const t = useT();
  const { data: runs } = useApi<Run[]>("/runs?limit=50");
  const mine = (runs ?? []).filter(run => run.recipe_snapshot?.name === name).slice(0, 5);
  return <section className={s.recent} aria-label={t("Recent Runs of this Recipe")}>
    <h2>{t("Recent Runs of this Recipe")}</h2>
    {runs && !mine.length && <p className={s.empty}>{t("No Runs yet. Runs started from an AI agent appear here.")}</p>}
    {mine.length > 0 && <ul>{mine.map(run => {
      const displayStatus = runDisplayStatus(run);
      return <li key={run.id}>
        <Link href={`/runs/${run.id}`}>
          <strong>{run.title || run.plan.question || run.id}</strong>
          <span><em data-status={displayStatus}>{t(STATUS[displayStatus])}</em>{new Date(run.created_at).toLocaleString()}{run.recipe_snapshot?.version ? ` · v${run.recipe_snapshot.version}` : ""}</span>
        </Link>
      </li>;
    })}</ul>}
    <Link className={s.all} href="/runs">{t("View recent runs")}</Link>
  </section>;
}
