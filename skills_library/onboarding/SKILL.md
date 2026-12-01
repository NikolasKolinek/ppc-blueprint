---
name: onboarding
description: First session with a new client – read client.json and CLIENT.md, run setup.py --check, list what every enabled connector sees, fill the gaps in CLIENT.md by asking, run the first audit across enabled platforms and write reports/onboarding_audit.md. Use when the operator says the repo is new, asks to start with a client, or CLIENT.md is still the template.
---

# Onboarding a new client

Goal: by the end of the first session every enabled connector answers, CLIENT.md holds the facts the skills point to,
and the operator has an audit with the first proposals. **Read-only all session** – no changes to any platform.

## 1. Read the setup

- `client.json` (markets, currencies, enabled connectors, tools), `CLIENT.md` (probably the template), `CLAUDE.md`.
- `.venv/bin/python setup.py --check`: every enabled connector, its status (production / hosted / vendor / template /
  manual), missing secrets, failed logins. Fix what the operator can fix now (logins: send URLs as text).
- Template and vendor connectors: say plainly they are untested; try one harmless read; note the result.

## 2. Inventory per connector (one read each, record in CLIENT.md)

| Connector | What to list |
|---|---|
| Google Ads | accessible accounts under the MCC, the client's accounts per market, currency, time zone, active campaigns by type, conversion actions (primary/secondary), auto-tagging, final URL suffix |
| Merchant Center | accounts, data sources and what they fetch, item counts, top disapproval reasons, CSS |
| GA4 / GTM | properties (live vs empty), key events, consent mode, containers and their live version, purchase tag setup |
| Search Console | properties and access level |
| Meta | everything the login sees → mark only the client's business/ad accounts in scope, pixel, CAPI yes/no |
| Sklik / Zboží | accounts, wallet/credit, campaign types, conversion codes / SEM |
| Feed tool | e-shops and projects per output channel, rebuild rhythm |
| Comparison sites | which, feed URLs, who manages bids |
| Shop platform | order source, VAT/shipping treatment |
| BigQuery | allowed datasets, cost table, refresh time |
| Tasks / chat / mail / files | workspace, team, channels, shared folders the operator works with |

Anything a login sees outside the client → write an explicit ignore list into CLIENT.md.

## 3. Fill CLIENT.md gaps by asking

Ask the operator in one short batch (not one question per turn): approvers and their limits, naming convention, budget
plan and where it lives, do-not-touch campaigns, measurement caveats they know, who in the client team asks for what.
Write the answers into the matching CLIENT.md sections; leave unknowns under "Open questions".

## 4. First audit (read-only)

Last 30 days per enabled platform, in each currency separately:
- spend, conversions, value, ROAS/PNO by campaign type; budget-limited campaigns; campaigns with spend and no
  conversions;
- tracking health: conversion actions firing, duplicate purchase tags, consent mode, enhanced conversions / CAPI;
- feed health: active vs disapproved items, zero prices, missing categories, availability mismatches;
- structure: overlapping Shopping/PMax products, brand vs non-brand separation, negative lists, naming;
- quick wins and risks, each with the expected effect and what approval it needs.

Write `reports/onboarding_audit.md` (in the operator's language): summary, findings per platform, proposals ranked by
impact, open questions. Then propose the first scheduled read-only jobs (daily feed check, anomaly detector with the
right thresholds, weekly report) for `tools/scheduled/`.

## 5. Finish

- Comment the onboarding result on the onboarding task (tasks connector) or `reports/changelog.md`.
- Suggest saving durable operator preferences to memory only when they are about how to work, not client facts (those
  belong in CLIENT.md).
