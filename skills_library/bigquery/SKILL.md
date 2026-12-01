---
name: bigquery
description: Client BigQuery through the client-scoped bq-<slug> server (read-only) – cross-platform marketing costs, orders and company report tables, with guards against personal data and expensive queries. Use for cross-platform spend, total PNO/ROAS context or checking an evaluation against company data.
---

# BigQuery

Status: production (server); datasets are client-specific.

- Server: `mcp/bq_mcp/server.py`, registered as `bq-<slug>`. Login: the ADC credentials (cloud-platform scope);
  quota project `client.json → google.cloud_project`, jobs run in `google.bq_job_project`.
- Access groups often see whole projects (HR, finance, customers) and cannot be narrowed on the client's side, so the
  server narrows itself: allowed datasets only (`ALLOWED`), SELECT/WITH only, personal-data columns refused, dry run
  first, byte cap (default 5 GB), row cap (500). Extend `ALLOWED` only for marketing needs and note why.
- The cost table (`client.json → google.bq_cost_table`) and the useful report tables, their size, refresh time and
  caveats → `CLIENT.md`, section "Measurement quirks" / "Budgets & plans".

## Rules

- **Currency per row** – cost tables often mix currencies (e.g. one platform billed in EUR). Never sum across
  currencies; convert only with `client.json → fx` and say so.
- Orders and customers: aggregate only, never pull row-level personal data.
- Big tables: always filter on the partition/date column; check bytes with the dry run.
- Internal attribution models (DDA on ERP orders) usually understate channel revenue when consent hides part of the
  traffic – compare campaigns relatively, not absolutely, and do not mix them with GA4 traffic into one metric.
- Note each table's refresh time; queries before it see yesterday as incomplete.
