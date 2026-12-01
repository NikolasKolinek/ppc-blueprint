---
name: tiktok-ads
description: TikTok Ads – Marketing API through the tiktok-<slug> server, pixel and Events API, catalogs and Shopping ads, reporting. Use for any TikTok advertising task.
---

# TikTok Ads

Status: template – `mcp/tiktok_mcp/server.py` is a scaffold written without access. Start read-only (advertiser info,
reports); add writes only after testing and an OK.

## Access

- TikTok for Business developer app → long-lived access token per advertiser authorisation, stored in
  `secrets/tiktok_token`. Advertiser ids → `client.json` / `CLIENT.md`, section "Per-platform specifics".
- Base URL `https://business-api.tiktok.com/open_api/v1.3/`, header `Access-Token`. Rate limits per endpoint; reports
  via `report/integrated/get/` (sync) for small ranges.
- Business Center may hold other clients' advertisers – only the client's advertiser ids are in scope.

## Tracking

- TikTok Pixel in GTM + Events API (server) with `event_id` for deduplication; check Events Manager diagnostics.
- Consent: the pixel must respect the CMP; without consent, Events API with hashed identifiers covers part of the loss.
- Attribution: default 7-day click / 1-day view – state the window when comparing with other platforms.

## Catalog

- Catalog from the feed tool (Google-format feed usually accepted) or a direct product feed; Video Shopping Ads /
  Catalog ads need the catalog linked to the pixel.

## Writing

- New campaigns paused; budgets, activation, bid changes only after the explicit OK. Show the request body as the dry
  run (the API has no validate-only mode).
- Creatives: TikTok needs 9:16 video; banners from other platforms do not transfer.
