Read-only daily feed check for {today}. Do not change anything. Answer in the language in client.json → client.language.

Use the merchant-center skill. For every market in client.json with a Merchant Center account:
1. Latest upload of each primary data source: status, time, item count, errors.
2. Product statuses: active / disapproved / pending by destination (Shopping ads, free listings) and the top 6
   disapproval reasons with counts.
3. Compare with the previous report in reports/*_daily_feed_check.md if there is one: flag item count down > 5 %,
   disapproved up > 10 % or a new reason in the top 6.
If a feed tool (Mergado …) is enabled, also list failed imports/exports of the last 24 h.

First line: "Feed OK" or "Feed problem: <one sentence>". Then bullets per market. End with "Proposals for the operator"
(numbered, nothing applied).
