---
name: mergado
description: Mergado feed management – projects, rules, data imports, Google / comparison-site output feeds, rebuild timing, MQL and regex gotchas, safe testing with traced products. Use for any feed transformation, hidden or missing products, or output feed questions.
---

# Mergado

Status: hosted (vendor MCP `https://mcp.mergado.com`).

## Account

- E-shop ids and the projects in use (Google per market, comparison sites, Meta, retargeting vendors) →
  `CLIENT.md`, section "Per-platform specifics → Merchant / feeds". Discover them with `get_current_user` →
  `list_user_eshops` → `list_shop_projects`; when several shops or projects exist, ask which one.
- `mcp/ads_write_mcp/mergado_call.py <tool> '<json>'` calls a tool over HTTP and picks up a new token without
  restarting the session.
- Large reads (thousands of products): use the REST API `https://app.mergado.com/api/queries/{id}/products/` with
  pagination and the token from `secrets/mergado_token` (never printed) – MCP calls time out on big queries.

## Authentication

- Personal access token from <https://app.mergado.com/user/security/>. Header `Bearer mergado_pat_...`; a missing
  `Bearer ` prefix shows up as a bare 401.
- Token scopes cannot be edited; widening them means issuing a new token.

## Rules of the road

- **Never modify data without an explicit OK.** Read first; test with `mark_traced_product` →
  `apply_rules_to_traced_products` → `preview_rule_changes`.
- Never mark a project dirty or force a rebuild. Mergado rebuilds on its own schedule (note each project's rhythm in
  CLIENT.md).
- **New elements in the source feed show up visible in every output feed.** Hide them in all outputs as soon as they
  appear.
- Regexes run on Python `re`, not PCRE: `\x{00A0}` is invalid and `\s` already matches a non-breaking space. An invalid
  regex fails the whole rebuild and the feed stops updating.
- Variables can only be renamed through the API. To change one, delete it and recreate it with the same name.
- MQL cannot filter on output-only values (e.g. a `g:custom_label_*` set by a rule – returns 0 rows). Query by an input
  element such as `g:title` and read the value.
- Element paths are case-sensitive. Discover them with `list_project_elements`.
- MQL has no arithmetic between elements. To compare two values, compute the difference with a calc rule into a hidden
  helper element and query that (with `search_output: true`).
- Nested filters work: `PROMOTION { PROMOTION_NAME !~ "…" } | PROMOTION_PRICE > 0`.
- Tool argument quirks: `query_products` needs `query_id`; `get_export_logs` needs `project_id`;
  `assign_query_to_rule` takes no `project_id`.

## Common feed problems and their fixes

- **Sale price ≥ price** (cart promotions computed from another base price, member-only prices): Google disapproves
  ("Invalid sale price"). Safety net: calc rules into hidden helpers (`AUX_PRICE_NUM`, `AUX_SALE_NUM`,
  `AUX_SALE_DIFF`) and clear `g:sale_price` when it is not lower than `g:price` or not positive. Exclude member-only
  promotions from the sale price source.
- **Variables that resolve empty** (a promo variable missing for products with two promotions) write empty prices –
  products silently drop from comparison sites. Check rule queries against products with several promotions.
- **Zero prices** for newly listed products: hide `g:price = "0.00 <CUR>"` (or regex `^0\.00`) in every output
  project, including new ones.
- **Format converter overwrites `g:availability`** (some "universal → Google" converters reset it to `out_of_stock`):
  batch-copy `g:availability` → hidden helper *before* the converter and back *after* it. Check this in every new
  project made from such an input.
- Obsolete hiding rules with a date in their name ("hide X until …") pile up – review and delete with an OK.

## Comparison sites

- Some comparison sites read a bidding tool's output (e.g. Beed for Heureka), not the Mergado URL – check the access
  logs before assuming the bot fetches Mergado.
- Product present in the feed but missing on the site → pairing or feed URL on the site's side; see the `heureka` /
  `comparison-sites` skills.
