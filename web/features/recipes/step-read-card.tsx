"use client";

import { CubeLink, CubeStudioLink } from "@/components/cube-link";
import mentionStyles from "@/components/semantic-picker.module.css";
import type { MethodManifest, PlanStep, Recipe, SemanticObject } from "@/lib/api";
import { type Translate, useT } from "@/lib/i18n";
import { stepFields } from "./recipe-facts";
import { instructionParts, stepInstructionForEditing, stepMentionFields } from "./step-field-mentions";
import { StepWiringNote } from "./step-panel";
import { queryCriteria } from "./step-query-criteria";
import s from "./step-panel.module.css";

type StepEvidence = ReturnType<typeof stepFields>;
type DateRow = { label: string; periods: Set<string>; dates: SemanticObject[]; unknown?: string };

function cubeModel(field: SemanticObject, t: Translate) {
  const key = field.ref.slice(0, field.ref.lastIndexOf("/"));
  const name = key.split("/").at(-1);
  const models = field.metadata?.catalog_models;
  const model = Array.isArray(models) ? models.find(item => item?.name === name) : undefined;
  const title = model?.title;
  return { key, title: typeof title === "string" && title.trim() && title !== name ? title : t("Cube data source") };
}

function readDateRows(step: PlanStep, manifest: MethodManifest | undefined, recipe: Recipe,
  evidence: StepEvidence, methods: MethodManifest[], t: Translate) {
  const recipeUsesWeek = recipe.steps.some(item => methods.some(method => method.name === item.method
    && (!item.method_version || item.method_version === method.version)
    && Object.values(method.data_inputs ?? {}).some(table => table.whole_period === "week")));
  const criteria = queryCriteria(step, manifest, recipe, evidence, undefined, t, recipeUsesWeek);
  const byRef = new Map(evidence.fields.map(field => [field.ref, field]));
  const rows = new Map<string, DateRow>();
  const displayedDates = new Set<string>();
  const calculationPeriods = new Set<string>();
  const matched = manifest?.require_matched_comparison && !evidence.inputs.length
    && evidence.stepDates.boundDateRefs.length === 1;
  if (matched) {
    const [ref] = evidence.stepDates.boundDateRefs;
    const date = byRef.get(ref);
    if (date) {
      displayedDates.add(ref);
      rows.set(ref, { label: cubeModel(date, t).title, dates: [date], periods: new Set([
        t(recipeUsesWeek ? "Evaluation week" : "Analysis period"),
        ...criteria.flatMap(row => row.period ? [row.period] : []),
      ]) });
      return { rows, displayedDates, calculationPeriods };
    }
  }
  for (const item of criteria) {
    if (item.id.startsWith("period:")) {
      calculationPeriods.add(item.period ?? item.label);
      continue;
    }
    const refs = item.boundDateRefs.filter(ref => byRef.has(ref));
    const dates = refs.map(ref => byRef.get(ref)!);
    const key = refs.length ? refs.sort().join(" ") : item.id;
    if (dates.length) refs.forEach(ref => displayedDates.add(ref));
    const source = refs.length === 1 ? cubeModel(byRef.get(refs[0])!, t).title
      : item.id === "step-dates" && refs.length > 1 ? "" : item.label;
    const row = rows.get(key) ?? { label: source, periods: new Set<string>(), dates };
    if (item.period && item.period !== row.label) row.periods.add(item.period);
    if (item.needsDate || item.candidates.length) row.unknown = item.candidates.length
      ? t("Date basis needs checking · {dates}", { dates: item.candidates.join(", ") }) : t("Date basis needs checking");
    rows.set(key, row);
  }
  return { rows, displayedDates, calculationPeriods };
}

function FieldSources({ fields, evidence }: { fields: SemanticObject[]; evidence: StepEvidence }) {
  const t = useT();
  const groups = new Map<string, { title: string; fields: SemanticObject[] }>();
  for (const field of fields) {
    const { key, title } = cubeModel(field, t);
    const group = groups.get(key) ?? { title, fields: [] };
    group.fields.push(field);
    groups.set(key, group);
  }
  if (!groups.size && !evidence.atRunTime && !evidence.needsBinding && !evidence.unavailable) return null;
  return <section className={s.block} aria-label={t("Data for this step")}>
    <header className={s.fieldsHeading}><h3>{t("Data for this step")}</h3>{groups.size > 0 && <CubeStudioLink className={s.readStudio} />}</header>
    {[...groups].map(([key, group]) => <div className={s.readSource} key={key}>
      <h4>{group.title}</h4>
      <ul className={s.readFields}>
        {stepMentionFields(group.fields, t).map(field => {
          const roleLabels = [...(evidence.bindingLabels.get(field.ref) ?? [])].filter(label => label !== field.title);
          const kind = t(field.kind === "measure" ? "Metric" : field.kind === "time_dimension" ? "Date field" : "Dimension");
          return <li key={field.ref}>
            <CubeLink className={s.readField} semanticRef={field.ref}>{field.title}</CubeLink>
            <span>{roleLabels.length ? roleLabels.map(label => t(label)).join(" · ") : kind}</span>
          </li>;
        })}
      </ul>
    </div>)}
    {evidence.needsBinding && <p className={s.hint}>{t("Needs binding")}</p>}
    {evidence.atRunTime && <p className={s.hint}>{t("Selected at run time")}</p>}
    {evidence.unavailable > 0 && <p className={s.notice} role="alert">{t("{count} field references are unavailable.", { count: evidence.unavailable })}</p>}
  </section>;
}

export function StepReadCard({ step, manifest, recipe, methods, objects, catalogReady, fallback }: {
  step: PlanStep; manifest?: MethodManifest; recipe: Recipe; methods: MethodManifest[];
  objects: SemanticObject[]; catalogReady: boolean; fallback?: string;
}) {
  const t = useT();
  const mentionFields = stepMentionFields(objects.filter(object => object.public !== false), t);
  const purpose = stepInstructionForEditing(step, mentionFields, t, true);
  const evidence = stepFields(step, manifest, recipe, objects, catalogReady);
  const { rows, displayedDates, calculationPeriods } = readDateRows(step, manifest, recipe, evidence, methods, t);
  const queries = evidence.inputs.length > 0 || evidence.stepDates.boundDateRefs.length > 0 || manifest?.agent_executable;
  const dataFields = evidence.fields.filter(field => !queries || !displayedDates.has(field.ref));
  return <div className={s.readCard}>
    <p className={s.instructionText}>{purpose.text ? instructionParts(purpose.text, mentionFields, purpose.tags).map((part, index) =>
      part.kind === "mention" ? <mark key={index} className={mentionStyles.tag}>{part.text}</mark> : part.text) : fallback}</p>
    {recipe.mode === "pipeline" && <>
      <StepWiringNote step={step} manifest={manifest} recipe={recipe} methods={methods} />
      <FieldSources evidence={evidence} fields={dataFields} />
      {queries && rows.size > 0 && <section className={s.block} aria-label={t("Query criteria and dates")}>
        <header className={s.fieldsHeading}><h3>{t("Query criteria and dates")}</h3>
          {!dataFields.length && displayedDates.size > 0 && <CubeStudioLink className={s.readStudio} />}
        </header>
        <ul className={`${s.criteria} ${s.readCriteria}`}>
          {[...rows].map(([key, row]) => <li key={key}>
            {row.label && <strong>{row.label}</strong>}
            {(row.periods.size > 0 || row.dates.length > 0) && <dl className={s.readDate}>
              {row.periods.size > 0 && <><dt>{t("Query period")}</dt><dd>{[...row.periods].join(" · ")}</dd></>}
              {row.dates.length > 0 && <><dt>{t("Date basis")}</dt><dd>{row.dates.map(date =>
                <CubeLink semanticRef={date.ref} key={date.ref}>{date.title}</CubeLink>)}</dd></>}
            </dl>}
            {row.unknown && <p className={s.hint}>{row.unknown}</p>}
          </li>)}
        </ul>
      </section>}
      {calculationPeriods.size > 0 && <section className={s.block} aria-label={t("Calculation periods")}>
        <h3>{t("Calculation periods")}</h3>
        <p className={s.readCalculation}>{[...calculationPeriods].join(" · ")}</p>
      </section>}
    </>}
  </div>;
}
