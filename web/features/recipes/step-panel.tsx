"use client";

import { Lock, Sparkles } from "lucide-react";
import { CubeLink, CubeStudioLink } from "@/components/cube-link";
import { MentionTextarea } from "@/components/mention-textarea";
import type { MethodManifest, PlanStep, Recipe, SemanticObject } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { methodName } from "@/lib/method-name";
import { stepFields } from "./recipe-facts";
import { catalogMentionChoices, contract, instructionForEditing, instructionSegments, instructionToStore, mentionLabel, resultSources, stepUses, wiringOf, withResultSources } from "./wiring";
import s from "./step-panel.module.css";

/** The receiving instruction owns its earlier-result references. */
export function StepPanel({ step, stepIndex, manifest, recipe, methods, objects, catalogReady, onRecipeChange }: {
  step: PlanStep; stepIndex: number; manifest: MethodManifest; recipe: Recipe; methods: MethodManifest[]; objects: SemanticObject[];
  catalogReady: boolean; onRecipeChange: (recipe: Recipe) => void;
}) {
  const t = useT();
  const fields = objects.filter(object => object.public !== false);
  const choices = catalogMentionChoices(fields);
  const sources = resultSources(step.purpose);
  const linked = sources ?? [...new Set((recipe.handoffs ?? recipe.compiled_plan?.handoffs ?? [])
    .filter(handoff => handoff.to_step_id === step.id).map(handoff => handoff.from_step_id))];
  function replaceInstruction(purpose: string | null, clearInputs: boolean) {
    const updated = { ...step, ...(clearInputs ? { bindings: {}, params: {} } : {}), purpose, purpose_context: "procedure" as const };
    onRecipeChange({ ...recipe, steps: recipe.steps.map((item, index) => index === stepIndex ? updated : item) });
  }
  function setInstruction(text: string) {
    const wording = instructionToStore(text, fields);
    replaceInstruction((sources === null ? wording : withResultSources(wording, sources)) || null, true);
  }

  const earlier = recipe.steps.slice(0, stepIndex).filter(step => step.id && !linked.includes(step.id));

  return <section className={s.root} aria-label={t("Step setup")}>
    {manifest.description && <p className={s.description}>{manifest.description}</p>}
    <div className={s.block} data-recipe-field={`steps[${stepIndex}].purpose`}>
      <h3>{t("What this step does")}</h3>
      <MentionTextarea label={t("What this step does")} rows={3} maxLength={600 - (sources === null ? 0 : withResultSources("", sources).length + 1)} objects={choices}
        value={instructionForEditing(step.purpose, fields)} mentionText={object => object.kind === "model" ? object.title : mentionLabel(object, fields)}
        placeholder={t("e.g. Choose products worth discussing, then break down the change by @customer.")}
        onChange={setInstruction} segments={text => instructionSegments(text, fields, choices.filter(choice => choice.kind === "model"))} />
      <p className={s.hint}>{t("Use @ for fields. Describe the period and how to use any earlier results.")}</p>
      {sources?.length === 0 && <p className={s.hint}>{t("No earlier result")}</p>}
      {!!linked.length && <ul className={s.uses} aria-label={t("Earlier results it uses")}>
        {linked.map(id => {
          const index = recipe.steps.findIndex(item => item.id === id);
          const source = recipe.steps[index];
          const method = methods.find(item => item.name === source?.method);
          return <li key={id}><span className={s.number}>{index >= 0 ? index + 1 : "?"}</span>
            <span>{method?.label || (source ? methodName(source.method, t) : id)}</span></li>;
        })}
      </ul>}
      {!!earlier.length && <label>{t("Use an earlier result")} <select className={s.add} value="" onChange={event => {
        if (event.target.value) replaceInstruction(withResultSources(step.purpose, [...linked, event.target.value]), false);
      }}>
        <option value="">{t("Choose an earlier step")}</option>
        {earlier.map(source => <option key={source.id!} value={source.id!}>{methods.find(method => method.name === source.method)?.label || methodName(source.method, t)}</option>)}
      </select></label>}
    </div>
    <StepMetricNote step={step} manifest={manifest} recipe={recipe} objects={objects} catalogReady={catalogReady} />
  </section>;
}

/** Read-only: who sets the step's inputs and which earlier results it uses. */
export function StepWiringNote({ step, manifest, recipe, methods }: {
  step: PlanStep; manifest?: MethodManifest; recipe: Recipe; methods: MethodManifest[];
}) {
  const t = useT();
  const wiring = wiringOf(step, manifest, recipe);
  const sources = resultSources(step.purpose);
  const planned = (recipe.handoffs ?? recipe.compiled_plan?.handoffs ?? [])
    .filter(handoff => handoff.to_step_id === step.id).map(handoff => handoff.from_step_id);
  const uses = [...new Set(sources ?? [...stepUses(step, recipe.selections), ...planned])].map(id => {
    const index = recipe.steps.findIndex(item => item.id === id);
    const method = methods.find(item => item.name === recipe.steps[index]?.method);
    return `${t("Step {number}", { number: index + 1 })} · ${method?.label || (recipe.steps[index] ? methodName(recipe.steps[index].method, t) : id)}`;
  });
  if (recipe.authoring === "natural") return sources?.length === 0 ? <p className={s.hint}>{t("No earlier result")}</p>
    : uses.length > 0 ? <p className={s.hint}>{t("Earlier results it uses")} · {uses.join(" · ")}</p> : null;
  if (!wiring) return null;
  return <div className={s.note}>
    <p className={`${s.noteState} ${s[wiring]}`}>{wiring === "fixed" ? <Lock size={13} aria-hidden="true" /> : <Sparkles size={13} aria-hidden="true" />}
      {t(wiring === "agent" ? "The AI connects the inputs at run time" : wiring === "partial" ? "Partly fixed · the AI fills the rest" : "Fixed inputs")}</p>
    {uses.length > 0 && <p className={s.hint}>{t("Uses")}: {uses.join(", ")}</p>}
  </div>;
}

/** The selected step’s visible semantic fields. */
export function StepMetricNote({ step, manifest, recipe, objects, catalogReady }: {
  step: PlanStep; manifest?: MethodManifest; recipe: Recipe; objects: SemanticObject[]; catalogReady: boolean;
}) {
  const t = useT();
  const { atRunTime, unavailable, fields } = stepFields(step, manifest, recipe, objects, catalogReady);
  if (!atRunTime && !unavailable.length && !fields.length) return null;
  return <section className={s.cubeFields} aria-label={t("Data for this step")}>
    <header className={s.fieldsHeading}><h3>{t("Data for this step")}</h3>{fields.length > 0 && <CubeStudioLink />}</header>
    {fields.length > 0 && <ul>{fields.map(field => <li key={field.ref}>
      <CubeLink semanticRef={field.ref}>{field.title}</CubeLink>
    </li>)}</ul>}
    {atRunTime && <p className={s.hint}>{t("Selected at run time")}</p>}
    {unavailable.length > 0 && <p className={s.notice} role="alert">{t("This step refers to unavailable fields: {fields}.", { fields: unavailable.join(" · ") })}</p>}
  </section>;
}
