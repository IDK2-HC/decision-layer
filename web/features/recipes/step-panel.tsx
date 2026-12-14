"use client";

import { useState, type ReactNode } from "react";
import { Lock, Sparkles } from "lucide-react";
import { CubeLink, CubeStudioLink } from "@/components/cube-link";
import { MentionTextarea } from "@/components/mention-textarea";
import type { MethodManifest, PlanStep, Recipe, ResultHandoffPreview, SemanticObject } from "@/lib/api";
import { type Translate, useT } from "@/lib/i18n";
import { methodName } from "@/lib/method-name";
import { stepFields } from "./recipe-facts";
import { changedDate, countStepInstruction, instructionParts, replacingDateRole, restoreDate, STEP_INSTRUCTION_LIMIT, stepFieldChoices,
  stepInstructionForEditing, updateStepInstruction, type DateChange } from "./step-field-mentions";
import { queryCriteria, type QueryCriterion } from "./step-query-criteria";
import { changeResultSource } from "./step-order";
import { mentionLabel, mentions, objectForMention, readableInstruction, resultSources, stepUses, wiringOf } from "./wiring";
import s from "./step-panel.module.css";

type StepSources = {
  step: PlanStep; manifest?: MethodManifest; recipe: Recipe; methods: MethodManifest[];
};

function inputSources(step: PlanStep, recipe: Recipe, checkedHandoffs?: ResultHandoffPreview[]) {
  const plan = checkedHandoffs ?? recipe.compiled_plan?.handoffs;
  const handoffs = (plan ?? recipe.handoffs ?? []).filter(edge => step.id && edge.to_step_id === step.id);
  const checked = handoffs.map(edge => edge.from_step_id);
  const written = plan == null ? resultSources(step.purpose) ?? stepUses(step, recipe.selections) : [];
  return { handoffs, linked: [...new Set([...checked, ...written])] };
}

function stepTitle(recipe: Recipe, methods: MethodManifest[], id: string, t: Translate) {
  const index = recipe.steps.findIndex(step => step.id === id);
  const source = recipe.steps[index];
  if (!source) return t("Earlier step");
  const method = methods.find(item => item.name === source.method && (!source.method_version || source.method_version === item.version));
  return t("Step {number} · {name}", { number: index + 1, name: method?.label || methodName(source.method, t) });
}

function handoffUse(edge: ResultHandoffPreview, manifest: MethodManifest | undefined, t: Translate) {
  const param = manifest?.parameters[edge.target_input.replace(/^params\./, "")];
  const filter = edge.kind === "ranked" || !!edge.member || param?.type === "filters" || param?.type === "condition";
  const table = !filter && param?.type === "table";
  const output = /[^\w.-]/u.test(edge.output) ? edge.output : "";
  const input = param?.label || "";
  if (output && input && output !== input) {
    return t(filter ? "Uses {output} for {input} as filters" : table
      ? "Uses {output} for {input} as a table" : "Uses {output} for {input}", { output, input });
  }
  const label = output || input;
  if (!label) return t(filter ? "Narrows the query" : table ? "Provides an input table" : "Provides an analysis input");
  return t(filter ? "Uses {input} as query filters" : table ? "Uses {input} as an input table" : "Uses {input} in this step", { input: label });
}

/** Shows what the receiving step already uses and contains its only connection editor. */
function EarlierResults({ step, manifest, recipe, methods, checkedHandoffs, staleHandoffs = [], editor }: StepSources & {
  checkedHandoffs?: ResultHandoffPreview[]; staleHandoffs?: ResultHandoffPreview[]; editor?: ReactNode;
}) {
  const t = useT();
  const { handoffs, linked } = inputSources(step, recipe, checkedHandoffs);
  const stale = resultSources(step.purpose)?.length === 0 ? []
    : [...new Set(staleHandoffs.filter(edge => edge.to_step_id === step.id).map(edge => edge.from_step_id))];
  return <section className={s.block} aria-label={t("Earlier step inputs")}>
    <h3>{t("Earlier step inputs")}</h3>
    {!linked.length && !stale.length && <p className={s.hint}>{t("No earlier result")}</p>}
    {!!linked.length && <ul className={s.uses} aria-label={t("Earlier results it uses")}>
      {linked.map(id => {
        const uses = [...new Set(handoffs.filter(edge => edge.from_step_id === id).map(edge => handoffUse(edge, manifest, t)))];
        return <li key={id}>
          <strong>{stepTitle(recipe, methods, id, t)}</strong>
          {uses.length ? uses.map(use => <p key={use}>{use}</p>) : <p>{t("Check what this step takes from this result")}</p>}
        </li>;
      })}
    </ul>}
    {stale.length > 0 && <p className={s.hint} role="status">
      {t("Previous check · needs rechecking")} · {stale.map(id => stepTitle(recipe, methods, id, t)).join(" · ")}
    </p>}
    {editor}
  </section>;
}

/** The receiving instruction owns its earlier-result references. */
export function StepPanel({ step, stepIndex, manifest, recipe, methods, objects, catalogReady, evidenceStep, periods, checkedHandoffs, staleHandoffs, needsReview, onRecipeChange, onPendingMention }: StepSources & {
  stepIndex: number; manifest: MethodManifest; objects: SemanticObject[]; evidenceStep?: PlanStep; periods?: Record<string, string>;
  checkedHandoffs?: ResultHandoffPreview[]; staleHandoffs?: ResultHandoffPreview[]; catalogReady: boolean;
  needsReview?: boolean; onRecipeChange?: (recipe: Recipe) => void;
  onPendingMention?: (pending: boolean) => void;
}) {
  const t = useT();
  const fields = objects.filter(object => object.public !== false);
  const [editedInstruction, setEditedInstruction] = useState<ReturnType<typeof updateStepInstruction>>();
  const [dateChange, setDateChange] = useState<DateChange>();
  const working = editedInstruction && editedInstruction.step.purpose === step.purpose
    && JSON.stringify(editedInstruction.step.bindings) === JSON.stringify(step.bindings)
    && JSON.stringify(editedInstruction.step.field_refs) === JSON.stringify(step.field_refs) ? editedInstruction : undefined;
  const instruction = working?.state ?? stepInstructionForEditing(step, fields, manifest, t);
  const editableInstruction = !!onRecipeChange && catalogReady && (!!working
    || mentions(step.purpose).every(name => objectForMention(name, fields)));
  const { linked } = inputSources(step, recipe, checkedHandoffs);
  const earlier = recipe.steps.slice(0, stepIndex).filter(item => item.id);
  const added = earlier.filter(item => !linked.includes(item.id!));

  const displayedStep = evidenceStep ?? step;
  const fieldEvidence = stepFields(displayedStep, manifest, recipe, objects, catalogReady);
  const criteria = queryCriteria(displayedStep, manifest, recipe, fieldEvidence, periods, t);

  function updateStep(updated: PlanStep) {
    onRecipeChange?.({ ...recipe, steps: recipe.steps.map((item, index) => index === stepIndex ? updated : item) });
  }

  function editInstruction(updated: ReturnType<typeof updateStepInstruction>, undo = false) {
    const change = changedDate(step, updated.step, instruction, manifest, fields, t);
    if (undo || change) setDateChange(undo ? undefined : change);
    setEditedInstruction(updated);
    if (JSON.stringify(updated.step) !== JSON.stringify(step)) updateStep(updated.step);
  }

  function editSource(option: string) {
    if (!option) return;
    const [action, id, replacement] = option.split(":");
    const validNew = (key: string) => added.some(item => item.id === key);
    if (action === "add" && validNew(id)) {
      updateStep({ ...changeResultSource(step, linked, recipe.selections, null, id), purpose_context: "procedure" });
    } else if (linked.includes(id) && (action === "disconnect" || (action === "change" && validNew(replacement)))) {
      updateStep({ ...changeResultSource(step, linked, recipe.selections, id, replacement), purpose_context: "procedure" });
    }
  }

  return <section className={s.root} aria-label={t("Step setup")}>
    {manifest.description && <p className={s.description}>{manifest.description}</p>}
    {!onRecipeChange && <p className={s.hint}>{t("You can view this step. To change it, ask for team edit access.")}</p>}
    <div className={s.block} data-recipe-field={`steps[${stepIndex}].purpose`}>
      <h3>{t("What this step does")}</h3>
      {editableInstruction ? <MentionTextarea label={t("What this step does")} rows={4} maxLength={STEP_INSTRUCTION_LIMIT}
        objects={stepFieldChoices(step, manifest, fields, t)}
        value={instruction.text}
        placeholder={t("e.g. Choose products worth discussing, then break down the change by @customer.")}
        mentionText={field => field.displayLabel ?? mentionLabel(field, fields)}
        segments={text => instructionParts(text, fields, instruction.tags)}
        onChange={(text, inputType) => editInstruction(updateStepInstruction(step, instruction, text, fields, manifest, undefined, inputType))}
        onPickMention={(field, text, at, replacement) => editInstruction(updateStepInstruction(step, instruction, text, fields, manifest, field, undefined, at, replacement))}
        replaceMention={(text, start, end) => {
          const role = replacingDateRole(instruction, fields, manifest, text, start, end);
          return role ? field => field.input?.id === role : undefined;
        }}
        onPendingMention={onPendingMention}
        countText={(text, field) => countStepInstruction(text, fields, instruction, field)} />
        : <p className={s.description}>{readableInstruction(step.purpose, fields)}</p>}
      {editableInstruction && <p className={s.hint}>{t("Use @ for fields. Describe the period and how to use any earlier results.")}</p>}
      {editableInstruction && dateChange && step.bindings[dateChange.role] === dateChange.current && <div className={s.dateChange}>
        <span role="status">{dateChange.label} · {fields.find(field => field.ref === dateChange.previous)?.title} → {fields.find(field => field.ref === dateChange.current)?.title ?? t("Needs binding")}</span>
        <button type="button" aria-label={t("Undo change to {role}", { role: dateChange.label })}
          onClick={() => editInstruction(restoreDate(step, instruction, dateChange, fields, manifest, t), true)}>{t("Undo")}</button>
      </div>}
      {onRecipeChange && fieldEvidence.unavailable > 0 && <p className={s.notice} role="alert">
        {t("{count} field references are unavailable.", { count: fieldEvidence.unavailable })}
      </p>}
      {onRecipeChange && criteria.length > 0 && <QueryDates criteria={criteria} compact />}
    </div>
    <EarlierResults step={step} manifest={manifest} recipe={recipe} methods={methods} checkedHandoffs={checkedHandoffs} staleHandoffs={staleHandoffs}
      editor={onRecipeChange && (added.length > 0 || linked.length > 0) ? <label className={s.sourceControl}>
        {t(linked.length > 0 ? "Manage earlier results" : "Use an earlier result")}
        <select className={s.add} value="" onChange={event => editSource(event.target.value)}>
          <option value="">{t(linked.length > 0 ? "Choose an action" : "Choose an earlier step")}</option>
          {!!added.length && <optgroup label={t("Add result source")}>
            {added.map(source => <option key={source.id} value={`add:${source.id}`}>{stepTitle(recipe, methods, source.id!, t)}</option>)}
          </optgroup>}
          {!!added.length && !!linked.length && <optgroup label={t("Change source step")}>
            {linked.flatMap(previous => added.map(next => <option key={`${previous}:${next.id}`} value={`change:${previous}:${next.id}`}>
              {t("Change {from} to {to}", { from: stepTitle(recipe, methods, previous, t), to: stepTitle(recipe, methods, next.id!, t) })}
            </option>))}
          </optgroup>}
          {!!linked.length && <optgroup label={t("Disconnect")}>
            {linked.map(id => <option key={id} value={`disconnect:${id}`}>{t("Disconnect {name}", { name: stepTitle(recipe, methods, id, t) })}</option>)}
          </optgroup>}
        </select>
      </label> : undefined} />
    {!onRecipeChange && <StepMetricNote step={displayedStep} manifest={manifest} recipe={recipe} objects={objects} catalogReady={catalogReady} periods={periods} />}
    {needsReview && <p className={s.hint} role="status">{t("Inputs changed. Check this step again.")}</p>}
  </section>;
}

/** Saved Recipe evidence retains the legacy wiring indicator where applicable. */
export function StepWiringNote({ step, manifest, recipe, methods }: StepSources) {
  const t = useT();
  const wiring = recipe.authoring === "natural" ? null : wiringOf(step, manifest, recipe);
  return <>
    {wiring && <div className={s.note}>
      <p className={`${s.noteState} ${s[wiring]}`}>{wiring === "fixed" ? <Lock size={13} aria-hidden="true" /> : <Sparkles size={13} aria-hidden="true" />}
        {t(wiring === "agent" ? "The AI connects the inputs at run time" : wiring === "partial" ? "Partly fixed · the AI fills the rest" : "Fixed inputs")}
      </p>
    </div>}
    <EarlierResults step={step} manifest={manifest} recipe={recipe} methods={methods} />
  </>;
}

function FieldGroup({ label, fields, unbound, authored }: {
  label: string; fields: SemanticObject[]; unbound?: Set<string>; authored?: boolean;
}) {
  const t = useT();
  if (!fields.length) return null;
  return <div className={s.fieldGroup}>
    <h4>{label}</h4>
    <ul className={s.chips} aria-label={label}>{fields.map(field => <li key={field.ref}>
      {authored && <span className={s.mentionMark} aria-hidden="true">@</span>}
      <CubeLink semanticRef={field.ref}>{field.title}</CubeLink>
      {unbound?.has(field.ref) && <small className={s.hint}> · {t("Needs binding")}</small>}
    </li>)}</ul>
  </div>;
}

function QueryDates({ criteria, compact }: { criteria: QueryCriterion[]; compact?: boolean }) {
  const t = useT();
  const dates = criteria.length ? <ul className={s.criteria}>
      {criteria.map(({ id, label, period, boundDates, candidates, needsDate }) => <li key={id}>
        <strong>{label}</strong>
        {period && period !== label && <p>{period}</p>}
        {!!boundDates.length && <p>{t("Bound date fields · {dates}", { dates: boundDates.join(", ") })}</p>}
        {(candidates.length > 0 || needsDate) && <p className={s.hint}>{candidates.length > 0
          ? t("Date basis needs checking · {dates}", { dates: candidates.join(", ") }) : t("Date basis needs checking")}</p>}
      </li>)}
    </ul> : <p className={s.hint}>{t("No query dates are declared")}</p>;
  if (compact) return <details className={s.dateDetails}>
    <summary>{t("Query criteria and dates")}</summary>
    {dates}
  </details>;
  return <section className={s.block} aria-label={t("Query criteria and dates")}>
    <h3>{t("Query criteria and dates")}</h3>
    {dates}
  </section>;
}

/** The selected step’s governed fields and query-time evidence. */
export function StepMetricNote({ step, manifest, recipe, objects, catalogReady, periods }: {
  step: PlanStep; manifest?: MethodManifest; recipe: Recipe; objects: SemanticObject[]; catalogReady: boolean;
  periods?: Record<string, string>;
}) {
  const t = useT();
  const evidence = stepFields(step, manifest, recipe, objects, catalogReady);
  const { atRunTime, needsBinding, unavailable, mentionedFields, unboundMentions, additionalFields } = evidence;
  const criteria = queryCriteria(step, manifest, recipe, evidence, periods, t);
  return <>
    <section className={s.block} aria-label={t("Data for this step")}>
      <header className={s.fieldsHeading}><h3>{t("Data for this step")}</h3>{(mentionedFields.length > 0 || additionalFields.length > 0) && <CubeStudioLink />}</header>
      <FieldGroup label={t("Named with @ in the instruction")} fields={mentionedFields} unbound={unboundMentions} authored />
      <FieldGroup label={t("Also used by the analysis tool")} fields={additionalFields} />
      {!mentionedFields.length && !additionalFields.length && !atRunTime && !needsBinding && unavailable === 0 && <p className={s.hint}>{t("No catalog fields recorded")}</p>}
      {needsBinding && <p className={s.hint}>{t("Needs binding")}</p>}
      {atRunTime && <p className={s.hint}>{t("Selected at run time")}</p>}
      {unavailable > 0 && <p className={s.notice} role="alert">{t("{count} field references are unavailable.", { count: unavailable })}</p>}
    </section>
    <QueryDates criteria={criteria} />
  </>;
}
