---
name: search-console
description: Google Search Console through the client-scoped gsc-<slug> server (read-only) – organic queries, landing pages, index status. Use for organic vs paid overlap, keyword research for new categories, negative keyword ideas or indexing questions.
---

# Search Console

Status: production.

- Server: `mcp/gsc_mcp/server.py`, registered as `gsc-<slug>`. Read-only (scope `webmasters.readonly`).
- Only properties whose URL contains `GSC_SITE_FILTER` (the client's link marker) are visible; the server refuses
  anything else.
- Own login, token in `secrets/gsc_token.json` (never print it), independent of the ADC login behind Ads. If the token
  stops working, run `.venv/bin/python mcp/gsc_mcp/login.py` and send the printed URL to the operator **as text**.
- User management (adding an agency or a colleague to a property) is not in the API scope – done in the UI by an
  owner.

## Tools

| Tool | Use |
|---|---|
| `list_sites()` | properties and access level |
| `search_analytics(site, start_date, end_date, dimensions, filters, search_type, limit)` | clicks, impressions, CTR, position by query, page, date, country or device |
| `inspect_url(site, url)` | index status of one URL (about 2 000 calls a day per property) |

## Reading the data

- Data lags about 2 days, so end ranges 3 days back.
- Anonymised queries are left out, so totals by query are lower than totals by page or date.
- Position is an average and clicks are organic only. Join with Ads search terms by query yourself.
- Before calling organic traffic "free" and proposing to cut ads, remember that ads can take clicks from the organic
  result. Propose a test rather than a conclusion.

## Typical uses

- Paid and organic overlap: search terms with spend where organic position is already 1–3.
- New category / tiering structure: real demand for generic terms and product lines.
- Negatives: informational queries with high organic impressions as candidates for Search negatives.
- Landing page choice: which page ranks and gets clicks for a topic.
