"""Google Search Console MCP server for one client only – read-only, own login (gsc_mcp/login.py, token in gsc_token.json).

Project-scoped in .mcp.json like the other <role>-<slug> servers. The scope is webmasters.readonly, there is no write
tool, and only properties whose URL contains GSC_SITE_FILTER (client.json → client.link_marker) are visible or queryable.
"""

import json
import os
import time
from urllib.parse import quote

import requests
from fastmcp import FastMCP

TOKEN_FILE = os.environ["GSC_TOKEN_FILE"]
CLIENT_FILE = os.path.expanduser(os.environ.get("GSC_CLIENT_FILE", "~/.config/ppc/google-oauth-client.json"))
SITE_FILTER = os.environ["GSC_SITE_FILTER"]
API = "https://www.googleapis.com/webmasters/v3/"
QUOTA_PROJECT = os.environ["QUOTA_PROJECT"]
CLIENT_SLUG = os.environ.get("CLIENT_SLUG", "client")

mcp = FastMCP(f"gsc-{CLIENT_SLUG}")
_state = {"token": None, "expires": 0}


def _headers() -> dict:
    if time.time() > _state["expires"] - 60:
        c = json.load(open(CLIENT_FILE))["installed"]
        r = requests.post(c["token_uri"], timeout=60, data={"client_id": c["client_id"], "client_secret": c["client_secret"],
                          "refresh_token": json.load(open(TOKEN_FILE))["refresh_token"], "grant_type": "refresh_token"})
        if r.status_code != 200:
            raise RuntimeError(f"token refresh failed: {r.status_code} – run gsc_mcp/login.py again")
        _state.update(token=r.json()["access_token"], expires=time.time() + r.json()["expires_in"])
    return {"Authorization": "Bearer " + _state["token"], "x-goog-user-project": QUOTA_PROJECT}


def _call(method: str, url: str, **kw) -> dict:
    r = requests.request(method, url, headers=_headers(), timeout=120, **kw)
    if r.status_code != 200:
        raise RuntimeError(f"Search Console {r.status_code}: {r.text[:300]}")
    return r.json()


def _check(site: str) -> str:
    if SITE_FILTER not in site:
        raise RuntimeError(f"{site} is not a property of this client – refusing")
    return site


@mcp.tool
def list_sites() -> list:
    """Client properties in Search Console and the access level."""
    sites = _call("GET", API + "sites").get("siteEntry", [])
    return [{"site": s["siteUrl"], "permission": s["permissionLevel"]} for s in sites if SITE_FILTER in s["siteUrl"]]


@mcp.tool
def search_analytics(site: str, start_date: str, end_date: str, dimensions: list = ["query"], filters: list = [],
                     search_type: str = "web", limit: int = 100) -> list:
    """Clicks, impressions, CTR and average position. Dates YYYY-MM-DD (data lag about 2 days).
    dimensions: query, page, date, country, device. filters: [{"dimension": "query", "operator": "contains", "expression": "x"}],
    operators contains, notContains, equals, notEquals, includingRegex, excludingRegex. limit up to 25000.
    Sorted by clicks. Anonymised queries are missing, so totals by query are lower than totals by page or date."""
    body = {"startDate": start_date, "endDate": end_date, "dimensions": dimensions, "type": search_type, "rowLimit": min(limit, 25000)}
    if filters:
        body["dimensionFilterGroups"] = [{"filters": filters}]
    rows = _call("POST", f"{API}sites/{quote(_check(site), safe='')}/searchAnalytics/query", json=body).get("rows", [])
    return [{**dict(zip(dimensions, r.get("keys", []))), "clicks": r["clicks"], "impressions": r["impressions"],
             "ctr": round(r["ctr"], 4), "position": round(r["position"], 1)} for r in rows]


@mcp.tool
def inspect_url(site: str, url: str) -> dict:
    """Index status of one URL: indexed or not, last crawl, canonical, mobile usability. About 2 000 calls a day per property."""
    body = {"inspectionUrl": url, "siteUrl": _check(site), "languageCode": "cs"}
    return _call("POST", "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect", json=body).get("inspectionResult", {})


if __name__ == "__main__":
    mcp.run()
