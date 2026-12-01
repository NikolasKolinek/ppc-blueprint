---
name: meta-ads
description: Meta (Facebook/Instagram) ads through Meta's hosted MCP – which business and ad accounts are in scope, pixels and Conversions API, catalogs, write and delete rules. Use for any Meta ads task.
---

# Meta Ads

Status: hosted (`https://mcp.facebook.com/ads`, OAuth in `/mcp`).

## Scope

The operator's Meta login usually reaches ad accounts of **other clients and personal accounts** too. Only the
client's business is in scope: business id and ad accounts per market are in `client.json`
(`markets[].meta_ad_account`) and `CLIENT.md`, section "Per-platform specifics → Meta". Never query or change
anything outside them. At onboarding, list what the login sees once and write the ignore list into CLIENT.md.

- Note per account: currency (Meta accounts are often EUR even for CZ), pixel id, whether the Conversions API is live
  (`server_last_fired_time` set), catalogs (per-brand catalogs are common for manufacturer-funded campaigns).

## Writing

- Meta's hosted server has no dry run. `ads_activate_entity` / `ads_update_entity` make changes live immediately, and
  deletes (creatives, audiences, catalog products, feeds) are irreversible.
- Describe every write and get explicit approval first. Never delete without the operator naming the object.
- New campaigns are created paused; activation is a spend change and needs the explicit OK.

## Reporting

- Attribution windows differ from Google's; state the window when comparing platforms.
- Without CAPI, iOS/consent losses make Meta under-report; compare trends, not absolute ROAS against Google.
