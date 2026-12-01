---
name: sklik
description: Seznam Sklik – the local sklik-<slug> server (Drak JSON API v5), money units, campaign, display, remarketing and ad specifics, exporting Search specs, and Seznam Nákupy / Zboží.cz through API Fénix (fenix-<slug>). Use for any Sklik / Seznam / Zboží.cz advertising task.
---

# Sklik

Status: production (Drak + Fénix).

- Server: `mcp/sklik_mcp/server.py`, registered as `sklik-<slug>`. `secrets/sklik_token` holds the lines
  `API Drak = "…"` and `API Fénix = "…"`; never print them.
- Accounts (user ids) per market: `client.json → markets[].sklik_user_id`. Several logins/accounts (e.g. a main and an
  acquisition account sharing one wallet) → `CLIENT.md`, section "Per-platform specifics → Sklik".
- Shared wallet: sub-accounts can spend from a main account's credit. Check the main credit against all accounts'
  spend; when it runs out every campaign stops.

## API basics

- Money is in halers (100 = 1 Kč), except `conversionValue` in reports, which is in Kč. The tools convert, and take
  and return Kč.
- There is no validate-only mode. A dry run checks inputs locally and returns the request it would send.
- Today's statistics are not available through the stats call (it errors on the current day) – check tomorrow.
- A past `endDate` stops a campaign even though `status` still reads `active`.
- Campaign negatives are set at creation (`negativeKeywords` on the campaign).
- No automated bidding through the API; set CPC per group.
- Search ads are `eta`: 3 headlines of 30 characters, 2 descriptions of 90.
- `set_ad_status` suspends or reactivates ads. There is no delete.
- `campaigns.create` takes no `status` (the campaign is created active – suspend it right after with
  `campaigns.update`; the builder does this). `endDate` must be an XML-RPC DateTime.
- Campaign rename (`campaigns.update`) needs `type` in the struct.
- `mcp/sklik_mcp/build_sklik_campaign.py SPEC --budget N [--bid-scale 0.7] [--apply] [--enable]` builds a Search
  campaign from the same `campaigns/search_specs/*.json` spec the Google builder uses (created suspended). It needs
  `SKLIK_TOKEN_FILE` in the environment.

## Display

- Combined (responsive) ads work over the API: `ads.create` with `adType: "combined"`, images sent as binary, which
  only XML-RPC (`https://api.sklik.cz/drak/RPC2`) carries. Python needs the certifi CA bundle for that endpoint.
- Image banners upload over XML-RPC (`banners.create`). `group_access_denied` usually means the **group is deleted**,
  not a token problem: check `groups.list` with `isDeleted: true`; `groups.restore` brings it back with targeting.
- Sizes Sklik rejects: 250x250, 970x250, 320x50; combined-ad image sizes (1200x1500, 1080x1920, 1200x628, 1200x1200)
  are not banners. Files over 250 kB are refused.
- Group targeting (interests) is not readable through `groups.list`; new display campaigns are best copied from an
  existing one in the UI.
- Frequency cap (`maxUserDailyImpressions`) is UI-only; the API refuses it.

## Remarketing

- Visitor lists: `retargeting.lists.create([{attributes: {name, membership, takeAllUsers, useHistoricData,
  description}}])`; a new list shows 0 users at first.
- Group targeting: `retargeting.group.lists.add([{groupId, listId}])`, exclusion
  `retargeting.group.negative.add([{groupId, entityId: listId}])`.
- Retargeting code id and purchaser list ids → `CLIENT.md`.

## Conversion measurement (SEM)

- Seznam's SEM replaces the old Sklik/Zboží conversion codes after "Začít používat SEM" (irreversible).
- Server-to-server purchase (S2S) and a frontend SEM purchase tag must not both send the same order – dedup is not
  guaranteed. When S2S goes live, pause the frontend purchase tags.
- S2S needs a `sem_id` per premise/account, the sid/udid cookies, SHA-256 hashed identifiers and an `event_id`.
  The Sklik sandbox token (24 h) is passed as the `sandbox` parameter for tests.

## Nákupy / Zboží (API Fénix)

- Server: `mcp/fenix_mcp/server.py`, registered as `fenix-<slug>`. Read-only: it always requests a token with scope `r`.
- Shop (premise) id: env `FENIX_PREMISE_ID`. Docs: <https://api.sklik.cz/fenix/docs>.
- Tools: `shop_overview`, `diagnostics`, `shop_items`, `request_statistics` then `report`.
- `dayBudget` is in halers. `notVisible` can read 100 % while the campaign serves – it does not prove an outage.
- Reviews and GDPR revocation are left out on purpose.
