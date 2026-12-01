"""Sklik (Seznam) MCP server over the Drak JSON API v5.

Mirrors the guardrails of ads_write_mcp/server.py: every write defaults to
dry_run=True, new campaigns are always created suspended, nothing can be
deleted, and large budget changes need explicit confirmation.

Sklik has no server-side validate-only mode, so a dry run here checks the
inputs locally and returns the exact request that would be sent.

Money in the API is in halers (100 = 1 CZK); every tool takes and returns CZK.
"""

import os
import re

import requests
from fastmcp import FastMCP

BASE = "https://api.sklik.cz/drak/json/v5/"
TOKEN_FILE = os.environ["SKLIK_TOKEN_FILE"]
DEFAULT_USER_ID = int(os.environ.get("SKLIK_USER_ID", "0") or 0)

ALLOWED_STATUSES = {"active", "suspend"}
MATCH_TYPES = {"broad", "phrase", "exact"}
NEGATIVE_MATCH_TYPES = {"broad": "negativeBroad", "phrase": "negativePhrase", "exact": "negativeExact"}

# Extended text ad (eta) limits as enforced by Sklik.
HEADLINE_MAX = 30
DESCRIPTION_MAX = 90

mcp = FastMCP("sklik")

_session = None


def _halers(czk: float) -> int:
    return int(round(float(czk) * 100))


def _raw(method: str, params: list) -> dict:
    resp = requests.post(BASE + method, json=params, timeout=120)
    resp.raise_for_status()
    return resp.json()


def _login() -> str:
    global _session
    with open(TOKEN_FILE) as f:
        raw = f.read()
    # file has lines API Drak = "…" and API Fénix = "…"; a bare token also works
    m = re.search(r'^\s*API\s+Dr?a[rk]+\s*=\s*"([^"]+)"', raw, re.M | re.I)
    token = m.group(1) if m else raw.strip()
    body = _raw("client.loginByToken", [token])
    if body.get("status") != 200:
        raise RuntimeError(f"Sklik login failed: {body.get('statusMessage')}")
    _session = body["session"]
    return _session


def _call(method: str, *params, user_id: int = 0) -> dict:
    """Call a method with the user struct prepended; re-login once on 401."""
    for attempt in (1, 2):
        session = _session or _login()
        user = {"session": session}
        uid = user_id or DEFAULT_USER_ID
        if uid:
            user["userId"] = int(uid)
        body = _raw(method, [user, *params])
        if body.get("status") == 401 and attempt == 1:
            _login()
            continue
        body.pop("session", None)
        return body
    return body


def _result(body: dict, dry_run: bool = False) -> dict:
    status = body.get("status")
    diagnostics = body.get("diagnostics") or []
    # 206 means "processed with diagnostics": objects that only carry warnings
    # were still created; only error-level diagnostics mean something failed.
    errors = [d for d in diagnostics if isinstance(d, dict) and d.get("type") != "warning"]
    ok = status == 200 or (status == 206 and not errors)
    out = {"ok": ok}
    if status == 206 and ok:
        out["warnings"] = [{"field": d.get("field"), "id": d.get("id")} for d in diagnostics]
    if not ok:
        out["status"] = body.get("status")
        out["message"] = body.get("statusMessage")
        out["diagnostics"] = body.get("diagnostics")
        return out
    out["applied"] = True
    out["mode"] = "APPLIED — change is live"
    out.update({k: v for k, v in body.items() if k not in ("status", "statusMessage")})
    return out


def _campaign(campaign_id: int, user_id: int = 0) -> dict | None:
    """Fetch id, name, type and budget; campaigns.update requires the type."""
    body = _call(
        "campaigns.list",
        {"ids": [int(campaign_id)]},
        {"limit": 1, "offset": 0, "displayColumns": ["id", "name", "type", "status", "budget.dayBudget"]},
        user_id=user_id,
    )
    campaigns = body.get("campaigns") if body.get("status") == 200 else None
    return campaigns[0] if campaigns else None


def _dry(method: str, params: list) -> dict:
    return {
        "ok": True,
        "applied": False,
        "mode": "DRY RUN — validated locally, nothing sent (Sklik has no validate-only mode)",
        "would_call": method,
        "params": params,
    }


# ---------------------------------------------------------------- read


@mcp.tool()
def list_campaigns(include_suspended: bool = False, user_id: int = 0) -> dict:
    """List Sklik campaigns with type, status and daily budget (CZK).

    Args:
        include_suspended: Also list suspended campaigns. Deleted ones are never listed.
        user_id: Sklik account id; defaults to SKLIK_USER_ID (client.json → markets[].sklik_user_id).
    """
    body = _call(
        "campaigns.list",
        {"isDeleted": False},
        {
            "limit": 1000,
            "offset": 0,
            "displayColumns": ["id", "name", "type", "status", "budget.dayBudget", "createDate"],
        },
        user_id=user_id,
    )
    if body.get("status") != 200:
        return _result(body)
    campaigns = [
        {
            "id": c["id"],
            "name": c.get("name"),
            "type": c.get("type"),
            "status": c.get("status"),
            "day_budget": (c.get("budget") or {}).get("dayBudget", 0) / 100,
        }
        for c in body.get("campaigns", [])
        if include_suspended or c.get("status") == "active"
    ]
    return {"ok": True, "count": len(campaigns), "campaigns": campaigns}


@mcp.tool()
def campaign_stats(
    date_from: str, date_to: str, campaign_ids: list[int] | None = None, user_id: int = 0
) -> dict:
    """Totals per campaign for a date range: impressions, clicks, cost, conversions, value.

    Args:
        date_from: First day, YYYY-MM-DD.
        date_to: Last day, YYYY-MM-DD.
        campaign_ids: Restrict to these campaigns; all campaigns if omitted.
        user_id: Sklik account id; defaults to SKLIK_USER_ID (client.json → markets[].sklik_user_id).
    """
    restriction = {"dateFrom": date_from, "dateTo": date_to, "isDeleted": False}
    if campaign_ids:
        restriction["ids"] = [int(i) for i in campaign_ids]
    created = _call(
        "campaigns.createReport", restriction, {"statGranularity": "total"}, user_id=user_id
    )
    if created.get("status") != 200:
        return _result(created)

    body = _call(
        "campaigns.readReport",
        created["reportId"],
        {
            "offset": 0,
            "limit": 5000,
            "displayColumns": [
                "id", "name", "impressions", "clicks", "totalMoney",
                "conversions", "conversionValue",
            ],
        },
        user_id=user_id,
    )
    if body.get("status") != 200:
        return _result(body)

    rows = []
    for c in body.get("report", []):
        stats = (c.get("stats") or [{}])[0]
        cost = stats.get("totalMoney", 0) / 100
        # Unlike every other money field, conversionValue comes back in CZK.
        value = stats.get("conversionValue", 0)
        if not (stats.get("impressions") or cost):
            continue
        rows.append(
            {
                "id": c.get("id"),
                "name": c.get("name"),
                "impressions": stats.get("impressions", 0),
                "clicks": stats.get("clicks", 0),
                "cost": cost,
                "conversions": stats.get("conversions", 0),
                "conversion_value": value,
                "roas": round(value / cost, 2) if cost else None,
            }
        )
    rows.sort(key=lambda r: -r["cost"])
    return {"ok": True, "date_from": date_from, "date_to": date_to, "campaigns": rows}


# ---------------------------------------------------------------- write


@mcp.tool()
def create_search_campaign(
    name: str,
    day_budget: float,
    negative_keywords: list[str] | None = None,
    negative_match_type: str = "phrase",
    user_id: int = 0,
    dry_run: bool = True,
) -> dict:
    """Create a Sklik search (fulltext) campaign, always suspended.

    Campaign-level negatives are set here because Sklik stores them on the
    campaign itself. Enable with set_campaign_status once groups and ads exist.

    Args:
        name: Campaign name.
        day_budget: Daily budget in CZK.
        negative_keywords: Campaign-level negative keywords.
        negative_match_type: broad, phrase or exact for all negatives.
        user_id: Sklik account id; defaults to SKLIK_USER_ID (client.json → markets[].sklik_user_id).
        dry_run: True validates only. Pass False to actually apply.
    """
    if not name.strip():
        return {"ok": False, "error": "name is empty"}
    if day_budget <= 0:
        return {"ok": False, "error": "day_budget must be positive"}
    match = NEGATIVE_MATCH_TYPES.get(negative_match_type.lower())
    if not match:
        return {"ok": False, "error": f"negative_match_type must be one of {sorted(NEGATIVE_MATCH_TYPES)}"}

    campaign = {
        "name": name.strip(),
        "type": "fulltext",
        "dayBudget": _halers(day_budget),
        "status": "suspend",
    }
    if negative_keywords:
        campaign["negativeKeywords"] = [
            {"name": kw.strip(), "matchType": match} for kw in negative_keywords if kw.strip()
        ]

    if dry_run:
        return _dry("campaigns.create", [[campaign]])
    result = _result(_call("campaigns.create", [campaign], user_id=user_id))
    result["change"] = {"campaign": name.strip(), "status": "suspend", "day_budget": day_budget}
    return result


@mcp.tool()
def create_group(
    campaign_id: int, name: str, cpc: float, user_id: int = 0, dry_run: bool = True
) -> dict:
    """Create an ad group with its default max CPC.

    Args:
        campaign_id: Sklik campaign id.
        name: Group name.
        cpc: Default max CPC in CZK.
        user_id: Sklik account id; defaults to SKLIK_USER_ID (client.json → markets[].sklik_user_id).
        dry_run: True validates only. Pass False to actually apply.
    """
    if cpc <= 0:
        return {"ok": False, "error": "cpc must be positive"}
    group = {"campaignId": int(campaign_id), "name": name.strip(), "cpc": _halers(cpc)}
    if dry_run:
        return _dry("groups.create", [[group]])
    result = _result(_call("groups.create", [group], user_id=user_id))
    result["change"] = {"group": name.strip(), "cpc": cpc}
    return result


@mcp.tool()
def add_keywords(
    group_id: int,
    keywords: list[str],
    match_type: str = "phrase",
    user_id: int = 0,
    dry_run: bool = True,
) -> dict:
    """Add keywords to a group; they use the group's default CPC.

    Args:
        group_id: Sklik group id.
        keywords: Keyword texts.
        match_type: broad, phrase or exact.
        user_id: Sklik account id; defaults to SKLIK_USER_ID (client.json → markets[].sklik_user_id).
        dry_run: True validates only. Pass False to actually apply.
    """
    match_type = match_type.lower()
    if match_type not in MATCH_TYPES:
        return {"ok": False, "error": f"match_type must be one of {sorted(MATCH_TYPES)}"}
    items = [
        {"groupId": int(group_id), "name": kw.strip(), "matchType": match_type}
        for kw in keywords
        if kw.strip()
    ]
    if not items:
        return {"ok": False, "error": "keywords is empty"}
    if dry_run:
        return _dry("keywords.create", [items])
    result = _result(_call("keywords.create", items, user_id=user_id))
    result["change"] = {"match_type": match_type, "count": len(items)}
    return result


@mcp.tool()
def create_text_ad(
    group_id: int,
    headline1: str,
    headline2: str,
    description: str,
    final_url: str,
    headline3: str = "",
    description2: str = "",
    user_id: int = 0,
    dry_run: bool = True,
) -> dict:
    """Create an extended text ad (eta) in a group.

    Headlines are capped at 30 characters and descriptions at 90; an
    over-long line is reported by name before anything is sent.

    Args:
        group_id: Sklik group id.
        headline1: Required, max 30 characters.
        headline2: Required, max 30 characters.
        description: Required, max 90 characters.
        final_url: Landing page URL.
        headline3: Optional, max 30 characters.
        description2: Optional, max 90 characters.
        user_id: Sklik account id; defaults to SKLIK_USER_ID (client.json → markets[].sklik_user_id).
        dry_run: True validates only. Pass False to actually apply.
    """
    lines = {"headline1": headline1, "headline2": headline2, "headline3": headline3}
    too_long = {k: v for k, v in lines.items() if len(v) > HEADLINE_MAX}
    for k, v in (("description", description), ("description2", description2)):
        if len(v) > DESCRIPTION_MAX:
            too_long[k] = v
    if too_long:
        return {"ok": False, "error": f"over the length limit: {too_long}"}

    ad = {
        "groupId": int(group_id),
        "adType": "eta",
        "headline1": headline1,
        "headline2": headline2,
        "description": description,
        "finalUrl": final_url,
    }
    if headline3:
        ad["headline3"] = headline3
    if description2:
        ad["description2"] = description2

    if dry_run:
        return _dry("ads.create", [[ad]])
    result = _result(_call("ads.create", [ad], user_id=user_id))
    result["change"] = {"final_url": final_url}
    return result


@mcp.tool()
def set_campaign_status(
    campaign_id: int, status: str, user_id: int = 0, dry_run: bool = True
) -> dict:
    """Activate or suspend a campaign. Deleting is deliberately not offered.

    Args:
        campaign_id: Sklik campaign id.
        status: active or suspend.
        user_id: Sklik account id; defaults to SKLIK_USER_ID (client.json → markets[].sklik_user_id).
        dry_run: True validates only. Pass False to actually apply.
    """
    status = status.lower()
    if status not in ALLOWED_STATUSES:
        return {"ok": False, "error": f"status must be one of {sorted(ALLOWED_STATUSES)}"}
    current = _campaign(campaign_id, user_id)
    if not current:
        return {"ok": False, "error": f"campaign {campaign_id} not found"}
    update = {"id": int(campaign_id), "type": current["type"], "status": status}
    if dry_run:
        result = _dry("campaigns.update", [[update]])
    else:
        result = _result(_call("campaigns.update", [update], user_id=user_id))
    result["change"] = {"campaign": current.get("name"), "from": current.get("status"), "to": status}
    return result


@mcp.tool()
def set_ad_status(
    ad_ids: list[int], status: str, user_id: int = 0, dry_run: bool = True
) -> dict:
    """Activate or suspend ads, e.g. promo ads once an action ends.

    Deleting is deliberately not offered.

    Args:
        ad_ids: Sklik ad ids (up to 100 per call).
        status: active or suspend.
        user_id: Sklik account id; defaults to SKLIK_USER_ID (client.json → markets[].sklik_user_id).
        dry_run: True validates only. Pass False to actually apply.
    """
    status = status.lower()
    if status not in ALLOWED_STATUSES:
        return {"ok": False, "error": f"status must be one of {sorted(ALLOWED_STATUSES)}"}
    if not 1 <= len(ad_ids) <= 100:
        return {"ok": False, "error": "pass 1-100 ad ids"}
    updates = [{"id": int(i), "status": status} for i in ad_ids]
    if dry_run:
        result = _dry("ads.update", [updates])
    else:
        result = _result(_call("ads.update", updates, user_id=user_id))
    result["change"] = {"ads": len(updates), "to": status}
    return result


@mcp.tool()
def update_campaign_budget(
    campaign_id: int,
    day_budget: float,
    confirm_large_change: bool = False,
    user_id: int = 0,
    dry_run: bool = True,
) -> dict:
    """Change a campaign's daily budget in CZK.

    Args:
        campaign_id: Sklik campaign id.
        day_budget: New daily budget in CZK.
        confirm_large_change: Required when the change is more than 3x up or down.
        user_id: Sklik account id; defaults to SKLIK_USER_ID (client.json → markets[].sklik_user_id).
        dry_run: True validates only. Pass False to actually apply.
    """
    if day_budget <= 0:
        return {"ok": False, "error": "day_budget must be positive"}
    campaign = _campaign(campaign_id, user_id)
    if not campaign:
        return {"ok": False, "error": f"campaign {campaign_id} not found"}
    current = (campaign.get("budget") or {}).get("dayBudget", 0)
    new = _halers(day_budget)
    if current:
        ratio = new / current
        if (ratio > 3 or ratio < 1 / 3) and not confirm_large_change:
            return {
                "ok": False,
                "error": f"budget would change {ratio:.2f}x ({current / 100:,.0f} -> {day_budget:,.0f} CZK); "
                "pass confirm_large_change=True if intended",
            }
    update = {"id": int(campaign_id), "type": campaign["type"], "dayBudget": new}
    if dry_run:
        result = _dry("campaigns.update", [[update]])
    else:
        result = _result(_call("campaigns.update", [update], user_id=user_id))
    result["change"] = {"campaign": campaign.get("name"), "from": current / 100, "to": day_budget}
    return result


if __name__ == "__main__":
    mcp.run()
