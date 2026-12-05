export interface SkillRelease { version: string; content: string; sha256: string; published_by: string; published_by_name?: string; published_at: string }
export interface TeamAsset {
  id: string; kind: "skill" | "note"; space: string; revision: number; status: string;
  name?: string; content?: string; draft_version?: string; published?: SkillRelease | null; releases?: SkillRelease[];
  title?: string; body?: string; source_run_id?: string | null; created_by: string; created_by_name?: string;
  reviewed_by?: string | null; reviewed_by_name?: string | null; review_reason?: string | null; updated_at: string;
}
export function skillDocument(source: string) {
  const match = /^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$/.exec(source);
  const field = (key: string) => {
    const value = match?.[1].match(new RegExp(`^${key}:\\s*(.+)$`, "m"))?.[1]?.trim() || "";
    if (value.startsWith('"')) { try { return String(JSON.parse(value)); } catch { return value; } }
    return value.startsWith("'") && value.endsWith("'") ? value.slice(1, -1).replaceAll("''", "'") : value;
  };
  const description = field("description");
  return { header: match?.[1] || "", body: match ? match[2] : source, name: field("name"), version: field("version"), title: /^[|>][+-]?$/.test(description) ? "" : description };
}
export function guideSource(source: string, field: "title" | "body", value: string) {
  const doc = skillDocument(source);
  if (!doc.header) return source;
  // Preserve all author-owned roles, parameters and advanced frontmatter.
  const header = field === "title" ? doc.header.replace(/^description:.*$/m, `description: ${JSON.stringify(value)}`) : doc.header;
  return `---\n${header}\n---\n${field === "body" ? value : doc.body}`;
}
export function nextGuideVersion(source: string) {
  return source.replace(/^(version:\s*)(\d+)\.(\d+)\.(\d+)\s*$/m, (_, prefix, major, minor, patch) => `${prefix}${major}.${minor}.${Number(patch) + 1}`);
}
