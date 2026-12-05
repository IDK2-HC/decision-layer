"use client";

import { useEffect, useState } from "react";
import { Copy, ExternalLink } from "lucide-react";
import { desktopAgentClients } from "@/features/agent/agent-handoff";
import { useT } from "@/lib/i18n";
import s from "@/features/methods/tool-workspace.module.css";

type MethodContext = {
  name: string;
  version: string | null;
  space?: string | null;
};

export function MethodHandoff({ method, kind }: { method?: MethodContext; kind?: "skill" }) {
  const t = useT();
  const [endpoint, setEndpoint] = useState("");
  const [copied, setCopied] = useState<boolean | null>(null);

  useEffect(() => setEndpoint(window.location.origin + "/mcp"), []);

  const prompt = [
    t("Use the Decision Layer MCP connection at {endpoint}.", { endpoint }),
    method
      ? t("Revise Method {name} in Decision Layer using /dl-method.", { name: method.version ? `${method.name}@${method.version}` : method.name })
      : t("Help me create a reusable Method in Decision Layer using /dl-method."),
    method?.space ? t("Use the existing Method space {space}.", { space: method.space }) : "",
    kind === "skill" ? t("Create an advisory SKILL.md as a Recipe answer guide.") : "",
    method ? t("Read the current source and version through MCP, then ask what I want to change.") : "",
    t("Show me the proposed source and wait for approval before saving it."),
  ].filter(Boolean).join("\n");

  async function copyPrompt() {
    try {
      await navigator.clipboard.writeText(prompt);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  if (!endpoint) return null;
  return <div className={s.handoff}>
    <div className={s.handoffActions}>
      {desktopAgentClients.map(client => <a key={client.id} className={`${s.button} ${s.secondary}`} href={client.href(prompt)}>
        {t("Open in {client}", { client: client.label })} <ExternalLink size={14} aria-hidden="true" />
      </a>)}
      <button type="button" className={s.secondary} onClick={() => void copyPrompt()}>
        <Copy size={14} aria-hidden="true" />{t("Copy Method request")}
      </button>
    </div>
    {copied === false && <pre className={s.handoffPrompt} tabIndex={0}>{prompt}</pre>}
    {copied !== null && <p className={s.handoffStatus} role={copied ? "status" : "alert"}>{t(copied ? "Request copied." : "Could not copy the request. Select and copy the text above.")}</p>}
  </div>;
}
