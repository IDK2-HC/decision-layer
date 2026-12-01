"use client";

import { useState } from "react";
import { CalendarClock, Copy, ExternalLink } from "lucide-react";
import { InspectorDialog } from "@/components/inspector-dialog";
import type { Recipe } from "@/lib/api";
import { useLocale, useT } from "@/lib/i18n";
import styles from "./recipe-schedule.module.css";

const apps = [
  { label: "Claude Code", url: "claude://code/new?q=" },
  { label: "Codex", url: "codex://threads/new?prompt=" },
];

export function RecipeSchedule({ recipe }: { recipe: Recipe }) {
  const t = useT();
  const [open, setOpen] = useState(false);

  return <>
    <button type="button" className={styles.trigger} aria-haspopup="dialog" onClick={() => setOpen(true)}>
      <CalendarClock size={16} aria-hidden="true" />{t("Set up a schedule")}
    </button>
    {open && <ScheduleDialog name={recipe.name} onClose={() => setOpen(false)} />}
  </>;
}

function ScheduleDialog({ name, onClose }: { name: string; onClose: () => void }) {
  const t = useT();
  const { locale } = useLocale();
  const [frequency, setFrequency] = useState("weekly");
  const [weekday, setWeekday] = useState(0);
  const [time, setTime] = useState("09:00");
  const [copyState, setCopyState] = useState<"copied" | "failed" | null>(null);
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const weekdayFormat = new Intl.DateTimeFormat(locale, { weekday: "long", timeZone: "UTC" });
  const weekdays = Array.from({ length: 7 }, (_, day) => weekdayFormat.format(Date.UTC(2026, 0, 5 + day)));
  const cadence = frequency === "daily"
    ? t("Every day at {time} ({timeZone})", { time, timeZone })
    : t("Every {weekday} at {time} ({timeZone})", { weekday: weekdays[weekday], time, timeZone });
  const request = [
    t("Create a local scheduled task for Recipe {name}. Schedule: {cadence}.", { name, cadence }),
    t("At each scheduled time, use this workspace's configured local Decision Layer MCP connection to run the latest published version of {name}.", { name }),
    t("Use the Recipe's default period. If the connection or Recipe is unavailable, required inputs are missing, or execution stops, report the reason."),
    t("Return the Run link and its findings."),
  ].join("\n");

  async function copyRequest() {
    try {
      await navigator.clipboard.writeText(request);
      setCopyState("copied");
    } catch {
      setCopyState("failed");
    }
  }

  return <InspectorDialog title={t("Set up a schedule")} size="compact" open onClose={onClose}>
    <div className={styles.setup} onChange={() => setCopyState(null)}>
      <div className={styles.fields}>
        <label>{t("Frequency")}
          <select value={frequency} onChange={event => setFrequency(event.target.value)}>
            <option value="weekly">{t("Every week")}</option>
            <option value="daily">{t("Every day")}</option>
          </select>
        </label>
        {frequency === "weekly" && <label>{t("Day of the week")}
          <select value={weekday} onChange={event => setWeekday(Number(event.target.value))}>
            {weekdays.map((day, index) => <option key={day} value={index}>{day}</option>)}
          </select>
        </label>}
        <label>{t("Time")}
          <input type="time" value={time} onInput={event => { setTime(event.currentTarget.value); setCopyState(null); }} aria-describedby="recipe-schedule-timezone" />
        </label>
      </div>
      <p id="recipe-schedule-timezone" className={styles.timeZone}>{t("Time zone · {timeZone}", { timeZone })}</p>
      <p>{t("Confirm the schedule in your desktop app. Keep the app and local Decision Layer server running at the scheduled time.")}</p>
      <div className={styles.clients}>
        {apps.map(app => time
          ? <a key={app.label} className={styles.app} href={app.url + encodeURIComponent(request)}>
            {t("Open in {app}", { app: app.label })}<ExternalLink size={13} aria-hidden="true" />
          </a>
          : <button key={app.label} type="button" className={styles.app} disabled>{t("Open in {app}", { app: app.label })}</button>)}
        <button type="button" className={styles.app} disabled={!time} onClick={() => void copyRequest()}>
          <Copy size={14} aria-hidden="true" />{t("Copy request")}
        </button>
      </div>
      {copyState === "copied" && <p role="status">{t("Request copied. Paste it into your desktop app.")}</p>}
      {copyState === "failed" && <label>{t("Copy this request into your desktop app.")}
        <textarea readOnly rows={5} value={request} onFocus={event => event.target.select()} />
      </label>}
    </div>
  </InspectorDialog>;
}
