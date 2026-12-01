# Token-based APIs

| System | Where to get it | secrets/ file | Notes |
|---|---|---|---|
| Sklik (Drak API) | Sklik → Nastavení → API → token | `sklik_token` (line 1 = token) | client.json → markets[].sklik_user_id; agency access = several user ids |
| Zboží / Nákupy (API Fénix) | Sklik → API Fénix token | `sklik_token`, line `API Fénix = "…"` | FENIX_PREMISE_ID (provozovna) is asked by setup.py |
| Heureka API Gateway | Heureka admin → API | `heureka_token`: `HeurekaCZ = "…"`, `HeurekaSK = "…"` | `availability` updates are refused on purpose |
| Beed (Dataweps) | Beed → user → API key | `heureka_token`: `DatawepsBeedCZ = "…"` | undocumented API, read-only |
| Mergado | Mergado → user → API tokens | `mergado_token` | MCP itself uses OAuth (/mcp) |
| TikTok Ads | TikTok for Business developer app → long-lived token | `tiktok_token` | advertiser ids in client.json markets[].tiktok_advertiser |
| ClickUp | Settings → Apps → API token (pk_…) | `clickup_token` | client.json tasks.workspace = team id, tasks.project = list id |
| Shopify | custom app, Admin API token (read_orders, read_products) | `shop_token` | SHOP_DOMAIN = xxx.myshopify.com |
| Shoptet | private add-on → API access token | `shop_token` | |
| WooCommerce | WooCommerce → Settings → Advanced → REST API, Read | `shop_token` = `ck_…:cs_…` | |
| Upgates | Upgates → API → login + key | `shop_token` = `login:key` | |
| LinkedIn Ads, GLAMI | no connector (manual) | – | work from exports; see the skills |

All files: chmod 600, never printed. setup.py --check lists what is missing.
