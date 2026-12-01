---
name: ga4-gtm
description: GA4 properties and Google Tag Manager containers – finding the live property, consent and attribution caveats, SPA purchase tracking quirks, GTM API limits and publishing rules. Use for analytics reports, attribution questions, conversion tracking or tag changes.
---

# GA4 and GTM

Status: production (GA4 via google-analytics MCP; GTM via REST over the ADC login, no MCP).

## GA4

- Live property per market: `client.json → markets[].ga4_property`. Accounts often hold many empty or legacy
  properties – list them once, record the live ones and the ones to ignore in `CLIENT.md`, section "Measurement
  quirks".
- With consent mode, a large share of purchases can arrive without source (Unassigned), especially when the backend
  sends purchases via Measurement Protocol. Do not optimise Ads on GA4; use the platforms' own conversions.
- Ecommerce event order varies by checkout: verify on the client's site (e.g. which step fires `begin_checkout`
  vs `add_shipping_info`) before reasoning about funnels.
- `mcp/ads_write_mcp/ga4_admin.py` is a small Admin API helper (the GA MCP is read-only).

## GTM

- Container ids and API paths (`accounts/<a>/containers/<c>`) → CLIENT.md. Read via ADC with the
  `tagmanager.readonly` scope (`.../versions:live` for what is published).
- Single-page apps (Nuxt, Next, React): `gtm.load` / Window Loaded may not fire on the thank-you page – purchase tags
  should use a custom dataLayer event.
- Free GTM allows 3 workspaces; a 4th returns a bare 429. The API allows ~30 queries per minute.
- `create_version` + `publish` is live immediately. Describe the diff and get an OK first.
- Deleting a workspace needs `tagmanager.delete.containers`; usually done in the UI.
- A workspace based on an old version silently loses entities that a later publish deleted. Sync or recreate the
  workspace from the live version before editing.
- Server-side GTM: note which tags go through it in CLIENT.md.
- When migrating a vendor's conversion tags (e.g. Seznam SEM, Meta CAPI), check for duplicate frontend + server
  events and pause one side on the switch day.
