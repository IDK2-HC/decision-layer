"use client";

import { Lock, Sparkles } from "lucide-react";
import { CubeLink, CubeStudioLink } from "@/components/cube-link";
import { MentionTextarea } from "@/components/mention-textarea";
import type { MethodManifest, PlanStep, Recipe, RecipeCompileResult, ResultHandoffPreview, SemanticObject } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { methodName } from "@/lib/method-name";
import { stepFields } from "./recipe-facts";
import { catalogMentionChoices, contract, instructionForEditing, instructionSegments, instructionToStore, mentionLabel, resultSources, stepUses, wiringOf, withResultSources } from "./wiring";
import s from "./step-panel.module.css";

/** The receiving instruction owns its earlier-result references. */
export function StepPanel({ step, stepIndex, manifest, recipe, methods, objects, catalogReady, evidenceStep, periods, staleHandoffs = [], onRecipeChange }: {
  step: PlanStep; stepIndex: number; manifest: MethodManifest; recipe: Recipe; methods: MethodManifest[]; objects: SemanticObject[];
  evidenceStep?: PlanStep; periods?: Record<string, string>; staleHandoffs?: ResultHandoffPreview[];
  catalogReady: boolean; onRecipeChange: (recipe: Recipe) => void;
}) {
  const t = useT();
  const fields = objects.filter(object => object.public !== false);
  const choices = catalogMentionChoices(fields);
  const sources = resultSources(step.purpose);
  const handoffs = step.id ? (recipe.compiled_plan?.handoffs ?? recipe.handoffs ?? [])
    .filter(handoff => handoff.to_step_id === step.id) : [];
  const linked = [...new Set([...(sources ?? stepUses(step, recipe.selections)), ...handoffs.map(edge => edge.from_step_id)])];
  const priorEdges = staleHandoffs.filter(edge => edge.to_step_id === step.id);
  const titleFor = (id: string) => {
    const index = recipe.steps.findIndex(item => item.id === id);
    const source = recipe.steps[index];
    const method = methods.find(item => item.name === source?.method && (!source.method_version || item.version === source.method_version));
    return { index, name: method?.label || (source ? methodName(source.method, t) : id) };
  };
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
    </div>
    <div className={s.block}>
      <h3>{t("Earlier step inputs")}</h3>
      {!linked.length && (sources?.length === 0 || !priorEdges.length) && <p className={s.hint}>{t("No earlier result")}</p>}
      {!!linked.length && <ul className={s.uses} aria-label={t("Earlier results it uses")}>
        {linked.map(id => {
          const { index, name } = titleFor(id);
          const labels = [...new Set(handoffs.filter(edge => edge.from_step_id === id).map(edge =>
            edge.kind === "ranked" || edge.member || manifest.parameters[edge.target_input]?.type === "filters"
              ? t("Planned filter transfer") : edge.kind === "port" ? t("Planned table transfer") : t("Unconfirmed link")))];
          const edges = handoffs.filter(edge => edge.from_step_id === id);
          return <li key={id}><span className={s.number}>{index >= 0 ? index + 1 : "?"}</span>
            <div>{name} · {labels.length ? labels.join(" · ") : t("Unconfirmed link")}
              {edges.length > 0 && <details><summary>{t("Output and receiving slot")}</summary>
                <ul>{edges.map(edge => <li key={edge.target_input}>
                  {edge.output} → {manifest.parameters[edge.target_input]?.label || edge.target_input}
                </li>)}</ul>
              </details>}
            </div></li>;
        })}
      </ul>}
      {!!priorEdges.length && <details>
        <summary>{t("Previous check · needs rechecking")}</summary>
        <ul>{[...new Set(priorEdges.map(edge => edge.from_step_id))].map(id =>
          <li key={id}>{titleFor(id).name}</li>)}</ul>
      </details>}
      {!!earlier.length && <label>{t("Use an earlier result")} <select className={s.add} value="" onChange={event => {
        if (event.target.value) replaceInstruction(withResultSources(step.purpose, [...linked, event.target.value]), false);
      }}>
        <option value="">{t("Choose an earlier step")}</option>
        {earlier.map(source => <option key={source.id!} value={source.id!}>{methods.find(method => method.name === source.method)?.label || methodName(source.method, t)}</option>)}
      </select></label>}
    </div>
    <StepMetricNote step={evidenceStep ?? step} manifest={manifest} recipe={recipe} objects={objects} catalogReady={catalogReady} periods={periods} />
  </section>;
}

/** Read-only: who sets the step's inputs and which earlier results it uses. */
export function StepWiringNote({ step, manifest, recipe, methods }: {
  step: PlanStep; manifest?: MethodManifest; recipe: Recipe; methods: MethodManifest[];
}) {
  const t = useT();
  const wiring = wiringOf(step, manifest, recipe);
  const sources = resultSources(step.purpose);
  const plan = recipe.compiled_plan?.handoffs;
  const planned = (plan ?? recipe.handoffs ?? [])
    .filter(handoff => handoff.to_step_id === step.id).map(handoff => handoff.from_step_id);
  const ids = plan == null ? [...(sources ?? stepUses(step, recipe.selections)), ...planned] : planned;
  const uses = [...new Set(ids)].map(id => {
    const index = recipe.steps.findIndex(item => item.id === id);
    const method = methods.find(item => item.name === recipe.steps[index]?.method);
    return `${t("Step {number}", { number: index + 1 })} · ${method?.label || (recipe.steps[index] ? methodName(recipe.steps[index].method, t) : id)}`;
  });
  if (recipe.authoring === "natural") return !uses.length && (plan != null || sources?.length === 0) ? <p className={s.hint}>{t("No earlier result")}</p>
    : uses.length > 0 ? <p className={s.hint}>{t("Earlier results it uses")} · {uses.join(" · ")}</p> : null;
  if (!wiring) return null;
  return <div className={s.note}>
    <p className={`${s.noteState} ${s[wiring]}`}>{wiring === "fixed" ? <Lock size={13} aria-hidden="true" /> : <Sparkles size={13} aria-hidden="true" />}
      {t(wiring === "agent" ? "The AI connects the inputs at run time" : wiring === "partial" ? "Partly fixed · the AI fills the rest" : "Fixed inputs")}</p>
    {uses.length > 0 && <p className={s.hint}>{t("Uses")}: {uses.join(", ")}</p>}
  </div>;
}

/** The selected step’s visible semantic fields. */
export function StepMetricNote({ step, manifest, recipe, objects, catalogReady, periods }: {
  step: PlanStep; manifest?: MethodManifest; recipe: Recipe; objects: SemanticObject[]; catalogReady: boolean;
  periods?: NonNullable<NonNullable<RecipeCompileResult["plan"]>["steps"]>[number]["periods"];
}) {
  const t = useT();
  const { atRunTime, needsBinding, unavailable, fields, evidence, inputs } = stepFields(step, manifest, recipe, objects, catalogReady);
  const roles = Object.entries(manifest?.roles ?? {}).filter(([, role]) => !!role.input_contract);
  const byRef = new Map(objects.filter(object => object.public !== false).map(object => [object.ref, object]));
  return <section className={s.cubeFields} aria-label={t("Data for this step")}>
    <header className={s.fieldsHeading}><h3>{t("Data for this step")}</h3>{fields.length > 0 && <CubeStudioLink />}</header>
    {fields.length > 0 && <ul>{fields.map(field => {
      const item = evidence.get(field.ref)!;
      const sources = [item.mentioned && t("Mentioned with @"), item.bound && t("Method binding"),
        item.option && t("Step setting"), item.mentioned && !item.bound && !item.option && t("Needs binding"), (item.date ? t("Date field") : item.dateCandidate && t("Catalog date candidate"))].filter(Boolean);
      return <li key={field.ref}>
        <CubeLink semanticRef={field.ref}>{field.title}</CubeLink>
        {sources.length > 0 && <small className={s.hint}> · {sources.join(" · ")}</small>}
      </li>;
    })}</ul>}
    {!fields.length && !atRunTime && !needsBinding && unavailable === 0 && <p className={s.hint}>{t("No catalog fields recorded")}</p>}
    {needsBinding && <p className={s.hint}>{t("Needs binding")}</p>}
    {atRunTime && <p className={s.hint}>{t("Selected at run time")}</p>}
    {unavailable > 0 && <p className={s.notice} role="alert">{t("{count} field references are unavailable.", { count: unavailable })}</p>}
    {(inputs.length > 0 || roles.length > 0 || Object.keys(periods ?? {}).length > 0 || recipe.evaluation_week || recipe.default_scope?.date_range) &&
      <details>
        <summary>{t("Input contracts and period")}</summary>
        <ul>
          {inputs.map(({ name, spec, dateRefs, dateCandidates, period }) => <li key={name}>
            {name} · {t("Catalog query")}
            {spec.input_contract && <> · {t(spec.input_contract.grain === "entity" ? "Entity grain" : "Aggregate grain")}
              {" · "}{t("Keys")} {spec.input_contract.keys.join(", ")} · {spec.input_contract.reason}</>}
            {spec.period_parameter && <> · {t("Period")} {periods?.[spec.period_parameter] ?? (typeof period === "string" ? period : t("Run period"))}</>}
            {dateRefs.length > 0 && <> · {t("Date field")} {dateRefs.map(ref => byRef.get(ref)?.title).join(", ")}</>}
            {dateCandidates.length > 0 && <> · {t("Catalog date candidate")} {dateCandidates.map(ref => byRef.get(ref)?.title).join(", ")}</>}
          </li>)}
          {roles.map(([name, role]) => {
            const rule = role.input_contract!;
            return <li key={name}>{role.label || name} · {[rule.concept, rule.unit, rule.reason].filter(Boolean).join(" · ")}
              {rule.allowed_refs?.some(ref => byRef.has(ref)) && <ul>{rule.allowed_refs.filter(ref => byRef.has(ref)).map(ref =>
                <li key={ref}><CubeLink semanticRef={ref}>{ref}</CubeLink> · {rule.fixed_reason}</li>)}</ul>}
            </li>;
          })}
          {Object.entries(periods ?? {}).map(([period, value]) => <li key={period}>{t("Checked period")} · {value}</li>)}
          {!Object.keys(periods ?? {}).length && recipe.evaluation_week && <li>{t("Period determined from the evaluation date")}</li>}
          {!Object.keys(periods ?? {}).length && recipe.default_scope?.date_range && <li>{t("Default date range")} · {recipe.default_scope.date_range.join(" – ")}</li>}
        </ul>
      </details>}
  </section>;
}
