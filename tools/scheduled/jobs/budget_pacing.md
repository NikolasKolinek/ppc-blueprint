Read-only budget pacing for {today}. Do not change anything. Answer in the language in client.json → client.language.

Spend per campaign, last 7 days (script output, currencies per market – never sum different currencies):

{run:tools/reports/ads_spend.py 7}

Use the google-ads skill. Then:
1. If tools/detect/plan.json exists, compare the week-to-date spend with the weekly plan (convert only with
   client.json → fx and say so).
2. Campaigns spending > 120 % of their daily budget on average, and campaigns limited by budget with ROAS above the
   account median – candidates for a raise.
3. Campaigns with spend and ROAS < 1 (or 0 conversions) for 7 days – candidates for a cut or pause.
4. Today's date-sensitive items from CLIENT.md (promotions ending, scheduled changes in tools/ops/queue).

First line: one-sentence verdict (on plan / over / under). End with "Proposals for the operator": concrete campaign,
current budget, proposal, effect per day. Raising spend always needs the approver's explicit OK – say so.
