"""Calculate numeric OLS with one row per observational unit."""

import numpy as np
import statsmodels.api as sm


def _check_data(data, outcome, treatment, confounders):
    """Stop if rows or variables cannot support the regression."""
    if data["entity_id"].isna().any() or data["entity_id"].duplicated().any():
        raise ValueError(
            "INVALID_ENTITY_KEYS", "Entity IDs must be present and unique."
        )
    columns = [outcome, treatment, *confounders]
    if len(set(columns)) != len(columns):
        raise ValueError(
            "DUPLICATE_VARIABLES", "Analysis variables must use distinct columns."
        )
    if not np.isfinite(data[columns].to_numpy(dtype=float)).all():
        raise ValueError(
            "NONFINITE_VARIABLES", "Analysis variables must be finite and non-null."
        )
    if data[outcome].nunique() < 2:
        raise ValueError("CONSTANT_OUTCOME", "The outcome must vary.")
    predictors = [name for name in columns if name != outcome]
    design = sm.add_constant(data[predictors], has_constant="add")
    if len(data) <= design.shape[1]:
        raise ValueError(
            "INSUFFICIENT_SAMPLE",
            "The number of rows must exceed the number of regression coefficients.",
        )
    if np.linalg.matrix_rank(design) < design.shape[1]:
        raise ValueError(
            "COLLINEAR_PREDICTORS",
            "Predictors are linearly dependent. Review the selected variables.",
        )


def analyze(data):
    """Compare an outcome with one variable, accounting for the other variables."""
    outcome, treatment = "outcome", "treatment"
    confounders = [column for column in data if column.startswith("confounders_")]
    _check_data(data, outcome, treatment, confounders)
    design = sm.add_constant(data[[treatment, *confounders]], has_constant="add")
    fit = sm.OLS(data[outcome], design, missing="raise").fit()
    return {
        "value": float(fit.params[treatment]),
        "n_observations": int(fit.nobs),
        "r_squared": float(fit.rsquared),
        "coefficients": {name: float(value) for name, value in fit.params.items()},
        "causal_claim": "not_established",
        "uncertainty": "not_reported",
    }
