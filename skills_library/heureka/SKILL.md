---
name: heureka
description: Heureka.cz / Heureka.sk through the client-scoped heureka-<slug> server (Conversion Measurement reports, offer overrides of price and max CPC) and the read-only Beed bidding server beed-<slug>. Use for Heureka performance, cost per product or category, CPC changes, feed drops, or when a product is missing on Heureka.
---

# Heureka

Status: production (heureka, beed).

- Server: `mcp/heureka_mcp/server.py`, registered as `heureka-<slug>`.
- Tokens in `secrets/heureka_token` (lines `HeurekaCZ = "…"`, `HeurekaSK = "…"`); never print them. Generated at
  `sluzby.heureka.cz` / `sluzby.heureka.sk` → statistics-and-reports/api.
- API docs: <https://api.heureka.group/docs/getting-started>, spec at `/docs/gateway-openapi.json`.
- CZ is CZK, SK is EUR. Never sum them.

## Tools

| Tool | Use |
|---|---|
| `conversions_summary(country, date_from, date_to, group_by, search, limit)` | visits, cost without VAT, orders, revenue, COS by item, category, source or date; up to 31 days, one API call per day |
| `item_state(country, item_ids)` | overrides currently applied through the API (1–100 ids) |
| `update_offers(country, items, dry_run)` | override `price` or `maxClickPrice`; `null` returns to the feed value |

## Rules

- **Never use `availability`.** Using it switches the shop's availability XML feed off and availability would then come
  from the API only. The server refuses it.
- `update_offers` changes live prices and spend, and the API has no validate-only mode. Show the dry run with the exact
  items; send with `dry_run=False` only after the operator's OK.
- An override stays until changed or retracted, so a `price` override can drift from the real web price. Prefer
  `maxClickPrice`.
- Processing is asynchronous: `accepted: true` means received only. Verify with `item_state`.

## Reading the data

- The revenue field's VAT treatment is not stated in the docs. Verify against orders before comparing COS with other
  channels.
- `shop_item.name` can be empty.
- The API cannot say whether a product is listed or paired: `item_state` returns empty `fields` even for an unknown id.
  Visits prove it is live; no visits prove nothing. Pairing and the feed URL need screenshots from the Heureka admin.
- Bidding positions are in the paid Bidding Data API (contact Heureka support).

## Feed path and Beed

- Typical path: feed tool (Mergado) → Dataweps Beed instance → Beed output on S3 → Heureka. Heureka then reads the Beed
  output, so its bot never fetches the feed tool's URL. Record the exact path in `CLIENT.md`.
- Beed does the bidding. Server `beed-<slug>` (`mcp/beed_mcp/server.py`) is read-only: `instance_info`,
  `search_cards`, `card_detail`. Its API is undocumented and `search_cards` is unreliable; never add writes without
  docs and an OK. For bulk checks download the Beed output (gzip XML) and parse it locally.
- **Product missing on Heureka:** check the ITEM_ID is in both feeds (feed tool output and Beed output), then
  `search_cards`. In the feeds but not on a card → most likely unpaired; pairing is decided on Heureka's side.
- **Feed item count dropped:** compare export logs over time, then split hidden products by hiding rule (out of stock,
  missing price, no warehouse). Spot-check a sample on the web before blaming the feed – often it is a real stock drop.
- Before changing CPC through `update_offers`, remember Beed bids the same items. Overrides can fight Beed.
