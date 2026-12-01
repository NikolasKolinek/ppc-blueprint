"""TikTok Ads MCP server – STATUS: template, written without access to a TikTok for Business app; test at onboarding.

Marketing API v1.3 (https://business-api.tiktok.com/portal/docs). Long-lived access token of the operator's app in
TIKTOK_TOKEN_FILE (line 1 token; optional lines app_id = "…", secret = "…"). Advertiser ids come from client.json
(markets[].tiktok_advertiser) or the TIKTOK_ADVERTISERS env (comma-separated).
Read-only on purpose: campaign changes are done in TikTok Ads Manager after the operator's OK, or added here later
with dry_run=True defaults.
"""
import json
import os

import requests
from fastmcp import FastMCP

API = "https://business-api.tiktok.com/open_api/v1.3"
TOKEN_FILE = os.environ["TIKTOK_TOKEN_FILE"]
mcp = FastMCP(f"tiktok-{os.environ.get('CLIENT_SLUG', 'client')}")


def _allowed() -> set:
    ids = {x.strip() for x in os.environ.get("TIKTOK_ADVERTISERS", "").split(",") if x.strip()}
    cfg = os.environ.get("CLIENT_CONFIG")
    if cfg and os.path.exists(cfg):
        ids |= {str(m["tiktok_advertiser"]) for m in json.load(open(cfg)).get("markets", []) if m.get("tiktok_advertiser")}
    return ids


def _get(path: str, params: dict) -> dict:
    token = open(TOKEN_FILE).read().splitlines()[0].strip()
    r = requests.get(API + path, headers={"Access-Token": token},
                     params={k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in params.items()}, timeout=120)
    j = r.json()
    if r.status_code != 200 or j.get("code") != 0:
        raise RuntimeError(f"TikTok {path}: {j.get('code')} {j.get('message')}")
    return j["data"]


def _check(advertiser_id: str):
    if advertiser_id not in _allowed():
        raise RuntimeError(f"advertiser {advertiser_id} is not in client.json – refusing")


@mcp.tool
def campaigns(advertiser_id: str) -> list:
    """Campaigns: id, name, objective, status, budget (account currency)."""
    _check(advertiser_id)
    d = _get("/campaign/get/", {"advertiser_id": advertiser_id, "page_size": 200})
    return [{k: c.get(k) for k in ("campaign_id", "campaign_name", "objective_type", "operation_status", "budget", "budget_mode")}
            for c in d.get("list", [])]


@mcp.tool
def campaign_report(advertiser_id: str, date_from: str, date_to: str, daily: bool = False) -> list:
    """Spend, impressions, clicks, conversions and purchase value per campaign (optionally per day). Max 30 days per call.
    Money is in the advertiser's currency – never sum different currencies."""
    _check(advertiser_id)
    dims = ["campaign_id", "stat_time_day"] if daily else ["campaign_id"]
    d = _get("/report/integrated/get/", {
        "advertiser_id": advertiser_id, "report_type": "BASIC", "data_level": "AUCTION_CAMPAIGN", "dimensions": dims,
        "metrics": ["campaign_name", "spend", "impressions", "clicks", "conversion", "complete_payment", "total_complete_payment_rate"],
        "start_date": date_from, "end_date": date_to, "page_size": 1000})
    return [{**r.get("dimensions", {}), **r.get("metrics", {})} for r in d.get("list", [])]


if __name__ == "__main__":
    mcp.run()
