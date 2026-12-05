---
name: stats.regression_adjustment
version: 2.2.0
label: OLS regression
description: Compare an outcome with one variable, accounting for the other variables.
kind: stats
outputs: [estimate]
requires_packages: {"statsmodels": ">=0.14,<0.16", "pandas": ">=2.2,<3"}
data_inputs:
  data:
    entity: entity_id
    minimum_rows: 60
    columns:
      entity_id: {kind: entity, description: ID for each observation}
      outcome: {kind: measure, data_type: number, description: Value to compare}
      treatment: {kind: measure, accepted_kinds: [measure, dimension], data_type: number, description: Variable to examine}
      confounders: {kind: measure, accepted_kinds: [measure, dimension], data_type: number, multiple: true, description: Other variables to account for}
---
# OLS regression

Use one observation per unit. Confirm the outcome, treatment, and covariates using
the semantic catalog before running the Method. Report the coefficient in the selected variable’s original units, the observation count, and fit diagnostics.
The estimate describes the observed data. Causality is not established, and
uncertainty intervals are not reported.
