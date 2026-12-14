import type { MethodManifest, PlanStep, Recipe, SemanticObject } from "@/lib/api";
import type { SemanticChoice } from "@/components/semantic-picker";

/**
 * Who sets a Recipe step's inputs (ADR-154), by the same rule as the server's `recipes/wiring.py`:
 * a step whose required inputs are all written runs as written ("fixed"); otherwise the AI connects
 * what is missing when the Run reaches it ("agent" when nothing is written, "partial" otherwise).
 */
export type Wiring = "fixed" | "partial" | "agent";

const filled = (value: unknown) => value !== undefined && value !== null && value !== "" && !(Array.isArray(value) && !value.length);

export function openInputs(step: PlanStep, manifest: MethodManifest, recipe?: Recipe): string[] {
  const missing: string[] = [];
  const groups = new Map<string, string[]>();
  for (const [name, role] of Object.entries(manifest.roles)) {
    if (role.exclusive_group) groups.set(role.exclusive_group, [...(groups.get(role.exclusive_group) ?? []), name]);
    else if (role.required !== false && !filled(step.bindings[name])) missing.push(name);
  }
  for (const names of groups.values()) if (!names.some(name => filled(step.bindings[name]))) missing.push(names[0]);
  const fixed = recipe?.method_parameters?.[step.method]?.fixed ?? {};
  for (const [name, spec] of Object.entries(manifest.parameters)) {
    if (spec.required && (fixed[name] ?? step.params[name] ?? spec.default) == null) missing.push(name);
  }
  return missing;
}

export function wiringOf(step: PlanStep, manifest: MethodManifest | undefined, recipe?: Recipe): Wiring | null {
  if (!manifest) return null;
  if (!openInputs(step, manifest, recipe).length) return "fixed";
  return Object.values(step.bindings).some(filled) || Object.values(step.params).some(filled) ? "partial" : "agent";
}

export function inputLabel(name: string, manifest: MethodManifest) {
  return manifest.roles[name]?.label || manifest.parameters[name]?.label || name;
}

const MENTION = /@([A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*)/g;

/** `cube.member` names written as `@cube.member` in an instruction. */
export function mentions(text?: string | null): string[] {
  return [...new Set([...(text ?? "").matchAll(MENTION)].map(match => match[1]))];
}

/** `cube://instance/cube/member` → `cube.member`. */
export function shortRef(ref: string) {
  const parts = ref.includes("://") ? ref.split("://")[1].split("/") : [];
  return parts.length >= 3 ? parts.slice(-2).join(".") : ref;
}

export function objectForMention(name: string, objects: SemanticObject[]) {
  const matches = objects.filter(object => object.public !== false && shortRef(object.ref) === name);
  return matches.length === 1 ? matches[0] : undefined;
}

/** The instruction as people read it: `@cube.member` shown by the field's title. */
export function readableInstruction(text: string | null | undefined, objects: SemanticObject[], unavailable = "") {
  return instructionText(text).replace(MENTION, (whole, name: string) => {
    const object = objectForMention(name, objects);
    return object ? `@${object.title}` : unavailable || "";
  });
}

/**
 * How a field is written after `@` while editing: its title when no other field shares it,
 * otherwise `cube.member`. Stored instructions always use `cube.member` so the server can check them.
 */
export function mentionLabel(object: SemanticChoice, objects: SemanticObject[]) {
  return objects.filter(other => other.title === object.title).length === 1 ? object.title : shortRef(object.ref);
}

export function catalogMentionChoices(fields: SemanticObject[]): SemanticChoice[] {
  const models = new Map<string, SemanticChoice>();
  for (const field of fields) {
    const modelRef = field.ref.slice(0, field.ref.lastIndexOf("/"));
    const name = modelRef.split("/").at(-1);
    if (name && !models.has(modelRef)) models.set(modelRef, { ref: modelRef, title: name, kind: "model" });
  }
  return [...models.values(), ...fields];
}

/** Stored instruction → the text shown in the editor. */
export function instructionForEditing(text: string | null | undefined, objects: SemanticObject[]) {
  return stripResultSources(text).replace(MENTION, (whole, name: string) => {
    const object = objectForMention(name, objects);
    return object ? `@${mentionLabel(object, objects)}` : whole;
  });
}

/** Edited text → stored instruction: each `@label` becomes `@cube.member` (the longest label wins). */
export function instructionToStore(text: string, objects: SemanticObject[]) {
  const labels = objects.map(object => [mentionLabel(object, objects), shortRef(object.ref)] as const)
    .filter(([label]) => label).sort((a, b) => b[0].length - a[0].length);
  let out = "", rest = text;
  for (let at = rest.indexOf("@"); at >= 0; at = rest.indexOf("@")) {
    out += rest.slice(0, at + 1);
    rest = rest.slice(at + 1);
    const hit = labels.find(([label]) => rest.startsWith(label));
    if (hit) { out += hit[1]; rest = rest.slice(hit[0].length); }
  }
  return out + rest;
}

export function countInstructionText(text: string, fields: SemanticObject[]) {
  const stored = instructionToStore(text.replace(/@[^\s@]*$/, ""), fields);
  return [...instructionText(stored).replace(MENTION, "")].length;
}

export function withoutFieldMention(purpose: string | null | undefined, ref: string) {
  return (purpose ?? "").replace(MENTION, (whole, name: string) => name === shortRef(ref) ? "" : whole);
}

export type Segment = { text: string; kind: "text" | "mention" | "unknown" };

/** Instruction text as plain runs and @ tags (known fields, or an @word that names none). */
export function instructionSegments(text: string, fields: SemanticObject[], models: SemanticChoice[] = []): Segment[] {
  const labels = [...fields.map(field => mentionLabel(field, fields)), ...models.map(model => model.title)]
    .filter(Boolean).sort((a, b) => b.length - a.length);
  const out: Segment[] = [];
  let plain = "";
  for (let i = 0; i < text.length;) {
    if (text[i] === "@") {
      const rest = text.slice(i + 1);
      const label = labels.find(item => rest.startsWith(item));
      const word = label ?? /^[^\s@]+/.exec(rest)?.[0];
      if (word) {
        if (plain) out.push({ text: plain, kind: "text" });
        out.push({ text: `@${word}`, kind: label ? "mention" : "unknown" });
        plain = "";
        i += 1 + word.length;
        continue;
      }
    }
    plain += text[i++];
  }
  if (plain) out.push({ text: plain, kind: "text" });
  return out;
}

const resultMention = /\[\[step:([A-Za-z_][A-Za-z0-9_-]*)\]\]/g;
const noResult = "[[no-step-result]]";

export function resultSources(purpose?: string | null): string[] | null {
  const text = purpose ?? "";
  const sources = [...new Set(Array.from(text.matchAll(resultMention), match => match[1]))];
  return sources.length || text.includes(noResult) ? sources : null;
}

export function instructionText(purpose?: string | null) {
  return stripResultSources(purpose).trimEnd();
}

function stripResultSources(purpose?: string | null) {
  const text = purpose ?? "";
  const lastLine = text.lastIndexOf("\n");
  const suffix = text.slice(lastLine + 1);
  if (resultSources(suffix) && !suffix.replace(resultMention, "").replace(noResult, "").trim()) {
    return text.slice(0, Math.max(0, lastLine));
  }
  return text.replace(resultMention, "").replace(noResult, "");
}

export function withResultSources(purpose: string | null | undefined, sources: string[]) {
  const text = stripResultSources(purpose);
  const references = sources.length ? sources.map(id => `[[step:${id}]]`).join(" ") : noResult;
  return text ? `${text}
${references}` : references;
}

function references(value: unknown, found: Set<string>, selections: Recipe["selections"]) {
  if (typeof value === "string" && value.startsWith("$steps.")) found.add(value.split(".")[1]);
  else if (Array.isArray(value)) value.forEach(item => references(item, found, selections));
  else if (value && typeof value === "object") {
    const link = value as { source?: string; step_id?: unknown; name?: unknown };
    if ((link.source === "step" || link.source === "rows") && typeof link.step_id === "string") found.add(link.step_id);
    if (link.source === "selection" && typeof link.name === "string" && selections?.[link.name]) found.add(selections[link.name].step_id);
    Object.values(value).forEach(item => references(item, found, selections));
  }
}

/** The lines into a step: its `uses` and the earlier results its written inputs read. */
export function stepUses(step: PlanStep, selections?: Recipe["selections"]): string[] {
  const found = new Set<string>();
  references(step.bindings, found, selections);
  references(step.params, found, selections);
  return [...new Set([...(step.uses ?? []), ...[...found].sort()])];
}

/** Hand the step back to the AI: drop its written inputs, keep its lines and instruction. */
export function unpin(step: PlanStep, selections?: Recipe["selections"]): PlanStep {
  return { ...step, uses: stepUses(step, selections), bindings: {}, params: {} };
}

type T = (msg: string, values?: Record<string, string | number>) => string;

/** The data this tool reads and the result it shows. */
export function contract(manifest: MethodManifest | undefined, t: T) {
  if (!manifest) return { takes: "", gives: "" };
  const roles = [...new Set(Object.entries(manifest.roles).map(([name, role]) => role.label || name))];
  const takes = manifest.implementation === "skill" && manifest.agent_executable
    ? t("Catalog fields and periods named in the instructions")
    : roles.length ? roles.join(" · ") : t("Inputs declared by the Method");
  const outputs = Object.values(manifest.result_outputs ?? {});
  const gives = outputs.length ? outputs.map(output => output.label).join(" · ")
    : manifest.implementation === "skill" && !manifest.agent_executable ? t("The answer text") : t("Analysis result");
  return { takes, gives };
}
