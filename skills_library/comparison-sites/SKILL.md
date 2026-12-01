---
name: comparison-sites
description: Price comparison and shopping sites other than Heureka and Zboží – GLAMI, Pricemania, Srovnáme.cz, Ceneo, idealo, Árukereső/Compari and similar CSS / marketplace channels. Feeds via the feed tool, CPC and reporting basics. Use when a client advertises on a comparison site or wants to add one.
---

# Comparison sites

Status: manual – no servers. Feeds go through the feed tool (Mergado or the shop platform's export); performance comes
from the site's admin exports or the client's cost table in BigQuery. Heureka has its own skill (`heureka`), Zboží.cz
is in `sklik`.

## Common pattern

1. Output feed in the site's format (feed tool project per site and market). Hide zero prices and out-of-stock items
   the same way as for Google; new source elements must be hidden in each output.
2. Category mapping to the site's taxonomy (feed tool category rules) – unmapped products often do not show.
3. Conversion measurement: the site's tracking script or S2S; check it is consented and not double-counted with GA4.
4. CPC: site-level or category-level bids in the admin; some sites support per-item CPC in the feed (`HEUREKA_CPC`-like
   elements) – record which in CLIENT.md.
5. Reporting: daily CSV exports or the cost table; never sum currencies.

## Per site (verify at onboarding)

| Site | Markets | Notes |
|---|---|---|
| GLAMI | CZ, SK, RO, GR, … | fashion/beauty only; GLAMI piXel for conversions; feed with sizes and colours; CPC per category; GLAMI also offers a CSS for Google Shopping |
| Pricemania | SK, CZ | XML feed similar to Heureka's; CPC bidding in the admin |
| Srovnáme.cz | CZ | CSS for Google Shopping too; costs often appear in the client's cost table |
| Ceneo | PL | XML feed, per-category CPC, "Kup Teraz" marketplace option |
| idealo | DE, AT, … | CSV/XML feed, CPC per category, strict price accuracy checks |
| Árukereső / Compari | HU, RO | Heureka Group sites; similar feed to Heureka |

## Rules

- Price and availability in the feed must match the web; sites penalise mismatches with suspension.
- A site's CSS for Google Shopping changes where Google clicks are billed – record which CSS each Merchant Center
  account uses (merchant-center skill).
- Spend changes on these sites (bids, budgets, new sites) need the explicit OK like any other spend.
