import type { MethodManifest, PlanStep, RoleSpec, SemanticObject } from "@/lib/api";
import type { Translate } from "@/lib/i18n";
import { instructionForEditing, instructionToStore, mentionLabel, mentions, objectForMention, resultSources, withResultSources } from "./wiring";

export const STEP_INSTRUCTION_LIMIT = 3_000;

type FieldChoice = SemanticObject & { input?: { id: string; label: string }; distinguishByRef?: boolean };

function mentionedRefs(text: string | null | undefined, fields: SemanticObject[]) {
  return new Set(mentions(text).flatMap(name => {
    const field = objectForMention(name, fields);
    return field ? [field.ref] : [];
  }));
}

function boundRefs(step: PlanStep) {
  return Object.values(step.bindings).flat().filter((value): value is string => typeof value === "string");
}

/** Show selections saved by older editors in the same field as inline mentions. */
export function stepInstructionForEditing(step: PlanStep, fields: SemanticObject[]) {
  const inline = mentionedRefs(step.purpose, fields);
  const selected = new Set([...(step.field_refs ?? []), ...boundRefs(step)]);
  const extra = fields.filter(field => selected.has(field.ref) && !inline.has(field.ref))
    .map(field => `@${mentionLabel(field, fields)}`);
  const instruction = instructionForEditing(step.purpose, fields);
  return [instruction, extra.join(" ")].filter(Boolean).join("\n\n");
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

/** The same @ list can fill an open Method input, including an explicitly bound date. */
export function stepFieldChoices(step: PlanStep, manifest: MethodManifest, fields: SemanticObject[], t: Translate): FieldChoice[] {
  const roles = Object.entries(manifest.roles);
  const hasBinding = (value: unknown) => Array.isArray(value) ? value.length > 0 : !!value;
  const assignedGroups = new Set(roles.flatMap(([id, role]) =>
    role.exclusive_group && hasBinding(step.bindings[id]) ? [role.exclusive_group] : []));
  return fields.flatMap((object): FieldChoice[] => {
    const field = { ...object, distinguishByRef: mentionLabel(object, fields) !== object.title };
    const choices = roles.flatMap(([id, role], index) => {
      if (!matchesRole(field, role, fields)) return [];
      const value = step.bindings[id];
      const open = !hasBinding(value) && (!role.exclusive_group || !assignedGroups.has(role.exclusive_group));
      const extend = role.multiple && Array.isArray(value) && !value.includes(field.ref);
      if (!open && !extend) return [];
      return [{ ...field, input: { id, label: role.label ? t(role.label) : t("Input {number}", { number: index + 1 }) } }];
    });
    return choices.length ? choices : [field];
  });
}

export function updateStepInstruction(step: PlanStep, text: string, fields: SemanticObject[], manifest: MethodManifest, picked?: FieldChoice): PlanStep {
  const wording = instructionToStore(text, fields);
  const selected = mentionedRefs(wording, fields);
  const visible = new Set(fields.map(field => field.ref));
  const removed = new Set([...mentionedRefs(step.purpose, fields), ...(step.field_refs ?? []), ...boundRefs(step)]
    .filter(ref => visible.has(ref) && !selected.has(ref)));
  const bindings = { ...step.bindings };
  for (const [role, value] of Object.entries(bindings)) {
    if (typeof value === "string" && removed.has(value)) delete bindings[role];
    else if (Array.isArray(value) && value.some(ref => removed.has(ref))) {
      const rest = value.filter(ref => !removed.has(ref));
      if (rest.length) bindings[role] = rest;
      else delete bindings[role];
    }
  }
  if (picked?.input && selected.has(picked.ref)) {
    const id = picked.input.id;
    const prior = bindings[id];
    bindings[id] = manifest.roles[id].multiple ? [...new Set([...(Array.isArray(prior) ? prior : []), picked.ref])] : picked.ref;
  }
  const refs = [...selected, ...(step.field_refs ?? []).filter(ref => !visible.has(ref))];
  const sources = resultSources(step.purpose);
  return { ...step, bindings, ...(refs.length || step.field_refs ? { field_refs: refs } : {}),
    purpose: (sources === null ? wording : withResultSources(wording, sources)) || null, purpose_context: "procedure" };
}
