# Complete Journey campaign tutorial

[한국어](README.ko.md)

Run the included `decision-layer demo` to start the local PostgreSQL, Cube and
Decision Layer services, then connect an agent. The demo registers
`complete-journey-campaign-review@1.0.0`. [Quickstart](../../docs/guides/quickstart.md)

Use the Recipe to compare later retailer receipts for households on and off
the target list for campaign 8, using campaigns starting from January through
June 2001. The Run records candidate ranking, the selected campaign, both
groups, the OLS comparison and the final summary. The expected comparison
uses 2,008 observations and shows an adjusted association of about +32.47.

The sample uses [dunnhumby's Complete Journey](https://www.dunnhumby.com/source-files/).
One model row represents a campaign–household observation. The importer maps the
source day index to an example calendar. Target-list membership does not imply
recorded exposure or randomized assignment. See the [source notice and data
definitions](../../src/decision_layer/demo/assets/journey/NOTICE.md) for licensing,
date conversion and the observed population.
