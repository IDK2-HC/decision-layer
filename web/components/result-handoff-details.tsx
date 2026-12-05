"use client";

import type { ReactNode } from "react";
import { InspectorDialog } from "@/components/inspector-dialog";
import { useT } from "@/lib/i18n";
import s from "./result-handoff-details.module.css";

export interface HandoffDetails {
  status: "planned" | "pending" | "recorded";
  source: string;
  target: string;
  output?: string;
  input?: string;
  values?: string;
  reason?: string;
  ranks?: number[];
}

export function ResultHandoffDetails({ detail, onClose, children }: { detail?: HandoffDetails; onClose: () => void; children?: ReactNode }) {
  const t = useT();
  const title = t(detail?.status === "recorded" ? "Recorded result handoff" : detail?.status === "pending" ? "Result handoff awaiting data" : "Possible result handoff");
  return <InspectorDialog title={title} open={!!detail} onClose={onClose} size="compact">{detail && <>
    {detail.status === "planned" && <p>{t("The Method contracts indicate a possible connection. A Run records what is actually passed to the next step.")}</p>}
    {detail.status === "pending" && <p>{t("This Run is still waiting for the values to pass to the next step.")}</p>}
    <dl className={s.details}>
      <dt>{t("Source step")}</dt><dd>{detail.source}</dd>
      {detail.output && <><dt>{t("Method result")}</dt><dd>{detail.output}</dd></>}
      <dt>{t("Receiving step")}</dt><dd>{detail.target}</dd>
      {detail.input && <><dt>{t("Receiving input")}</dt><dd>{detail.input}</dd></>}
      {detail.values && <><dt>{t("Values passed")}</dt><dd>{detail.values}</dd></>}
      {!!detail.ranks?.length && <><dt>{t("Selected ranks")}</dt><dd>{detail.ranks.join(", ")}</dd></>}
      {detail.reason && <><dt>{t("Reason for the selection")}</dt><dd>{detail.reason}</dd></>}
    </dl>
    {children}
  </>}</InspectorDialog>;
}
