import type { MethodManifest, PlanStep, RoleSpec, SemanticObject } from "@/lib/api";
import type { Translate } from "@/lib/i18n";
import { instructionForEditing, mentionLabel, mentions, objectForMention, readableInstruction, resultSources, shortRef, withResultSources } from "./wiring";

export const STEP_INSTRUCTION_LIMIT = 3_000;

type FieldTag = { field: SemanticObject; label: string; role?: string; arrayIndex?: number; fieldRefIndex?: number; projected: boolean };
export type FieldChoice = SemanticObject & { input?: { id: string; label: string; current?: string }; displayLabel?: string; distinguishByRef?: boolean };
export type StepInstruction = { text: string; tags: FieldTag[] };
type Part = { text: string; kind: "text" | "mention" | "unknown"; tag?: FieldTag };
type AuthoredDate = { body: string; positions: number[] };
export type DateChange = { role: string; label: string; previous: string; current?: string; tag?: FieldTag; authored?: AuthoredDate };

function values(value: unknown): string[] {
  return (Array.isArray(value) ? value : [value]).filter((ref): ref is string => typeof ref === "string");
}

function roleLabel(manifest: MethodManifest, role: string, t: Translate) {
  const roles = Object.keys(manifest.roles);
  const label = manifest.roles[role]?.label;
  return label && roles.filter(key => manifest.roles[key].label === label).length === 1
    ? t(label) : t("Input {number}", { number: roles.indexOf(role) + 1 });
}

function bindingLabel(field: SemanticObject, role: string, manifest: MethodManifest, fields: SemanticObject[], t: Translate) {
  return `${mentionLabel(field, fields)} (${roleLabel(manifest, role, t)})`;
}

/** Disambiguate equal catalog titles without placing internal names in the editor. */
export function stepMentionFields(fields: SemanticObject[], t: Translate) {
  const titles = new Map<string, number>();
  for (const field of fields) {
    const title = field.title.trim();
    titles.set(title, (titles.get(title) ?? 0) + 1);
  }
  const named = fields.map(field => {
    const title = field.title.trim();
    if (!title || title.includes("://") || title === shortRef(field.ref)) return { ...field, title: t("Catalog field") };
    if (titles.get(title) === 1) return { ...field, title };
    const models: unknown = field.metadata?.catalog_models;
    if (!Array.isArray(models)) return { ...field, title };
    const modelName = field.ref.split("/").at(-2);
    const names = models.filter(model => typeof model?.title === "string" && model.title.trim()
      && model.title !== model.name && !model.title.includes("://"));
    const modelTitle = (names.find(model => model.name === modelName) ?? names[0])?.title.trim();
    return { ...field, title: modelTitle ? `${title} (${modelTitle})` : title };
  });
  return named.map(field => {
    const duplicates = named.filter(item => item.title === field.title);
    if (duplicates.length === 1) return field;
    const index = duplicates.map(item => item.ref).sort().indexOf(field.ref);
    return { ...field, title: t("{field} ({number})", { field: field.title, number: index + 1 }) };
  });
}

/** A draft keeps the identities of view-only tags while its textarea is being edited. */
export function stepInstructionForEditing(step: PlanStep, fields: SemanticObject[], manifest: MethodManifest, t: Translate,
  displayedFields: SemanticObject[] = [], readOnly = false): StepInstruction {
  const authored = new Set(mentions(step.purpose).flatMap(name => objectForMention(name, fields)?.ref ?? []));
  const exposed = new Set(displayedFields.map(field => field.ref));
  const tags = fields.flatMap((field): FieldTag[] => {
    const roles = Object.entries(step.bindings).filter(([, value]) => values(value).includes(field.ref)).map(([role]) => role);
    const storedIndex = step.field_refs?.indexOf(field.ref) ?? -1;
    const fieldRefIndex = storedIndex >= 0 ? storedIndex : undefined;
    const index = (role: string | undefined) => role && Array.isArray(step.bindings[role])
      ? values(step.bindings[role]).indexOf(field.ref) : undefined;
    if (!roles.length && fieldRefIndex === undefined && !exposed.has(field.ref)) return [];
    if (roles.length > 1) {
      if (roles.every(role => manifest.roles[role]?.kind === "time_dimension")) {
        return roles.map(role => ({ field, role, arrayIndex: index(role), label: bindingLabel(field, role, manifest, fields, t), projected: true, fieldRefIndex }));
      }
      return [{ field, label: field.title, projected: !authored.has(field.ref), fieldRefIndex }];
    }
    return [{ field, role: roles[0], arrayIndex: index(roles[0]), label: mentionLabel(field, fields), projected: !authored.has(field.ref), fieldRefIndex }];
  });
  const extra = tags.filter(tag => tag.projected).map(tag => `@${tag.label}`);
  const text = readOnly ? readableInstruction(step.purpose, fields, t("Unavailable field")) : instructionForEditing(step.purpose, fields);
  return { text: [text, extra.join(" ")].filter(Boolean).join("\n\n"), tags };
}

function matchesRole(field: SemanticObject, role: RoleSpec, fields: SemanticObject[]) {
  const kind = role.kind === "entity" ? field.kind === "dimension" && fields.some(item => item.entity === field.ref)
    : role.accepted_kinds?.length ? role.accepted_kinds.includes(field.kind)
    : role.kind === field.kind || role.kind === "dimension" && field.kind === "time_dimension";
  const contract = role.input_contract;
  return kind && (!role.data_type || role.data_type === field.data_type) &&
    (!role.metric_kinds?.length || role.metric_kinds.includes(field.metric_kind ?? "")) &&
    (!contract?.allowed_refs?.length || contract.allowed_refs.includes(field.ref)) &&
    (!contract?.concept || contract.concept === field.metadata?.concept) &&
    (!contract?.unit || contract.unit === field.metadata?.unit);
}

/** Date inputs can be replaced directly from the same @ list. */
export function stepFieldChoices(step: PlanStep, manifest: MethodManifest, fields: SemanticObject[], t: Translate): FieldChoice[] {
  const roles = Object.entries(manifest.roles);
  const assignedGroups = new Set(roles.flatMap(([id, role]) =>
    role.exclusive_group && values(step.bindings[id]).length ? [role.exclusive_group] : []));
  return fields.flatMap((object): FieldChoice[] => {
    const field = { ...object, distinguishByRef: mentionLabel(object, fields) !== object.title };
    const choices = roles.flatMap(([id, role]) => {
      if (!matchesRole(field, role, fields)) return [];
      const bound = values(step.bindings[id]);
      const open = !bound.length && (!role.exclusive_group || !assignedGroups.has(role.exclusive_group));
      const extend = role.multiple && Array.isArray(step.bindings[id]) && !bound.includes(field.ref);
      const replaceDate = role.kind === "time_dimension" && !role.multiple && bound.length === 1 && bound[0] !== field.ref;
      if (!open && !extend && !replaceDate) return [];
      return [{ ...field, displayLabel: bindingLabel(field, id, manifest, fields, t), input: {
        id, label: roleLabel(manifest, id, t), current: replaceDate ? fields.find(item => item.ref === bound[0])?.title : undefined,
      } }];
    });
    return choices.length ? choices : [field];
  });
}

export function instructionParts(text: string, fields: SemanticObject[], tags: FieldTag[]): Part[] {
  const choices = new Map<string, FieldTag>();
  for (const field of fields) {
    for (const label of [mentionLabel(field, fields), shortRef(field.ref)]) {
      if (!label || (label === shortRef(field.ref) && !objectForMention(label, fields))) continue;
      choices.set(label, { field, label, projected: false });
    }
  }
  for (const tag of tags) choices.set(tag.label, tag);
  const labels = [...choices.keys()].sort((a, b) => b.length - a.length);
  const result: Part[] = [];
  let offset = 0;
  for (let at = text.indexOf("@"); at >= 0; at = text.indexOf("@", offset)) {
    if (offset < at) result.push({ kind: "text", text: text.slice(offset, at) });
    const rest = text.slice(at + 1);
    const label = labels.find(key => rest.startsWith(key)
      && !/^[A-Za-z0-9_]|^\.[A-Za-z0-9_]/.test(rest.slice(key.length)));
    const word = label ?? /^[^\s@]+/.exec(rest)?.[0] ?? "";
    offset = at + 1 + word.length;
    result.push({ text: text.slice(at, offset), kind: label ? "mention" : "unknown", tag: label ? choices.get(label) : undefined });
  }
  if (offset < text.length) result.push({ kind: "text", text: text.slice(offset) });
  return result;
}

function pickedTag(picked: FieldChoice | undefined, tags: FieldTag[]): FieldTag | undefined {
  if (!picked?.input || !picked.displayLabel) return;
  return tags.find(tag => tag.label === picked.displayLabel && tag.role === picked.input!.id) ??
    { field: picked, label: picked.displayLabel, role: picked.input.id, projected: true };
}

function authoredDate(step: PlanStep, state: StepInstruction, role: string | undefined) {
  const ref = role ? step.bindings[role] : undefined;
  if (typeof ref !== "string" || Object.values(step.bindings).filter(value => values(value).includes(ref)).length !== 1) return;
  return state.tags.find(tag => !tag.projected && tag.role === role && tag.field.ref === ref);
}

export function replacingDateRole(state: StepInstruction, fields: SemanticObject[], manifest: MethodManifest,
  text: string, start: number, end: number) {
  const tail = text.slice(end);
  if (state.text.slice(0, start) !== text.slice(0, start) || !state.text.endsWith(tail)) return;
  let offset = 0;
  for (const part of instructionParts(state.text, fields, state.tags)) {
    const role = part.tag?.role;
    if (offset === start && offset + part.text.length === state.text.length - tail.length
        && role && manifest.roles[role]?.kind === "time_dimension") return role;
    offset += part.text.length;
  }
}

export function countStepInstruction(text: string, fields: SemanticObject[], state: StepInstruction, picked?: FieldChoice) {
  const added = pickedTag(picked, state.tags);
  return [...instructionParts(text, fields, added ? [...state.tags, added] : state.tags)
    .filter(part => part.kind !== "mention").map(part => part.text).join("").trim()].length;
}

function present(parts: Part[], tags: FieldTag[]) {
  return new Set(parts.flatMap(part => part.tag && tags.includes(part.tag) ? [part.tag] : []));
}

export function updateStepInstruction(step: PlanStep, state: StepInstruction, text: string, fields: SemanticObject[],
  manifest: MethodManifest, picked?: FieldChoice, inputType?: string, pickedAt?: number, replacement = false): { step: PlanStep; state: StepInstruction } {
  const previous = present(instructionParts(state.text, fields, state.tags), state.tags);
  let choice = pickedTag(picked, state.tags);
  const old = pickedAt !== undefined && choice?.role && manifest.roles[choice.role]?.kind === "time_dimension"
    ? authoredDate(step, state, choice.role) : undefined;
  let tags = choice && !state.tags.includes(choice) ? [...state.tags, choice] : state.tags;
  let parts = instructionParts(text, fields, tags);
  if (old && choice && (replacement || parts.some(part => part.tag === old))) {
    const inserted = choice;
    const authored = { ...inserted, projected: false, fieldRefIndex: old.fieldRefIndex };
    choice = authored;
    let offset = 0;
    parts = parts.flatMap(part => {
      const isInsertion = part.tag === inserted && offset === pickedAt;
      offset += part.text.length;
      if (isInsertion && !replacement) return [];
      return part.tag === old || isInsertion ? [{ ...part, text: `@${authored.label}`, tag: authored }] : [part];
    });
    tags = [...tags.filter(tag => tag !== inserted), choice];
  }
  if (choice && !manifest.roles[choice.role!]?.multiple) {
    parts = parts.filter(part => !(part.tag?.projected && part.tag.role === choice.role && part.tag !== choice));
  }
  let selected = present(parts, tags);
  if (inputType === "insertFromPaste") {
    // Pasting the title by itself does not choose a role for a shared field.
    const aliases = new Map<string, FieldTag>();
    for (const part of parts) {
      const tag = part.tag;
      if (!tag || tags.includes(tag)) continue;
      const existing = tags.filter(item => item.field.ref === tag.field.ref);
      if (existing.length && existing.every(item => item.projected)) {
        aliases.set(tag.label, { ...tag, projected: true });
      }
    }
    if (aliases.size) {
      tags = [...tags, ...aliases.values()];
      parts = instructionParts(parts.map(part => part.text).join(""), fields, tags);
    }
    const missing = [...previous].filter(tag => tag.projected && !selected.has(tag));
    if (missing.length) {
      parts = instructionParts(`${parts.map(part => part.text).join("").trimEnd()}\n\n${missing.map(tag => `@${tag.label}`).join(" ")}`, fields, tags);
    }
    selected = present(parts, tags);
  }
  const bindings = { ...step.bindings };
  for (const tag of previous) {
    if (!tag.role || selected.has(tag)) continue;
    const current = bindings[tag.role];
    const remaining = values(current).filter(ref => ref !== tag.field.ref);
    if (remaining.length === values(current).length) continue;
    if (remaining.length) bindings[tag.role] = remaining;
    else delete bindings[tag.role];
  }
  for (const tag of selected) {
    if (!tag.role || (previous.has(tag) && tag !== choice)) continue;
    const current = values(bindings[tag.role]);
    if (tag.arrayIndex !== undefined || Array.isArray(bindings[tag.role]) || manifest.roles[tag.role]?.multiple) {
      if (!current.includes(tag.field.ref)) {
        const index = tag.arrayIndex ?? current.length;
        bindings[tag.role] = [...current.slice(0, index), tag.field.ref, ...current.slice(index)];
      }
    } else if (tag === choice || !current.length) {
      bindings[tag.role] = tag.field.ref;
    }
  }
  const removed = new Set([...previous].filter(tag => tag.fieldRefIndex !== undefined && !selected.has(tag)).map(tag => tag.field.ref));
  const restored = [...selected].filter(tag => tag.fieldRefIndex !== undefined && !previous.has(tag));
  const fieldRefs = step.field_refs?.filter(ref => !removed.has(ref) ||
    parts.some(part => part.tag?.field.ref === ref) || Object.values(bindings).some(value => values(value).includes(ref)));
  for (const tag of restored) {
    if (fieldRefs && !fieldRefs.includes(tag.field.ref)) fieldRefs.splice(tag.fieldRefIndex!, 0, tag.field.ref);
  }
  const wording = parts.map(part => part.tag?.projected ? "" : part.tag ? `@${shortRef(part.tag.field.ref)}` : part.text).join("").trimEnd();
  const sources = resultSources(step.purpose);
  const purpose = (sources === null ? wording : withResultSources(wording, sources)) || null;
  const updated = { ...step, bindings, ...(fieldRefs ? { field_refs: fieldRefs } : {}), purpose,
    ...(purpose !== step.purpose ? { purpose_context: "procedure" as const } : {}) };
  return { step: updated, state: { text: parts.map(part => part.text).join(""), tags } };
}

export function changedDate(before: PlanStep, after: PlanStep, state: StepInstruction, manifest: MethodManifest,
  fields: SemanticObject[], t: Translate): DateChange | undefined {
  for (const [role, spec] of Object.entries(manifest.roles)) {
    const previous = before.bindings[role];
    const current = after.bindings[role];
    if (spec.kind !== "time_dimension" || typeof previous !== "string" || previous === current) continue;
    const tag = state.tags.find(tag => tag.role === role && tag.field.ref === previous);
    const authored = authoredDate(before, state, role);
    const removed: AuthoredDate = { body: "", positions: [] };
    if (authored) {
      for (const part of instructionParts(state.text, fields, state.tags)) {
        if (part.tag === authored) removed.positions.push(removed.body.length);
        else removed.body += part.text;
      }
    }
    return { role, label: roleLabel(manifest, role, t), previous, current: typeof current === "string" ? current : undefined,
      tag, authored: removed.positions.length ? removed : undefined };
  }
}

export function restoreDate(step: PlanStep, state: StepInstruction, change: DateChange, fields: SemanticObject[], manifest: MethodManifest, t: Translate) {
  if (step.bindings[change.role] !== change.current) return { step, state };
  const field = fields.find(item => item.ref === change.previous);
  if (!field) return { step, state };
  const label = change.tag?.label ?? bindingLabel(field, change.role, manifest, fields, t);
  const choice: FieldChoice = { ...field, displayLabel: label, input: { id: change.role, label: change.label } };
  let text = `${state.text.trimEnd()} @${label}`.trimStart();
  if (change.authored) {
    const current = state.tags.find(tag => !tag.projected && tag.role === change.role && tag.field.ref === change.current);
    text = current
      ? instructionParts(state.text, fields, state.tags).map(part => part.tag === current ? `@${label}` : part.text).join("")
      : restoreAuthoredDate(state.text, change.authored, `@${label}`);
  }
  return updateStepInstruction(step, state, text, fields, manifest, choice);
}

function restoreAuthoredDate(text: string, { body, positions }: AuthoredDate, token: string) {
  // Preserve wording typed after the deletion and keep the restored mention near its original words.
  let prefix = 0, suffix = 0;
  while (prefix < Math.min(text.length, body.length) && text[prefix] === body[prefix]) prefix++;
  while (suffix < Math.min(text.length, body.length) - prefix
    && text[text.length - 1 - suffix] === body[body.length - 1 - suffix]) suffix++;
  let result = text;
  for (const at of [...positions].reverse()) {
    const index = at <= prefix ? at : at >= body.length - suffix ? at + text.length - body.length : prefix;
    result = result.slice(0, index) + token + result.slice(index);
  }
  return result;
}
