"""Dataweps Beed (Heureka bidding) MCP server for one client – read-only.

Beed has no public API documentation. The calls below were taken from its web app (beed3.dataweps.cz) and verified with
an API key in November 2026, so they can change without notice. Keys are in BEED_TOKEN_FILE: DatawepsBeedCZ = "…" and
DatawepsBeedSK = "…"; a key belongs to one instance and portal.

Read-only by construction, only the paths in this file are called. Do not add these without docs and approval:
  GET /products/{id}/pair and /unpair and GET /users/api_key?generate= are GETs that change state; regenerating the key
  cuts off whatever uses the current one. Rule changes directly move Heureka spend.
"""

import os
import re

import requests
from fastmcp import FastMCP

API = "https://beed3.dataweps.cz/api/v2"
TOKEN_FILE = os.environ["BEED_TOKEN_FILE"]
KEYS = {"cz": "DatawepsBeedCZ", "sk": "DatawepsBeedSK"}
SECRET = re.compile(r"key|token|password|secret|credential|username|uniq_name", re.I)

mcp = FastMCP(f"beed-{os.environ.get('CLIENT_SLUG', 'client')}")
_instance = {}


def _headers(country: str) -> dict:
    if country not in KEYS:
        raise RuntimeError(f"country must be cz or sk, got {country!r}")
    m = re.search(rf'^\s*{KEYS[country]}\s*=\s*"([^"]+)"', open(TOKEN_FILE).read(), re.M)
    if not m:
        raise RuntimeError(f"no {KEYS[country]} key in {TOKEN_FILE}")
    return {"Authorization": "Bearer " + m.group(1), "Accept": "application/json"}


def _logged(country: str) -> dict:
    r = requests.get(API + "/logged", headers=_headers(country), timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"Beed /logged {r.status_code}: {r.text[:200]}")
    return r.json()["current_instance"]


def _call(country: str, method: str, path: str, **kw) -> dict:
    if country not in _instance:
        _instance[country] = _logged(country)["id"]
    r = requests.request(method, API + path, headers={**_headers(country), "X-Instance-Id": str(_instance[country])}, timeout=120, **kw)
    if r.status_code != 200:
        raise RuntimeError(f"Beed {path} {r.status_code}: {r.text[:200]}")
    return r.json()


def _mask(o):
    if isinstance(o, dict):
        return {k: ("<hidden>" if SECRET.search(k) else _mask(v)) for k, v in o.items()}
    return [_mask(x) for x in o] if isinstance(o, list) else o


@mcp.tool
def instance_info(country: str = "cz") -> dict:
    """Instance name, portal, source feed URL, status and options, with keys and logins hidden. portal_info may be stale,
    check its timestamp."""
    i = _logged(country)
    return _mask({k: i.get(k) for k in ("id", "name", "portal", "active", "state", "feed_url", "options", "portal_info")})


@mcp.tool
def search_cards(query: str, country: str = "cz", page: int = 1, per_page: int = 30) -> dict:
    """Products that sit on a Heureka product card, by name, ITEM_ID, EAN or card id: item, price, bid, card id, Heureka
    URL, biddable. A product in the feed that is missing here has no card, so it is most likely unpaired on Heureka."""
    j = _call(country, "POST", "/cards", json={"query": query, "page": page, "per_page": per_page, "filter": "", "sort": "name", "order": "asc"})
    keep = ("item_id", "name", "ean", "stock", "price_vat", "feed_bid", "category", "portal_url", "card_id", "biddable")
    return {"total": j.get("total"), "items": [{k: d.get(k) for k in keep} for d in j.get("data", [])]}


@mcp.tool
def card_detail(card_id: str, country: str = "cz") -> dict:
    """One product card by card id (not ITEM_ID): position, bid, rule, competitors and statistics as Beed reports them."""
    return _mask(_call(country, "GET", f"/cards/{requests.utils.quote(card_id, safe='')}"))


if __name__ == "__main__":
    mcp.run()
