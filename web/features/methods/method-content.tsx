"use client";
import { useT } from "@/lib/i18n";

import { Children, useState, type ReactNode } from "react";
import { CubeLink } from "@/components/cube-link";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeHighlight from "rehype-highlight";
import type { MethodSource } from "@/lib/api";
import styles from "./method-content.module.css";

const memberTokens = /(@[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*|\bcube:\/\/[A-Za-z0-9_-]+\/[A-Za-z0-9_-]+\/[A-Za-z0-9_-]+)/g;

export function MethodMarkdown({ content, members }: { content: string; members?: ReadonlyMap<string, string> }) {
  function linkText(children: ReactNode) {
    if (!members?.size) return children;
    return Children.map(children, (child) => typeof child !== "string" ? child : child.split(memberTokens).map((part, index) => {
      const ref = members.get(part.replace(/^@/, ""));
      return ref ? <CubeLink key={index} semanticRef={ref}>{part}</CubeLink> : part;
    }));
  }

  return <div className={styles.document}><Markdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeHighlight]}
    components={{
      img: ({ alt }) => <span>{alt}</span>,
      a: ({ children, href }) => <a href={href} rel="noreferrer noopener">{children}</a>,
      p: ({ children }) => <p>{linkText(children)}</p>,
      li: ({ children }) => <li>{linkText(children)}</li>,
      strong: ({ children }) => <strong>{linkText(children)}</strong>,
      em: ({ children }) => <em>{linkText(children)}</em>,
      td: ({ children }) => <td>{linkText(children)}</td>,
      code: ({ children, className }) => {
        const value = typeof children === "string" ? children : "";
        const ref = !className && members?.get(value.replace(/^@/, ""));
        return <code className={className}>{ref ? <CubeLink semanticRef={ref}>{value}</CubeLink> : children}</code>;
      },
    }}>{content}</Markdown></div>;
}
export function MethodCode({ content, language="python" }: { content: string; language?: string }) {
  const longest = Math.max(3, ...(content.match(/`+/g) || []).map(part => part.length));
  const fence = "`".repeat(longest + 1);
  return <div className={`${styles.document} ${styles.code}`}><Markdown rehypePlugins={[rehypeHighlight]} components={{ pre: ({ children }) => <pre tabIndex={0}>{children}</pre> }}>{`${fence}${language}\n${content}\n${fence}`}</Markdown></div>;
}
export function SourceEvidence({ source, historical = false }: { source?: MethodSource | null; historical?: boolean }) {
  const t = useT();
  const [filename, setFilename] = useState("");
  if (!source?.available || !source.files.length) return <p className={styles.muted}>{t(historical ? "No source code was saved for this Run." : "Cannot read source code from the installed package.")}</p>;
  const file = source.files.find(item => item.name === filename) ?? source.files[0];
  return <div className={styles.originalSource}>
    <p className={styles.muted}>{t(historical ? "Source saved at execution" : "Source saved at registration")} · v{source.version}</p>
    {source.files.length > 1 && <label>{t("Source file")}<select value={file.name} onChange={event => setFilename(event.target.value)}>
      {source.files.map(item => <option key={item.name} value={item.name}>{item.name}</option>)}
    </select></label>}
    <MethodCode content={file.content} language={file.name.endsWith(".md") ? "markdown" : "python"} />
    <p className={styles.hash}>SHA-256 {file.sha256}</p>
  </div>;
}

export function SourceHashes({ source }: { source?: MethodSource | null }) {
  if (!source?.available || !source.files.length) return null;
  return <ul className={styles.fileHashes}>{source.files.map(file => <li key={file.name}>
    <strong>{file.name}</strong><code className={styles.hash}>SHA-256 {file.sha256}</code>
  </li>)}</ul>;
}
