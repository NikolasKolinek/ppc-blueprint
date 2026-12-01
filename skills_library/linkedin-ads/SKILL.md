---
name: linkedin-ads
description: LinkedIn Ads (Campaign Manager) – structure, Insight Tag and conversions, audiences, export-based reporting. Use for B2B campaigns or any LinkedIn advertising task.
---

# LinkedIn Ads

Status: manual – no server. The Marketing API needs an approved LinkedIn developer app (Advertising API access is
reviewed by LinkedIn); until then work from Campaign Manager exports the operator drops into `imports/linkedin/`.

## Structure

- Campaign group → campaign (objective, audience, budget, bid) → ads. One objective per campaign.
- Audiences: job title / function / seniority / company lists (matched audiences), retargeting from the Insight Tag
  and lead-gen form openers. Minimum audience size 300.
- Costs are high (CPC often several EUR) – small budgets need narrow audiences and a clear conversion.

## Tracking

- Insight Tag via GTM, conversions on events or URLs; Conversions API available through partners or the API app.
- Lead Gen Forms keep leads on LinkedIn – the leads must be exported or synced to the CRM; agree who does it.

## Reporting from exports

- Campaign performance CSV export (daily, by campaign) → parse locally, convert currency per `client.json → fx`.
- Report reach/frequency and cost per lead, not ROAS, unless offline conversions are uploaded.

## Writing

Changes happen in the UI by the operator; Claude prepares the exact settings (audiences, copy, budgets) as a proposal.
