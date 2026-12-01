"""Sklik API Fénix MCP server for Seznam Nákupy (Zboží.cz), one client only – read-only (https://api.sklik.cz/fenix/docs).

Complements sklik_mcp (API Drak), which manages Search and Display and has no Nákupy data. Reads the `API Fénix` line of
FENIX_TOKEN_FILE and always asks for an access token limited to scope `r`, so writes are refused by Seznam itself.
No tool changes the feed URL, shop items, reviews, or GDPR consent. Reviews are left out: they hold personal data
and PPC does not need them.

The default rate limit is 5 requests a second and /user/token is limited separately, so the access token is reused.
Report requests create a report on Seznam's side and change nothing in the account.
"""

import os
import re
import time

import requests
from fastmcp import FastMCP

API = "https://api.sklik.cz/v1"
TOKEN_FILE = os.environ["FENIX_TOKEN_FILE"]
PREMISE = int(os.environ["FENIX_PREMISE_ID"])   # provozovna id from Sklik/Zboží admin
CLIENT_SLUG = os.environ.get("CLIENT_SLUG", "client")
KINDS = {"aggregated", "category", "item"}
GRANULARITIES = {"none", "daily", "weekly", "monthly"}

mcp = FastMCP(f"fenix-{CLIENT_SLUG}")
_state = {"token": None, "expires": 0}


def _headers() -> dict:
    if time.time() > _state["expires"] - 30:
        m = re.search(r'^\s*API\s+F[eé]nix\s*=\s*"([^"]+)"', open(TOKEN_FILE).read(), re.M | re.I)
        if not m:
            raise RuntimeError(f"no API Fénix line in {TOKEN_FILE}")
        r = requests.post(API + "/user/token", data={"grant_type": "client_credentials", "scope": "r"},
                          headers={"Authorization": "Bearer " + m.group(1), "Accept": "application/json"}, timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"Fénix token {r.status_code}: {r.text[:200]}")
        _state.update(token=r.json()["access_token"], expires=time.time() + r.json()["expires_in"])
    return {"Authorization": "Bearer " + _state["token"], "Accept": "application/json"}


def _call(method: str, path: str, **kw) -> dict:
    for _ in range(4):
        r = requests.request(method, API + path, headers=_headers(), timeout=120, **kw)
        if r.status_code == 429:
            time.sleep(min(int(r.headers.get("Retry-After", "10")), 120))
            continue
        if r.status_code not in (200, 201, 202):
            raise RuntimeError(f"Fénix {path} {r.status_code}: {r.text[:300]}")
        return r.json()
    raise RuntimeError(f"Fénix {path}: still rate limited after retries")


@mcp.tool
def shop_overview() -> dict:
    """Shop rating, Nákupy campaign status and day budget (dayBudget is in halers), feed URL and last successful import."""
    p = {"premiseId": PREMISE}
    return {"shop": _call("GET", "/nakupy/shops/", params={**p, "id": PREMISE})["items"],
            "campaigns": _call("GET", "/nakupy/campaigns/", params=p)["items"],
            "feeds": _call("GET", "/nakupy/feeds/", params=p)["items"]}


@mcp.tool
def diagnostics() -> dict:
    """Counts of offers: total, ok, error, can be improved, not visible, without category. On 5. 11. 2026 notVisible was
    100 % while the campaign served normally, so it is not proof of an outage; compare with statistics."""
    return _call("GET", "/nakupy/diagnostics/item", params={"premiseId": PREMISE})


@mcp.tool
def shop_items(item_id: str = "", paired: bool | None = None, limit: int = 20, offset: int | None = None, product_detail: bool = False) -> dict:
    """Offers in Nákupy: name, category, minCpc and the product they belong to. Search one offer with item_id (ITEM_ID).
    `paired` filters; meta.offset pages further. Its exact meaning is not documented beyond (not) paired to a product:
    paired=false returned items that had a product id, so check `product` on the item itself."""
    q = {"premiseId": PREMISE, "limit": limit}
    if item_id:
        q["itemId"] = item_id
    if paired is not None:
        q["paired"] = str(paired).lower()
    if offset is not None:
        q["offset"] = offset
    if product_detail:
        q["loadProductDetail"] = "true"
    return _call("GET", "/nakupy/shop-items/", params=q)


@mcp.tool
def request_statistics(kind: str, date_from: str, date_to: str, granularity: str = "none") -> dict:
    """Request a Nákupy statistics report, kind: aggregated, category or item. Dates YYYY-MM-DD. Generated in the
    background; read it with report(id) when finished."""
    if kind not in KINDS or granularity not in GRANULARITIES:
        raise RuntimeError(f"kind must be in {sorted(KINDS)}, granularity in {sorted(GRANULARITIES)}")
    body = {"from": date_from + "T00:00:00Z", "to": date_to + "T23:59:59Z", "format": ["json"], "granularity": granularity}
    return _call("POST", f"/nakupy/statistics/{kind}", params={"premiseId": PREMISE}, json=body)


@mcp.tool
def report(report_id: int = 0) -> dict:
    """With report_id: contents of a finished report as JSON. Without: the latest reports and their status."""
    if report_id:
        return _call("GET", f"/sklik/reports/{report_id}", params={"format": "json"})
    return _call("GET", "/sklik/reports/", params={"limit": 10, "order": "-id"})


if __name__ == "__main__":
    mcp.run()
