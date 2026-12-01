"""Heureka API Gateway MCP server for one client (https://api.heureka.group/docs) – heureka.cz and heureka.sk.

Conversion Measurement reports and Offers updates. One token per portal, in HEUREKA_TOKEN_FILE as lines HeurekaCZ = "…" and
HeurekaSK = "…"; never sum CZ and SK money, CZ is CZK and SK is EUR.

Guardrails, as in the other local servers:
  - update_offers defaults to dry_run=True and returns the request. The API has no validate-only mode, so a dry run
    checks inputs locally. A value goes live with dry_run=False, only after the operator approves the exact items.
  - `availability` is refused: per the API docs, using it switches the shop's availability XML feed off (if the client sends one), and availability would then come from this API only.
  - processing is asynchronous: accepted=true only means received. Verify with item_state.
"""

import collections
import datetime as dt
import os
import re
import time

import requests
from fastmcp import FastMCP

API = "https://api.heureka.group"
TOKEN_FILE = os.environ["HEUREKA_TOKEN_FILE"]
CURRENCY = {"cz": "CZK", "sk": "EUR"}
MAX_DAYS = 31
MAX_UPDATE_BATCH = 100
GROUPS = {"item": lambda c: (c["shop_item"].get("id"), c["shop_item"].get("name")),
          "category": lambda c: ((c.get("portal_category") or {}).get("name"),),
          "source": lambda c: (c.get("click_source"),), "date": lambda c: (c.get("date"),)}

mcp = FastMCP(f"heureka-{os.environ.get('CLIENT_SLUG', 'client')}")


def _token(country: str) -> str:
    if country not in CURRENCY:
        raise RuntimeError(f"country must be cz or sk, got {country!r}")
    m = re.search(rf'^\s*Heureka{country}\s*=\s*"([^"]+)"', open(TOKEN_FILE).read(), re.M | re.I)
    if not m:
        raise RuntimeError(f"no Heureka{country.upper()} token in {TOKEN_FILE}")
    return re.sub(r"^Basic\s+", "", m.group(1))


def _call(country: str, method: str, path: str, **kw) -> dict:
    for _ in range(4):
        r = requests.request(method, API + path, headers={"Authorization": "Basic " + _token(country)}, timeout=120, **kw)
        if r.status_code in (429, 529):
            time.sleep(min(int(r.headers.get("Retry-After", "10")), 120))
            continue
        if r.status_code != 200:
            raise RuntimeError(f"Heureka {r.status_code} {path}: {r.text[:400]} (x-request-id {r.headers.get('x-request-id')})")
        return r.json()
    raise RuntimeError(f"Heureka {path}: still rate limited after retries")


def _conversions(country: str, date_from: str, date_to: str) -> list:
    start, end = dt.date.fromisoformat(date_from), dt.date.fromisoformat(date_to)
    if end < start or (end - start).days >= MAX_DAYS:
        raise RuntimeError(f"date range must be 1–{MAX_DAYS} days")
    out = []
    for i in range((end - start).days + 1):
        day = (start + dt.timedelta(i)).isoformat()
        out += _call(country, "GET", "/v1/reports/conversions", params={"date": day})["conversions"]
    return out


@mcp.tool
def conversions_summary(country: str, date_from: str, date_to: str, group_by: str = "item", search: str = "", limit: int = 50) -> dict:
    """Heureka Conversion Measurement for cz or sk: visits, cost without VAT, orders, revenue, COS, sorted by cost.
    group_by: item, category, source, date. search: part of the shop item name or id (case-insensitive).
    Up to 31 days, one API call per day; a day is a Europe/Prague calendar day. Money in CURRENCY of the portal."""
    if group_by not in GROUPS:
        raise RuntimeError(f"group_by must be one of {list(GROUPS)}")
    rows = _conversions(country, date_from, date_to)
    if search:
        q = search.lower()
        rows = [c for c in rows if q in (c["shop_item"].get("name") or "").lower() or q in (c["shop_item"].get("id") or "").lower()]
    agg = collections.defaultdict(lambda: collections.Counter())
    for c in rows:
        a = agg[GROUPS[group_by](c)]
        a["visits"] += c["visits"]["total"]; a["free_visits"] += c["visits"]["free"]; a["orders"] += c["orders"]["total"]
        a["cost"] += c["costs_without_vat"]["total"]; a["bidded_cost"] += c["costs_without_vat"]["bidded"]; a["revenue"] += c["revenue"]["total"]
    table = [{"key": " | ".join(str(x) for x in k), **{m: round(v, 2) for m, v in a.items()},
              "cos_pct": round(a["cost"] / a["revenue"] * 100, 1) if a["revenue"] else None}
             for k, a in sorted(agg.items(), key=lambda kv: -kv[1]["cost"])]
    total = sum(agg.values(), collections.Counter())
    return {"currency": CURRENCY[country], "groups": len(table), "total": {k: round(v, 2) for k, v in total.items()}, "rows": table[:limit]}


@mcp.tool
def item_state(country: str, item_ids: list) -> list:
    """Overrides currently applied through update_offers (1–100 shop item ids). An empty `fields` means nothing is
    applied; it does not say whether the item exists or is listed on Heureka."""
    return _call(country, "GET", "/v1/shopItems/state", params={"itemId": item_ids})["shopItems"]


@mcp.tool
def update_offers(country: str, items: list, dry_run: bool = True) -> dict:
    """Override `price` (regular gross price) and/or `maxClickPrice` (max CPC) until the next change; null retracts
    back to the feed value. items: [{"itemId": "123", "fields": {"maxClickPrice": 4.5}}], at most 100.
    Affects live prices and spend. dry_run=True (default) only returns what would be sent. `availability` is refused."""
    if not items or len(items) > MAX_UPDATE_BATCH:
        raise RuntimeError(f"1–{MAX_UPDATE_BATCH} items per call")
    for it in items:
        fields = it.get("fields") or {}
        if "availability" in fields:
            raise RuntimeError("availability refused: it would switch off the shop's availability XML feed")
        if not it.get("itemId") or not fields or set(fields) - {"price", "maxClickPrice"}:
            raise RuntimeError(f"each item needs itemId and fields with price and/or maxClickPrice: {it}")
    body = {"shopItems": items}
    if dry_run:
        return {"mode": "DRY RUN – nothing sent, the API has no validate-only mode", "portal": country, "currency": CURRENCY[country], "request": body}
    res = _call(country, "PATCH", "/v1/shopItems", json=body)["shopItems"]
    return {"mode": "SUBMITTED – asynchronous, verify with item_state", "rejected": [r["itemId"] for r in res if not r["accepted"]], "results": res}


if __name__ == "__main__":
    mcp.run()
