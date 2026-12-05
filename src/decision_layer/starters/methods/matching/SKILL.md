---
name: stats.binary_matching
version: 2.2.0
label: Matching
description: Compare outcomes after matching observations on measured covariates.
kind: stats
outputs: [estimate]
requires_packages: {"scikit-learn": ">=1.6,<2", "pandas": ">=2.2,<3"}
provides: [matched_comparison]
data_inputs:
  data:
    entity: entity_id
    minimum_rows: 60
    columns:
      entity_id: {kind: entity, description: ID for each observation}
      outcome: {kind: measure, data_type: number, description: Value to compare}
      treatment: {kind: dimension, data_type: number, description: Group indicator (0 or 1)}
      confounders: {kind: measure, accepted_kinds: [measure, dimension], data_type: number, multiple: true, description: Variables used to match similar observations}
---
# Matching

Use one observation per unit. Confirm the outcome, treatment, and covariates using
the semantic catalog before running the Method. Report the observed matched-group difference, matched controls, and balance. Stop on insufficient group size, overlap, or balance.
The estimate describes the observed data. Causality is not established, and
uncertainty intervals are not reported.
