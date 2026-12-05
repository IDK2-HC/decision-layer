"use client";

import s from "./conclusion-flow.module.css";

export interface Contribution {
  index: number;
  method: string;
  reasons: string[];
}

export function ConclusionFlow({ heading, outcome, items, selected, onSelect }: {
  heading: string;
  outcome: string;
  items: Contribution[];
  selected: number;
  onSelect: (index: number) => void;
}) {
  if (!items.length) return null;
  return <section className={s.section} aria-label={heading}>
    <h3>{heading}</h3>
    <div className={s.diagram}>
      <ul>{items.map(item => <li key={item.index}>
        <button type="button" aria-current={selected === item.index ? "step" : undefined}
          onClick={() => onSelect(item.index)}>
          <strong>{item.method}</strong>
          {item.reasons.map(reason => <span key={reason}>{reason}</span>)}
        </button>
      </li>)}</ul>
      <div className={s.outcome}><strong>{outcome}</strong></div>
    </div>
  </section>;
}
