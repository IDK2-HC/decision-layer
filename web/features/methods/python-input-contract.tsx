"use client";

import type { MethodManifest, RoleSpec } from "@/lib/api";
import { useT, type Translate } from "@/lib/i18n";
import styles from "./method-content.module.css";

function kindLabel(role: RoleSpec, t: Translate) {
  if (role.kind === "entity") return t("Observation ID");
  const kinds = role.accepted_kinds ?? [role.kind];
  return kinds.map(kind => {
    if (kind === "time_dimension") return t("Date dimension");
    if (role.data_type === "number") return t(kind === "measure" ? "Numeric metric" : "Numeric dimension");
    return t(kind === "measure" ? "Measure" : "Dimension");
  }).join(` ${t("or")} `);
}

export function MethodInputRoles({ roles }: { roles: Record<string, RoleSpec> }) {
  const t = useT();
  if (!Object.keys(roles).length) return null;
  return <table className={styles.inputTable}>
    <thead><tr><th scope="col">{t("Column alias")}</th><th scope="col">{t("Column type")}</th><th scope="col">{t("Requirement")}</th></tr></thead>
    <tbody>{Object.entries(roles).map(([key, role]) => <tr key={key}>
      <th scope="row">
        {role.label && role.label !== key && <span>{t(role.label)} </span>}
        <code>{key}</code>
        {role.description && <small>{t(role.description)}</small>}
      </th>
      <td><span className={styles.typeBadge}>{kindLabel(role, t)}</span></td>
      <td>{t(role.required === false ? "optional" : "required")}{role.multiple && <small>{t("Select one or more")}</small>}</td>
    </tr>)}</tbody>
  </table>;
}

function groupGrain(roles: Record<string, RoleSpec>, t: Translate) {
  const grouping = Object.values(roles).filter(role =>
    (role.accepted_kinds ?? [role.kind]).some(kind => kind === "dimension" || kind === "time_dimension"));
  if (grouping.some(role => role.required !== false && !(role.accepted_kinds ?? [role.kind]).includes("measure"))) {
    return t("One row per selected group");
  }
  if (grouping.length) return t("Row grain depends on the selected columns");
  return t("One row for the overall aggregate.");
}

export function PythonInputContract({ method }: { method: MethodManifest }) {
  const t = useT();
  const tables = Object.entries(method.data_inputs || {});
  return <div className={styles.inputContract}>
    {tables.map(([name, spec]) => {
      const roles: Record<string, RoleSpec> = {
        ...spec.columns,
      };
      for (const key of [...(spec.measures ?? []), ...(spec.dimensions ?? []), ...(spec.entity ? [spec.entity] : [])]) {
        const role = method.roles[key];
        if (!roles[key] && role) roles[key] = role;
      }
      return <section key={name} className={styles.inputDataset} aria-label={name}>
        <h3>{spec.label && spec.label !== name ? <>{t(spec.label)} <code className={styles.inputAlias}>{name}</code></> : <code>{name}</code>}</h3>
        <div className={styles.inputSummary}>
          <span>{spec.entity ? t("One row per selected ID") : groupGrain(roles, t)}</span>
          {spec.time_granularity && <span>{t("Time unit")} · {t(spec.time_granularity)}</span>}
          {spec.minimum_rows > 1 && <span>{t("Minimum {count} rows.", { count: spec.minimum_rows })}</span>}
          <span>{t(spec.period_role === "comparison" ? "Comparison period" : "Analysis period")} · {spec.period_parameter ? <code>{spec.period_parameter}</code> : t("Run shared period")}</span>
          {spec.whole_period && <span>{t(spec.whole_period === "week" ? "Whole weeks" : "Whole months")}</span>}
          {spec.filters_parameter && <span>{t("Additional filters")} · <code>{spec.filters_parameter}</code></span>}
        </div>
        <MethodInputRoles roles={roles} />
      </section>;
    })}
  </div>;
}
