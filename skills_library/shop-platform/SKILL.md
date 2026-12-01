---
name: shop-platform
description: The client's e-shop platform through the read-only shop-platform server – Shopify (vendor), Shoptet, WooCommerce, Upgates (template), custom platforms (manual). Orders and revenue for checking ad-platform numbers, product availability and prices for feeds and landing pages. Use to verify conversions against real orders, check stock before promoting products, or read product data.
---

# Shop platform

Which platform: `client.json → connectors.shop_platform`. Server `shopify-<slug>` / `shoptet-<slug>` / `woo-<slug>` /
`upgates-<slug>` (all `mcp/shop_mcp/server.py` with `SHOP_PLATFORM`). **Read-only always** – no order, product or
price changes from here.

## What to read

- **Orders and revenue** per day / source: the ground truth for platform-reported conversions. Aggregate only; never
  pull customer names, emails, addresses. Note VAT and shipping treatment and cancelled/returned statuses.
- **Product availability and price** for promoted products before launching a deal or Shopping push; spot-check
  "out of stock" claims on the web.
- **UTM / source fields** on orders if the platform stores them – compare with GA4 and ad platforms, but remember
  consent gaps hit all of them.

## Per platform

### Shopify
Status: vendor – Admin GraphQL API with a custom-app access token (`read_orders`, `read_products`), shop domain
`<shop>.myshopify.com`. Orders older than 60 days need `read_all_orders`. Shopify also offers its own MCP servers – if
one fits read-only use, prefer it and record that.

### Shoptet
Status: template – Shoptet API via a private add-on token (premium plans); otherwise order/product CSV/XML exports
from the admin. Product XML feed URL is the usual source for feed tools.

### WooCommerce
Status: template – REST API `/wp-json/wc/v3/` with a **read-only** consumer key/secret. Plugins change order statuses
and fields; ask what is installed.

### Upgates
Status: template – REST API with login + API key; product and order endpoints.

### Custom platform
Status: manual – orders usually live in a database or BigQuery (`bigquery` skill); the product feed is the export the
feed tool reads. Describe the sources in `CLIENT.md`.
