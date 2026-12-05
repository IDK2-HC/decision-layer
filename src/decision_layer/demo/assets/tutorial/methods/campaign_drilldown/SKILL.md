---
name: journey.check_campaign_groups
version: 1.0.0
label: Compare the selected campaign's households
description: Check the target-list groups for the selected campaign and pass on its verified identifier.
query_execution: true
roles:
  campaign_id: {kind: dimension, label: Campaign}
  targeted: {kind: dimension, label: Target-list membership}
  sample_count: {kind: measure, label: Eligible households}
  pre_sales_mean: {kind: measure, label: Prior 30-day receipts}
  pre_frequency_mean: {kind: measure, label: Prior 30-day basket count}
  post_sales_mean: {kind: measure, label: Subsequent 30-day receipts}
parameters:
  campaign_filters: {type: filters, required: true, semantic_role: campaign_id, label: Selected campaign}
outputs:
  confirmed_campaign:
    label: Verified campaign
    keys: {campaign_id: Campaign}
---
# Compare the selected campaign's households

1. Use the campaign handed over from the ranked candidates. Retain the Run's period and all inherited filters. Read the bound household count, prior receipts, prior basket count and subsequent receipts, grouped by campaign and numeric target-list membership.
2. Confirm that the rows have the selected campaign identifier and contain both groups. Read the household counts and prior activity before interpreting the subsequent difference.
3. Finish with one row in `confirmed_campaign`. Use the returned campaign identifier and its bound dimension as evidence. Refer to the recorded query in your reason. If coverage or one of the groups is missing, explain the problem and refuse continuation.

Keep the comparison at the campaign-household level. The two groups indicate presence or absence on one campaign list.
