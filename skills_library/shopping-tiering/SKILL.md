---
name: shopping-tiering
description: Hero tiering for Shopping – label the best sellers of a category (custom_label), carry the label sheet → feed tool → Merchant Center → Google Ads, and split the category into a hero PMax plus a Manual Shopping HIGH/MID/LOW trio routed by priorities and negatives. Use when the operator wants a category in the tiered structure, asks about hero labels, or evaluates the trio.
---

# Shopping tiering (hero PMax + Manual HIGH/MID/LOW)

Status: production method; the builder script is client-side (`campaigns/hero_category.py` + one config per category,
written at the first category). Optional module – enable only for e-shops with enough Shopping volume.

## Idea

- PMax gets only the category's **hero** products (proven sellers, in stock) with a tROAS target.
- Everything else goes to Standard Shopping split into three campaigns with priorities and negatives, so cheap
  generic traffic, category traffic and product-intent traffic each get their own bid.
- Since PMax and Standard Shopping compete on Ad Rank, a product must never be in both.

## How the labels flow

| Step | What happens |
|---|---|
| 1. Label sheet | A Google Sheet (or BigQuery job) scores products per group and writes a label per product id. Sheet id, Apps Script and settings → `CLIENT.md`. |
| 2. Settings | Per category: enabled, and the product_type level products are grouped and ranked by. |
| 3. Recompute | Run by the operator (menu / schedule). Results go to a result tab and a published export (CSV). |
| 4. Feed tool | A data-import rule in the Google output project reads the published CSV into `g:custom_label_N` (pick a free label index). Note the rebuild rhythm. |
| 5. Merchant Center | The primary data source fetches the feed; trigger with `fetch_data_source` after the rebuild. |
| 6. Google Ads | Labels appear in `shopping_product.custom_attributeN`. Expect a few hours from recompute to Ads. |

- Labels: `hero`, `out_of_limit` (would be hero but over the group cap), `low_sales`, `not_selling`.
- Feed tools cannot filter on output-only labels (MQL returns 0 rows) – search by `g:title` and read the label.

## How hero is decided (default rules)

- 90-day window, top 50 % of the group by default.
- The product must be in stock and sell at least *k* × the group average.
- Optional trend weight. Groups with fewer than ~20 products give random labels – choose a coarser level.

### Choosing the group level

Compare two product_type levels on the category: number of groups, median products per group, groups under 20
products, and how much revenue sits in products without the deeper level. Large categories (thousands of products)
usually go one level deeper; small ones stay higher.

## Building a category

1. Check that labels are in Ads (count by `custom_attributeN` for the category's `product_type_l1`).
2. Write the category config: asset groups (one per relevant L2 + "Other", each landing page checked for HTTP 200 –
   real slugs often differ from category names), product lines from titles reviewed by hand (brand + range words),
   feed brands that are ordinary words, aliases, generic terms.
3. Budget: the category's current Shopping spend per day (30 days, from the catch-all campaigns) + 20 %, split PMax
   ≈ 55 %, LOW ≈ 25 %, HIGH and MID the rest. tROAS 5 (adapt). CPC HIGH low / MID middle / LOW top – in the market's
   currency (e.g. 1/2/4 CZK, 0.05/0.10/0.30 EUR).
4. Count operations offline. The MID negative list must stay ≤ 5 000 keywords and the account must have a free shared
   negative list slot (20 max).
5. Build `--apply` **once** (do not repeat full dry runs – quota). Everything is created PAUSED.
6. Verify campaigns, asset groups, listing trees, lists and attachments; report budgets; wait for the explicit OK.
7. Launch: pause the category's asset groups in the catch-all campaigns, exclude its L1 in the catch-all tree, enable
   the four campaigns.
8. First evaluation after ~7 days of PMax learning: category spend and ROAS vs before, spend split across tiers,
   search terms in the trio. Schedule it as a read-only job.

If KEYWORD_HAS_INVALID_CHARS: the mutate is atomic and nothing was written – find the characters locally.

## Routing in the Manual trio

| Tier | Priority | Negatives | What reaches it |
|---|---|---|---|
| HIGH | High | brands PHRASE + product lines | generic queries, cheap |
| MID | Medium | brands EXACT + generic PHRASE + lines + non-hero product names PHRASE | category queries |
| LOW | Low | brands EXACT | brand + product, product intent, top CPC |

- All three tiers also get the client brand list and an irrelevant-terms list.
- Pure brand queries never show in Manual; they stay with PMax.
- Brand EXACT does not stop brand + generic word or a bare product line: they land in LOW. Add EXACT negatives in LOW
  and MID from real search terms about a week after launch (a negative in MID alone only pushes the query to LOW).
- Generic queries then reach only hero products – check the brands have hero products in stock.

## Typical failure

LOW tiers eat a large share of the trio budget at low ROAS (OTC drugs and low-sellers in LOW). Fixes in order: lower
LOW CPC on the ad group **and** every listing-group unit (units carry their own bids), pause LOW for the category,
then revisit after 7 days.
