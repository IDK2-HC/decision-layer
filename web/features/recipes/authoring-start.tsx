"use client";

import { useState } from "react";
import { Copy, ExternalLink } from "lucide-react";
import { desktopAgentClients } from "@/features/agent/agent-handoff";
import { api, type Recipe } from "@/lib/api";
import { useT } from "@/lib/i18n";
import styles from "./authoring-start.module.css";

export function AuthoringStart({ onOpen }: { onOpen: (proposal: Recipe) => void }) {
  const t = useT();
  const [question, setQuestion] = useState("");
  const [proposal, setProposal] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [copy, setCopy] = useState<"copied" | "fallback" | null>(null);
  const prompt = [
    t("Use Decision Layer MCP at {endpoint} to propose a Recipe for this question.", { endpoint: location.origin + "/mcp" }),
    question.trim(),
    t("Read the catalog and Method manifests. Return plain YAML for a new Recipe with name, version: 1.0.0, authoring: natural, mode: pipeline, title, description, space and ordered steps. Use exact @Cube fields and explain which earlier results each step needs."),
    t("Show me the proposal so I can paste it into the Recipe editor. Do not save or execute it."),
  ].join("\n");

  async function openProposal() {
    setLoading(true);
    setError("");
    try {
      const yaml = proposal.trim().replace(/^```(?:ya?ml|json)?\s*\n([\s\S]*?)\n```$/i, "$1");
      const document = await api<Recipe>("/recipes:parse", { body: { yaml } });
      if (document.authoring !== "natural" || document.mode !== "pipeline") {
        throw new Error(t("Use a natural-language pipeline Recipe."));
      }
      onOpen({ ...document, origin_runs: [], status: "draft", compiled_plan: null });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("Could not read the Recipe proposal."));
    } finally {
      setLoading(false);
    }
  }

  async function copyRequest() {
    try {
      await navigator.clipboard.writeText(prompt);
      setCopy("copied");
    } catch {
      setCopy("fallback");
    }
  }

  return <section className={styles.start} aria-label={t("Design a procedure with AI")}>
    <label htmlFor="author-purpose">{t("Business question")}</label>
    <textarea id="author-purpose" value={question} maxLength={600} onChange={event => { setQuestion(event.target.value); setCopy(null); }}
      rows={2} placeholder={t("What decision should this procedure help you make?")} />
    <div className={styles.actions}>
      {!!question.trim() && desktopAgentClients.map(client => <a key={client.id} className="dl-btn dl-btn-secondary" href={client.href(prompt)}>
        {t("Open in {app}", { app: client.label })} <ExternalLink size={14} aria-hidden="true" />
      </a>)}
      <button type="button" disabled={!question.trim()} className="dl-btn dl-btn-secondary" onClick={() => void copyRequest()}>
        <Copy size={14} />{t("Copy request")}
      </button>
    </div>
    {copy === "copied" && <p role="status">{t("Request copied.")}</p>}
    {copy === "fallback" && <textarea readOnly aria-label={t("Copy request")} rows={4} value={prompt} onFocus={event => event.target.select()} />}
    <label htmlFor="recipe-proposal">{t("Recipe proposal from AI")}</label>
    <textarea id="recipe-proposal" value={proposal} onChange={event => setProposal(event.target.value)} rows={5} />
    <button type="button" className={styles.load} disabled={loading || !proposal.trim()} onClick={() => void openProposal()}>
      {t(loading ? "Checking…" : "Open in editor")}
    </button>
    {error && <p role="alert">{error}</p>}
  </section>;
}
