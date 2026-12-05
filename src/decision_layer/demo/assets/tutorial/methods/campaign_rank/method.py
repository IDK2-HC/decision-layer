"""Rank campaigns by available comparison sample."""

import pandas as pd


def analyze(data):
    """Return eligible campaigns and their baseline comparison diagnostics."""
    if data.duplicated(["campaign_id", "targeted"]).any():
        raise ValueError("Expected one row per campaign and target-list group.")
    if data[["campaign_id", "targeted", "sample_count"]].isna().any().any():
        raise ValueError("Campaign, group and household count must be present.")
    if not data["targeted"].isin([0, 1]).all():
        raise ValueError("Target-list membership must be 0 or 1.")

    targets = data.loc[data["targeted"] == 1].set_index("campaign_id")
    controls = data.loc[data["targeted"] == 0].set_index("campaign_id")
    groups = targets.join(controls, lsuffix="_target", rsuffix="_control", how="inner")
    groups = groups.loc[
        (groups["sample_count_target"] >= 30) & (groups["sample_count_control"] >= 30)
    ]
    if groups.empty:
        raise ValueError("No campaign has 30 eligible households in both groups.")

    details = pd.DataFrame(
        {
            "campaign_id": groups.index.astype(str),
            "listed_households": groups["sample_count_target"].to_numpy(),
            "other_households": groups["sample_count_control"].to_numpy(),
            "prior_receipts_difference": (
                groups["pre_sales_mean_target"] - groups["pre_sales_mean_control"]
            ).to_numpy(),
            "prior_baskets_difference": (
                groups["pre_frequency_mean_target"]
                - groups["pre_frequency_mean_control"]
            ).to_numpy(),
        }
    )
    details["smaller_group"] = details[["listed_households", "other_households"]].min(
        axis=1
    )
    details = details.sort_values(
        ["smaller_group", "campaign_id"], ascending=[False, True]
    )
    return {
        "rows": details[["campaign_id"]].to_dict(orient="records"),
        "detail": details.to_dict(orient="records"),
        "ranking": [
            {"group": row.campaign_id, "change": float(row.smaller_group)}
            for row in details.itertuples(index=False)
        ],
    }
