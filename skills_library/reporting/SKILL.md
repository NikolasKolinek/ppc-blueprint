---
name: reporting
description: Cross-platform performance reporting – spend, conversions, ROAS and PNO/COS across Google, Meta, Sklik, comparison sites and others, the currency rule, attribution caveats, and plan pacing against tools/detect/plan.json. Use for weekly/monthly reports, budget pacing or "how are we doing" questions.
---

# Reporting

## Definitions

- ROAS = conversion value / cost. PNO (CZ) = COS = cost / revenue × 100 % = 1 / ROAS. Say which revenue (with or
  without VAT, gross or after returns) – platforms differ.
- Report each platform with its own attribution (state the window); never add platform-reported conversions together
  as "total orders" – they overlap. Total orders come from the shop / BigQuery.

## Currency rule

Accounts in different currencies are **never summed**. For a total, convert with `client.json → fx.rates` into
`fx.report_currency` and say "converted at X for the report only". Keep the original-currency numbers next to it.

## Sources

| Need | Source |
|---|---|
| Platform spend and conversions | each platform's server (google-ads, meta-ads, sklik, heureka …) |
| All platforms' costs in one place | the client's cost table in BigQuery, if any (`google.bq_cost_table`) |
| Real orders / revenue | shop platform or BigQuery orders – aggregates only |
| Organic context | search-console |

## Plan pacing

- The approved plan lives in `tools/detect/plan.json`: `weeks` keyed by Monday (`YYYY-MM-DD`), each with a budget per
  plan line (e.g. "Google Ads", "Sklik", "Meta", campaign groups) in `fx.report_currency`; `source` says where the plan
  comes from and who approved it.
- Pacing = week-to-date spend vs plan × elapsed days / 7. The daily detector (`tools/detect/daily.py`) alerts above
  `detector.pace_alert` (default 115 %) and lists under-delivery.
- When proposing budget changes, show: current daily spend per campaign, plan per day, the gap, and concrete campaigns
  to raise or cut with the saving per day – as a proposal for approval, never applied.

## Report shape

1. One-line takeaway. 2. Table per platform (spend, conv., value, ROAS, vs previous period). 3. What changed and why
(applied changes, promos, tracking issues). 4. Proposals with the approval each needs. Use the operator's language;
link only client-safe URLs.

## Caveats to state when relevant

- Consent mode hides part of GA4 sources; Ads/Meta modelled conversions fill part of the gap.
- First 7 days after a campaign or bidding change are learning – compare relatively.
- Promo weeks (Black Friday, Christmas) distort week-over-week; compare with last year when possible.
