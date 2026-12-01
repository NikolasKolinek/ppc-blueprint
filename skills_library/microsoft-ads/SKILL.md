---
name: microsoft-ads
description: Microsoft Advertising (Bing) – importing campaigns from Google Ads, UET tag and conversion goals, Shopping with Microsoft Merchant Center, API basics through the msads-<slug> server. Use for any Microsoft / Bing ads task.
---

# Microsoft Advertising

Status: template – `mcp/msads_mcp/server.py` is a scaffold written without production use; the login helper exists.
Finish and test read calls before relying on it; until then work from UI exports.

## Accounts and access

- Account ids per market: `client.json → markets[].microsoft_ads`; customer id and manager account → `CLIENT.md`.
- API: Bing Ads API v13 (SOAP; Reporting via async report requests). Needs a developer token
  (`secrets/msads_developer_token`) and an OAuth refresh token from `mcp/msads_mcp/login.py`
  (`secrets/msads_refresh.json`). Send the login URL to the operator as text.
- Market share is small in CZ/SK; check volume before building much.

## Import from Google Ads

- The UI "Import from Google Ads" copies campaigns, keywords, ads, extensions and bids; schedule it or run once.
  Review afterwards: budgets are copied in the Google currency, bid strategies map imperfectly, PMax imports as PMax
  only with a linked Microsoft Merchant Center store.
- After import, imported campaigns are live by default – import as **paused** or pause right after; enabling is a
  spend change needing the explicit OK.
- Exclude things that do not transfer: audiences, Google-only extensions, Demand Gen/Video.

## Conversion tracking

- UET tag (one per site) in GTM, conversion goals on events or destination URLs; enhanced conversions available.
- Auto-tagging `msclkid` must survive redirects; check GA4 shows `bing / cpc`.
- Consent: UET consent mode (`ad_storage`) must be wired to the CMP.

## Shopping

- Microsoft Merchant Center store; can import the Google Merchant Center feed directly (scheduled).
- Same rule as Google: one product in one campaign type (PMax vs Shopping priorities).

## Writing

- Same guardrails as Google: dry run (build the request and show it), new campaigns paused, budgets/bids only after OK.
