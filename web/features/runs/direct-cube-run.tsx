import { Disclosure } from "@/components/disclosure";
import { ResultView } from "@/components/result";
import { RunQueries } from "@/features/runs/run-evidence";
import { RunQuestion } from "@/features/runs/run-question";
import type { Run, SemanticObject } from "@/lib/api";
import { useLocale, useT } from "@/lib/i18n";
import { useRuntimeMessage } from "@/lib/runtime-messages";
import styles from "./direct-cube-run.module.css";

export function DirectCubeRun({ run, titles, question }: { run: Run; titles: Map<string, SemanticObject>; question?: string }) {
  const t = useT();
  const { locale } = useLocale();
  const runtime = useRuntimeMessage();
  const amount = new Intl.NumberFormat(locale, { minimumFractionDigits: 2, maximumFractionDigits: 4 });
  const queries = run.direct_queries ?? [];
  const calculations = run.direct_calculations ?? [];
  const conclusion = run.conclusion?.source === "caller" ? run.conclusion : null;

  return <div className={styles.run}>
    {conclusion && <section className={styles.summary} aria-labelledby="direct-conclusion">
      <h2 id="direct-conclusion">{t("Conclusion")}</h2>
      <p>{conclusion.answer}</p>
      {conclusion.limitations.length > 0 && <ul>{conclusion.limitations.map((item, index) => <li key={index}>{item}</li>)}</ul>}
      {calculations.length > 0 && <section className={styles.calculations} aria-labelledby="direct-calculations">
        <div className={styles.calculationHeading}>
          <h3 id="direct-calculations">{t("Recorded calculations")}</h3>
          <span>{t("Calculated by the server")}</span>
        </div>
        <dl>{calculations.map((item, index) => {
          const percent = item.operation === "percent_change";
          const formula = item.formula.replaceAll("comparison", item.comparison_value)
            .replaceAll("base", item.base_value).replace(" - ", " − ").replace(" * ", "\u00a0×\u00a0");
          return <div key={index} className={styles.calculation}>
            <dt>{t(percent ? "Percentage change" : "Difference")}</dt>
            <dd className={styles.value}>{amount.format(Number(item.value))}{percent ? "%" : ""}</dd>
            <dd><code>{formula}</code></dd>
            <dd className={styles.references}>
              {[item.base, item.comparison].map((cell, position) => <span key={cell.query_id}>
                {position > 0 && " → "}
                <a href={`#direct-${cell.query_id}`}>{t("Query {number}", {
                  number: queries.findIndex(query => query.id === cell.query_id) + 1,
                })}</a>
              </span>)}
            </dd>
          </div>;
        })}</dl>
      </section>}
    </section>}
    {question && <RunQuestion question={question} />}
    <section className={styles.queries} aria-labelledby="direct-cube-heading">
      <h2 id="direct-cube-heading">{t("Direct Cube query")}</h2>
      {queries.map((query, index) => {
        const heading = `direct-${query.id}`;
        return <section className={styles.query} key={query.id} aria-labelledby={heading}>
          <header>
            <h3 id={heading}>{t("Query {number}", { number: index + 1 })}</h3>
            {query.spec.time?.date_range && <span>{query.spec.time.date_range.join(" – ")}</span>}
          </header>
          {query.error && <p role="alert">{runtime(query.error.message)}</p>}
          {query.result ? <>
            <ResultView result={query.result} titles={titles} compactSingleMeasure
              showRunLink={false} showEvidence={false} showPrimaryTitle={false} />
            <RunQueries result={query.result} sqlFirst startIndex={index} compact />
          </> : query.error && <Disclosure summary={t("Execution evidence")}>
            <pre className={styles.request}>{JSON.stringify(query.spec, null, 2)}</pre>
          </Disclosure>}
        </section>;
      })}
    </section>
  </div>;
}
