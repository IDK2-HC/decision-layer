"""Adjust the target-list comparison for observed prior activity."""

import numpy as np
import statsmodels.api as sm


def analyze(data):
    """Return the OLS target-list coefficient for one verified campaign."""
    if data["campaign_id"].isna().any() or data["campaign_id"].nunique() != 1:
        raise ValueError("Expected one verified campaign.")
    if data["observation_id"].isna().any() or data["observation_id"].duplicated().any():
        raise ValueError("Campaign-household observation identifiers must be unique.")
    if (
        set(data["targeted"].unique()) != {0, 1}
        or data.groupby("targeted").size().min() < 30
    ):
        raise ValueError("Each target-list group needs at least 30 observations.")
    columns = ["targeted", "pre_sales_mean", "pre_frequency_mean", "post_sales_mean"]
    values = data[columns].astype(float)
    if not np.isfinite(values.to_numpy()).all():
        raise ValueError("Comparison variables must be finite.")
    design = sm.add_constant(values[columns[:-1]], has_constant="add")
    if (
        values["post_sales_mean"].nunique() < 2
        or np.linalg.matrix_rank(design) < design.shape[1]
    ):
        raise ValueError(
            "The outcome and predictors must support full-rank regression."
        )
    fit = sm.OLS(values["post_sales_mean"], design, missing="raise").fit()
    return {
        "value": float(fit.params["targeted"]),
        "n_observations": int(fit.nobs),
        "campaign_id": str(data["campaign_id"].iloc[0]),
        "causal_claim": "not_established",
        "uncertainty": "not_reported",
    }
