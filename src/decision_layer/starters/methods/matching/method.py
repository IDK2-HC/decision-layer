"""Match similar observations and report an observed group difference."""

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.neighbors import NearestNeighbors


def _check_data(data, outcome, treatment, confounders):
    """Check the two groups and required observations."""
    if data["entity_id"].isna().any() or data["entity_id"].duplicated().any():
        raise ValueError(
            "INVALID_ENTITY_KEYS", "Entity IDs must be present and unique."
        )
    columns = [outcome, treatment, *confounders]
    if len(set(columns)) != len(columns):
        raise ValueError(
            "DUPLICATE_VARIABLES", "Analysis variables must use distinct columns."
        )
    if not confounders:
        raise ValueError("MISSING_COVARIATES", "Select at least one covariate.")
    values = data[columns]
    if not np.isfinite(values.to_numpy(dtype=float)).all():
        raise ValueError(
            "NONFINITE_VARIABLES", "Analysis variables must be finite and non-null."
        )
    if set(data[treatment].unique()) != {0, 1}:
        raise ValueError(
            "INVALID_BINARY_TREATMENT",
            "Treatment must contain both 0 and 1, with no other values.",
        )
    if data.groupby(treatment).size().min() < 30:
        raise ValueError(
            "INSUFFICIENT_GROUP_SIZE", "Each group needs at least 30 observations."
        )


def _standardize(covariates):
    """Put variables on a comparable scale before measuring distance."""
    scale = covariates.std(ddof=0)
    if not np.isfinite(scale).all() or (scale <= 0).any():
        raise ValueError(
            "INVALID_COVARIATE_VARIATION",
            "Covariates must have finite, positive variation.",
        )
    return (covariates - covariates.mean()) / scale


def _check_overlap(probabilities):
    """Stop when group membership is almost entirely predicted by the variables."""
    if (probabilities < 0.05).any() or (probabilities > 0.95).any():
        raise ValueError(
            "INSUFFICIENT_OVERLAP", "The groups have insufficient propensity overlap."
        )


def _check_matches(covariates, treated, matched_positions, distances):
    """Require enough controls, nearby matches and balanced variables."""
    if len(set(matched_positions)) < 30:
        raise ValueError(
            "INSUFFICIENT_MATCHED_CONTROLS",
            "At least 30 distinct matched controls are required.",
        )
    if float(distances.max()) > 1.0:
        raise ValueError(
            "EXCESSIVE_MATCH_DISTANCE",
            "Matched observations exceed the permitted distance.",
        )
    target = covariates.loc[treated]
    control = covariates.loc[~treated]
    pooled = np.sqrt((target.var(ddof=1) + control.var(ddof=1)) / 2)
    if not np.isfinite(pooled).all() or (pooled <= 0).any():
        raise ValueError(
            "INVALID_GROUP_VARIATION", "Covariates must vary within groups."
        )
    balance = (target.mean() - covariates.iloc[matched_positions].mean()) / pooled
    if balance.abs().max() > 0.1:
        raise ValueError(
            "COVARIATE_IMBALANCE",
            "Matched covariate imbalance exceeds the permitted threshold.",
        )
    return balance


def analyze(data):
    """Compare outcomes after matching observations on measured covariates."""
    outcome, treatment = "outcome", "treatment"
    confounders = [column for column in data if column.startswith("confounders_")]
    _check_data(data, outcome, treatment, confounders)
    treated = data[treatment].to_numpy() == 1
    covariates = data[confounders]
    standardized = _standardize(covariates)
    # Check that similar observations exist in both groups.
    propensity = LogisticRegression(max_iter=1000, random_state=7).fit(
        standardized, data[treatment]
    )
    probabilities = propensity.predict_proba(standardized)[:, 1]
    _check_overlap(probabilities)

    # Find the closest control for each treated observation. Controls may be reused.
    neighbors = NearestNeighbors(n_neighbors=1, algorithm="brute", n_jobs=1).fit(
        standardized.loc[~treated]
    )
    distances, indices = neighbors.kneighbors(standardized.loc[treated])
    matched_positions = np.flatnonzero(~treated)[indices[:, 0]]
    balance = _check_matches(covariates, treated, matched_positions, distances)

    # Average the observed differences. This alone does not establish causality.
    differences = (
        data.loc[treated, outcome].to_numpy()
        - data.iloc[matched_positions][outcome].to_numpy()
    )
    if not np.isfinite(differences).all():
        raise ValueError(
            "NONFINITE_DIFFERENCE",
            "Outcome differences exceed the finite numeric range.",
        )
    return {
        "value": float(differences.mean()),
        "n_treated": int(treated.sum()),
        "n_unique_matched_controls": len(set(matched_positions)),
        "matching_with_replacement": True,
        "max_distance": float(distances.max()),
        "balance": {name: float(value) for name, value in balance.items()},
        "target": "treated_group",
        "causal_claim": "not_established",
        "uncertainty": "not_reported",
    }
