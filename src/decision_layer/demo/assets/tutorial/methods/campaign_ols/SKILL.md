---
name: journey.adjust_campaign_receipts
version: 1.0.0
label: Adjust the campaign receipts comparison
description: Use OLS to compare subsequent 30-day receipts after adjusting for prior receipts and basket count.
---
# Adjust the campaign receipts comparison

Use the verified campaign from the preceding Skill. The input table has one row per eligible household for that campaign, with a unique observation identifier. It includes both target-list groups, prior 30-day receipts and basket count, and subsequent 30-day receipts.

Report the coefficient on target-list membership and the number of eligible observations. The coefficient is an association conditional on recorded prior activity. No uncertainty interval is provided. Check potential overlap, concurrent campaigns and actual exposure before using the comparison to make a campaign decision.
