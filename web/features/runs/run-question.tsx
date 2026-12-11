"use client";

import { Fragment, useId, useState } from "react";
import { Check, ChevronDown, Copy } from "lucide-react";
import { useT } from "@/lib/i18n";
import { parseQuestion, type Inline } from "@/lib/question-format";
import styles from "./run-question.module.css";

function renderInline(nodes: Inline[]) {
  return nodes.map((node, index) => node.t === "code" ? <code key={index}>{node.v}</code>
    : node.t === "strong" ? <strong key={index}>{renderInline(node.v)}</strong> : <Fragment key={index}>{node.v}</Fragment>);
}

export function RunQuestion({ question }: { question: string }) {
  const t = useT();
  const id = useId();
  const lines = question.split(/\r\n?|\n/).length;
  const collapsible = question.length > 280 || lines > 4;
  const [expanded, setExpanded] = useState(question.length <= 600 && lines <= 12);
  const [copy, setCopy] = useState<"ok" | "error">();
  const blocks = parseQuestion(question.length > 20000 ? question.slice(0, 20000) + "…" : question);

  async function copyQuestion() {
    try { await navigator.clipboard.writeText(question); setCopy("ok"); }
    catch { setCopy("error"); }
  }

  return <section className={styles.card} aria-labelledby={id + "-title"}>
    <header><h2 id={id + "-title"}>{t("Original user question")}</h2><div>
      <button type="button" onClick={() => void copyQuestion()}>{copy === "ok" ? <Check size={14} /> : <Copy size={14} />}{t("Copy")}</button>
      {collapsible && <button type="button" aria-expanded={expanded} aria-controls={id} onClick={() => setExpanded(value => !value)}>
        {t(expanded ? "Collapse" : "Show all")}<ChevronDown size={14} /></button>}
    </div></header>
    {copy === "error" && <p className={styles.error} role="status">{t("Could not copy. Select and copy the text manually.")}</p>}
    <div id={id} className={styles.body} data-collapsed={collapsible && !expanded || undefined}>
      {blocks.map((block, index) => {
        if (block.t === "p") return <p key={index}>{block.lines.map((line, i) =>
          <Fragment key={i}>{i > 0 && <br />}{renderInline(line)}</Fragment>)}</p>;
        const List = block.t;
        return <List key={index}>{block.items.map((item, i) => <li key={i}>{renderInline(item)}</li>)}</List>;
      })}
    </div>
  </section>;
}
