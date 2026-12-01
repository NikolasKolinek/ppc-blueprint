---
name: merchant-center
description: Google Merchant Center – accounts, data sources, feed fetch status, product disapprovals, free listings and CSS, refetch after feed rebuilds. Use for feed health, dropped products or MC questions.
---

# Merchant Center

Status: production.

## Accounts

- Merchant ids per market: `client.json → markets[].merchant_center`, feed labels `markets[].feed_label`. Sketch the
  hierarchy (MCA → sub-accounts, standalone accounts, linked Ads account) in `CLIENT.md`, section "Per-platform
  specifics → Merchant / feeds".
- Moving a standalone account under an MCA needs a Google Support ticket.

## Access

- The hosted Merchant MCP runs through `mcp/ads_write_mcp/google_mcp_proxy.py`, which supplies a fresh ADC bearer
  token on every request.
- If the hosted MCP returns 401 on tool calls while `tools/list` works, the same ADC token usually still works on the
  Merchant API directly – fall back to direct REST calls (`merchantapi.googleapis.com`) in a script.
- The Cloud project must be registered against the parent MCA (`accounts.developerRegistration:registerGcp`).

## Data sources

- Find the primary source per account with `list_data_sources`; note its id and what it fetches (usually a feed-tool
  output URL) in CLIENT.md.
- Last fetch: `get_file_upload` with `…/fileUploads/latest` shows processingState, item count and issues.
- "Attribute missing namespace" warnings for custom elements are harmless.
- Trigger a refetch after a feed rebuild with `fetch_data_source`.
- Feeds authenticated as a personal account stop when that person's credentials change – it will look like a feed-tool
  problem. Note the fetch account in CLIENT.md.

## Product status

- `list_aggregate_product_statuses`: the `filter` argument can fail with a syntax error. Call it without a filter and
  read `country` / `reportingContext` from the response.
- Free listings may show everything disapproved when Shopping runs through a third-party CSS and the free-listings CSS
  selection is unavailable – known, not a feed error.
- Cloud Retail / local destinations enabled without local inventory produce thousands of noise "disapprovals".
- Missing `g:google_product_category`: map from `g:product_type` in the feed tool.
- Health / pharmacy feeds always carry policy disapprovals (healthcare_otc, unapproved supplements, local
  requirements); track the trend, not the absolute number.
- `landing_page_error` / `crawling_not_allowed` spikes usually mean robots or bot protection on the site – ask the web
  team before changing the feed.
