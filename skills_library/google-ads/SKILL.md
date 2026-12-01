---
name: google-ads
description: Google Ads – reading and writing through the google-ads / google-ads-write servers, running campaign scripts, API quota, GAQL gotchas, Shopping/PMax precedence, UTM tagging, campaign naming convention. Use for any Google Ads task.
---

# Google Ads

Status: production.

## Accounts

Customer ids per market, the MCC and the Merchant Center ids live in `client.json` (`markets[].google_ads`,
`google.ads_mcc`, `markets[].merchant_center`). Legacy accounts to ignore, brand asset ids (logo, business name) and
live campaign structures → `CLIENT.md`, section "Per-platform specifics → Google Ads".

Each market has its own currency (`markets[].currency`). Never sum accounts in different currencies.

## Running scripts

```shell
.venv/bin/python tools/run_env.py campaigns/<script>.py <args> [--apply]
```

- `run_env.py` loads the developer token and the client config without printing them. It cannot read from
  /dev/stdin, so write the script to a file first (scratchpad for throwaway queries).
- In scripts, `import server` from `mcp/ads_write_mcp` gives you:
  - `server._search(cid, gaql)` returns **the first page only**. Add LIMIT or narrow the query.
  - `server._mutate_multi(cid, ops, dry_run)` is one atomic googleAds:mutate, so all operations apply or none do.
    Temporary negative resource ids (`-1`, `-2` …) link objects created in the same call.
- To call MCP tool functions directly, use `getattr(server.X, "fn", server.X)`.
- One-off scripts: `campaigns/<ticket>_<what>.py`, docstring says what was agreed, when and by whom. Once applied and
  verified, move them to `archive/` (same depth, so they stay runnable).

## Quota – read before any bulk write

- Basic access: **15 000 operations a day, and validate-only (dry-run) calls count too**.
- Once the quota is gone, every call (reads included) returns 429 until midnight Pacific time.
- Three dry runs of ~5 000 operations each can burn a whole day.

For big builds:
- Count the operations offline first.
- Dry-run a small sample, then apply once.
- Keep one mutate under 10 000 operations.

## Write guardrails of `google-ads-write`

The server (`mcp/ads_write_mcp/server.py`) is dry-run by default:
- `REMOVED` status is rejected.
- Budget or CPC changes above 3× need `confirm_large_change=True`.
- New Search and Shopping campaigns are created PAUSED.
- `set_shopping_product_filter` only replaces a tree that is still the single "all products" node.
- Run `sync_utm_tagging` after creating or renaming campaigns – it sets the manual UTMs GA4 needs.
- Demand Gen rejects location and language at campaign level, so they go on the ad group.
- Standard Shopping has no Maximize conversions, only Maximize conversion value.
- Video and App campaigns reject API mutates. Use an account-level final URL suffix as a fallback, e.g.
  `utm_source=google&utm_medium=cpc&utm_campaign={campaignid}&utm_id={campaignid}`, or an hourly Google Ads script
  that reapplies the campaign suffix (AdsApp can edit video campaigns).
- `exclude_brand_from_pmax` splits each included product group by brand instead of rebuilding the tree.
- `create_demand_gen_campaign` creates budget, campaign, ad group, images and ad in one atomic call, PAUSED.
- `attach_negative_list` matches lists by id.
- `set_conversion_action` flips primary/secondary and value settings.
- `add_asset_group_audience_signals` and `add_asset_group_search_themes` drop themes rejected by policy and report
  them.
- Search campaigns are built from a JSON spec: `mcp/ads_write_mcp/build_search_campaign.py
  campaigns/search_specs/<x>.json [--apply]`. It resumes into an existing campaign by name and skips existing groups;
  its dry run fails once the campaign exists.

## GAQL gotchas

- Field names drift between API versions (e.g. `campaign.end_date` → `campaign.end_date_time`). Check the reference
  instead of guessing; a 400 usually means a wrong field.
- Apostrophes in WHERE break the query. Fetch wider and filter in Python.
- `change_event`: needs both date bounds and `LIMIT` ≤ 10000, covers only the last 30 days, filter with
  `change_event.campaign = 'customers/C/campaigns/X'`.
- `shopping_performance_view`: to filter on a `segments.product_type_lX`, also select it. Rows can lack `segments`, so
  use `r.get("segments", {})`.
- Ads are immutable. Replace and remove them, never update.
- `segments.date DURING TODAY` works for intraday checks (data lags a few hours).

## Policy and ads

- A stale DESTINATION_NOT_WORKING on a URL that works: add a harmless query parameter (`?x=1`) to force a refetch.
- Keywords without diacritics can trip policy checks where the diacritic form passes – keep the language's spelling.
- Health, pharmacy, alcohol and finance verticals get `APPROVED_LIMITED` as a matter of course; that is not an error.

## Shopping and PMax structure

- **PMax vs Standard Shopping: Ad Rank decides** (since late 2024), so no product may sit in two campaigns.
- Shopping tiers carry CPC on both the ad group and the listing-group UNIT criteria; a bid change must update both.
- Catch-all campaigns (whatever the client calls them) cover categories without their own structure. Moving a category
  into a dedicated structure means pausing its old asset groups and excluding it in the catch-all tree. See the
  `shopping-tiering` skill.

### Negative keyword lists

- An account allows **20 shared negative keyword lists**, each at most 5 000 keywords. Check free slots before a build
  that needs a new list.
- List names are not unique – match lists by id.

## Bidding settings via API

- Demand Gen target CPC: campaign `targetCpc.targetCpcMicros`, updateMask `target_cpc.target_cpc_micros`.
- Display manual CPC: `manualCpc.enhancedCpcEnabled=false` + ad group `cpcBidMicros`.
- Budgets: update the `campaign_budget` resource; refuse explicitly shared budgets unless intended.

## Naming convention (default, adapt in CLIENT.md)

Campaign: `Area | Mode | Funnel | Audience | Type | Detail`. The first four are always present.
- Area: `ALL` (whole shop or several areas) or a category / product line name.
- Mode: `ONG` (ongoing support of the offer) or `CAMP` (a specific theme or promo).
- Funnel: `TOFU`, `MOFU`, `BOFU`. Audience: `PROS`, `RMK`, `MIX` (reports filter on it).
- Type: `Search`, `Shopping`, `PMax`, `DemandGen`, `Display`, `Video`, `App`, `YT`.
- Detail (optional): `Brand`, `TopProducts`, `Catalog`, `Cart7d`, `YYYY-MM_PromoName`, `Hero` … A Search campaign
  without Detail is non-brand (never write `NonBrand`).
- One campaign = one funnel and one mode. Mixed audiences → `MIX`, split in ad groups.
- Ad / asset group: `Theme | Audience | Detail`. Promo names identical across platforms, `YYYY-MM_` prefix.
- When touching an old-named campaign, propose the new name instead of renaming silently (reports and scheduled jobs
  match on names).

The client's own convention, if different → `CLIENT.md`, section "Naming convention".

## Reporting

- Consent mode often hides a large share of GA4 purchase sources. Optimise and evaluate on Google Ads conversions
  (gtag / enhanced conversions), not GA4, unless `CLIENT.md → Measurement quirks` says otherwise.
- Ending campaigns by end date is enough – an ended campaign shows `serving_status = ENDED`; check before "pausing".
