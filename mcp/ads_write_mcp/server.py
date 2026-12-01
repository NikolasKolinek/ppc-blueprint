"""Google Ads write MCP server.

Complements Google's official read-only server with a small, explicit set of
mutations. Every mutate goes out with validateOnly=dry_run, and dry_run
defaults to True, so a tool called carelessly validates server-side and writes
nothing. Applying a change requires passing dry_run=False deliberately.
"""

import os
import re

import google.auth
import requests
from fastmcp import FastMCP
from google.auth.transport.requests import AuthorizedSession

API_VERSION = "v25"
BASE = f"https://googleads.googleapis.com/{API_VERSION}"
SCOPES = ["https://www.googleapis.com/auth/adwords"]

DEVELOPER_TOKEN = os.environ["GOOGLE_ADS_DEVELOPER_TOKEN"]
LOGIN_CUSTOMER_ID = os.environ.get("GOOGLE_ADS_LOGIN_CUSTOMER_ID", "").replace("-", "")

# Statuses a tool is allowed to set. REMOVED is deliberately excluded: it is
# irreversible through the API and there is no undo.
ALLOWED_STATUSES = {"ENABLED", "PAUSED"}
MATCH_TYPES = {"EXACT", "PHRASE", "BROAD"}

mcp = FastMCP("google-ads-write")

_session = None


def _client():
    global _session
    if _session is None:
        creds, _ = google.auth.default(scopes=SCOPES)
        s = AuthorizedSession(creds)
        s.headers["developer-token"] = DEVELOPER_TOKEN
        if LOGIN_CUSTOMER_ID:
            s.headers["login-customer-id"] = LOGIN_CUSTOMER_ID
        _session = s
    return _session


def _cid(customer_id) -> str:
    return str(customer_id).replace("-", "").strip()


def _error(resp: requests.Response) -> dict:
    """Unwrap the Google Ads error envelope into something readable."""
    try:
        body = resp.json()
    except ValueError:
        return {"ok": False, "http_status": resp.status_code, "error": resp.text[:800]}

    err = body.get("error", {})
    details = []
    for d in err.get("details", []):
        for e in d.get("errors", []):
            details.append(
                {
                    "message": e.get("message"),
                    "code": e.get("errorCode"),
                    "field": (e.get("location", {}).get("fieldPathElements")),
                }
            )
    return {
        "ok": False,
        "http_status": resp.status_code,
        "message": err.get("message"),
        "errors": details or None,
    }


def _search(customer_id, query: str) -> list[dict]:
    resp = _client().post(
        f"{BASE}/customers/{_cid(customer_id)}/googleAds:search", json={"query": query}
    )
    resp.raise_for_status()
    return resp.json().get("results", [])


def _mutate(customer_id, service: str, operations: list, dry_run: bool) -> dict:
    """POST to a :mutate endpoint. validateOnly mirrors dry_run."""
    resp = _client().post(
        f"{BASE}/customers/{_cid(customer_id)}/{service}:mutate",
        json={"validateOnly": bool(dry_run), "operations": operations},
    )
    if resp.status_code != 200:
        return _error(resp)

    body = resp.json()
    return {
        "ok": True,
        "applied": not dry_run,
        "mode": "DRY RUN — validated server-side, nothing written"
        if dry_run
        else "APPLIED — change is live",
        "results": body.get("results", []),
    }


@mcp.tool()
def set_campaign_status(
    customer_id: str, campaign_id: str, status: str, dry_run: bool = True
) -> dict:
    """Pause or enable a campaign.

    Args:
        customer_id: Ads account id, dashes optional.
        campaign_id: Numeric campaign id.
        status: ENABLED or PAUSED.
        dry_run: True validates only. Pass False to actually apply.
    """
    status = status.upper()
    if status not in ALLOWED_STATUSES:
        return {"ok": False, "error": f"status must be one of {sorted(ALLOWED_STATUSES)}"}

    rows = _search(
        customer_id,
        "SELECT campaign.id, campaign.name, campaign.status FROM campaign "
        f"WHERE campaign.id = {int(campaign_id)}",
    )
    if not rows:
        return {"ok": False, "error": f"campaign {campaign_id} not found"}
    current = rows[0]["campaign"]

    result = _mutate(
        customer_id,
        "campaigns",
        [
            {
                "update": {
                    "resourceName": f"customers/{_cid(customer_id)}/campaigns/{int(campaign_id)}",
                    "status": status,
                },
                "updateMask": "status",
            }
        ],
        dry_run,
    )
    result["change"] = {
        "campaign": current.get("name"),
        "from": current.get("status"),
        "to": status,
    }
    return result


@mcp.tool()
def set_ad_group_status(
    customer_id: str, ad_group_id: str, status: str, dry_run: bool = True
) -> dict:
    """Pause or enable an ad group.

    Args:
        customer_id: Ads account id, dashes optional.
        ad_group_id: Numeric ad group id.
        status: ENABLED or PAUSED.
        dry_run: True validates only. Pass False to actually apply.
    """
    status = status.upper()
    if status not in ALLOWED_STATUSES:
        return {"ok": False, "error": f"status must be one of {sorted(ALLOWED_STATUSES)}"}

    rows = _search(
        customer_id,
        "SELECT ad_group.id, ad_group.name, ad_group.status FROM ad_group "
        f"WHERE ad_group.id = {int(ad_group_id)}",
    )
    if not rows:
        return {"ok": False, "error": f"ad group {ad_group_id} not found"}
    current = rows[0]["adGroup"]

    result = _mutate(
        customer_id,
        "adGroups",
        [
            {
                "update": {
                    "resourceName": f"customers/{_cid(customer_id)}/adGroups/{int(ad_group_id)}",
                    "status": status,
                },
                "updateMask": "status",
            }
        ],
        dry_run,
    )
    result["change"] = {
        "ad_group": current.get("name"),
        "from": current.get("status"),
        "to": status,
    }
    return result


@mcp.tool()
def update_campaign_budget(
    customer_id: str,
    campaign_id: str,
    daily_amount: float,
    dry_run: bool = True,
    confirm_large_change: bool = False,
) -> dict:
    """Change a campaign's daily budget, in account currency (not micros).

    Budgets are shared resources: if other campaigns use the same budget, they
    are affected too. The response says how many campaigns share it.

    Args:
        customer_id: Ads account id, dashes optional.
        campaign_id: Numeric campaign id.
        daily_amount: New daily budget in account currency, e.g. 5000 for 5000 CZK.
        dry_run: True validates only. Pass False to actually apply.
        confirm_large_change: Required when the change is more than 3x up or down.
    """
    rows = _search(
        customer_id,
        "SELECT campaign.id, campaign.name, campaign_budget.id, "
        "campaign_budget.name, campaign_budget.amount_micros, "
        "campaign_budget.reference_count FROM campaign "
        f"WHERE campaign.id = {int(campaign_id)}",
    )
    if not rows:
        return {"ok": False, "error": f"campaign {campaign_id} not found"}

    budget = rows[0]["campaignBudget"]
    budget_id = budget["id"]
    current_micros = int(budget.get("amountMicros", 0))
    new_micros = int(round(float(daily_amount) * 1_000_000))
    shared_by = int(budget.get("referenceCount", 1))

    if current_micros:
        ratio = new_micros / current_micros
        if (ratio > 3 or ratio < 1 / 3) and not confirm_large_change:
            return {
                "ok": False,
                "error": (
                    f"budget would change {ratio:.2f}x "
                    f"({current_micros / 1e6:,.0f} -> {new_micros / 1e6:,.0f}). "
                    "Pass confirm_large_change=True if that is intended."
                ),
            }

    result = _mutate(
        customer_id,
        "campaignBudgets",
        [
            {
                "update": {
                    "resourceName": f"customers/{_cid(customer_id)}/campaignBudgets/{budget_id}",
                    "amountMicros": str(new_micros),
                },
                "updateMask": "amountMicros",
            }
        ],
        dry_run,
    )
    result["change"] = {
        "campaign": rows[0]["campaign"].get("name"),
        "budget_name": budget.get("name"),
        "from": current_micros / 1e6,
        "to": new_micros / 1e6,
        "campaigns_sharing_this_budget": shared_by,
    }
    if shared_by > 1:
        result["warning"] = (
            f"This budget is shared by {shared_by} campaigns; all of them are affected."
        )
    return result


@mcp.tool()
def add_negative_keywords(
    customer_id: str,
    keywords: list[str],
    campaign_id: str = "",
    ad_group_id: str = "",
    match_type: str = "PHRASE",
    dry_run: bool = True,
) -> dict:
    """Add negative keywords at campaign or ad group level.

    Provide exactly one of campaign_id or ad_group_id.

    Args:
        customer_id: Ads account id, dashes optional.
        keywords: Keyword texts to exclude.
        campaign_id: Numeric campaign id, for campaign-level negatives.
        ad_group_id: Numeric ad group id, for ad-group-level negatives.
        match_type: EXACT, PHRASE or BROAD.
        dry_run: True validates only. Pass False to actually apply.
    """
    if bool(campaign_id) == bool(ad_group_id):
        return {"ok": False, "error": "provide exactly one of campaign_id or ad_group_id"}
    match_type = match_type.upper()
    if match_type not in MATCH_TYPES:
        return {"ok": False, "error": f"match_type must be one of {sorted(MATCH_TYPES)}"}
    if not keywords:
        return {"ok": False, "error": "keywords is empty"}

    cid = _cid(customer_id)
    if campaign_id:
        service = "campaignCriteria"
        parent = {"campaign": f"customers/{cid}/campaigns/{int(campaign_id)}"}
    else:
        service = "adGroupCriteria"
        parent = {"adGroup": f"customers/{cid}/adGroups/{int(ad_group_id)}"}

    operations = [
        {
            "create": {
                **parent,
                "negative": True,
                "keyword": {"text": kw, "matchType": match_type},
            }
        }
        for kw in keywords
    ]

    result = _mutate(customer_id, service, operations, dry_run)
    result["change"] = {
        "level": "campaign" if campaign_id else "ad_group",
        "match_type": match_type,
        "keywords": keywords,
    }
    return result


@mcp.tool()
def update_keyword_bid(
    customer_id: str,
    ad_group_id: str,
    criterion_id: str,
    cpc_bid: float,
    dry_run: bool = True,
) -> dict:
    """Change the max CPC bid on a keyword, in account currency (not micros).

    Args:
        customer_id: Ads account id, dashes optional.
        ad_group_id: Numeric ad group id.
        criterion_id: Numeric criterion id of the keyword.
        cpc_bid: New max CPC in account currency, e.g. 12.5 for 12.50 CZK.
        dry_run: True validates only. Pass False to actually apply.
    """
    resource = f"customers/{_cid(customer_id)}/adGroupCriteria/{int(ad_group_id)}~{int(criterion_id)}"
    rows = _search(
        customer_id,
        "SELECT ad_group_criterion.criterion_id, ad_group_criterion.keyword.text, "
        "ad_group_criterion.cpc_bid_micros FROM ad_group_criterion "
        f"WHERE ad_group_criterion.criterion_id = {int(criterion_id)} "
        f"AND ad_group.id = {int(ad_group_id)}",
    )
    current = rows[0]["adGroupCriterion"] if rows else {}
    new_micros = int(round(float(cpc_bid) * 1_000_000))

    result = _mutate(
        customer_id,
        "adGroupCriteria",
        [
            {
                "update": {"resourceName": resource, "cpcBidMicros": str(new_micros)},
                "updateMask": "cpcBidMicros",
            }
        ],
        dry_run,
    )
    result["change"] = {
        "keyword": current.get("keyword", {}).get("text"),
        "from": int(current.get("cpcBidMicros", 0)) / 1e6 or None,
        "to": new_micros / 1e6,
    }
    return result


def _mutate_multi(customer_id, operations: list, dry_run: bool) -> dict:
    """POST to GoogleAdsService:mutate so operations can reference each other.

    Resources created in the same call are chained with temporary negative ids
    (customers/X/campaigns/-2). The whole list is atomic: either every operation
    applies or none does.
    """
    resp = _client().post(
        f"{BASE}/customers/{_cid(customer_id)}/googleAds:mutate",
        json={
            "validateOnly": bool(dry_run),
            "partialFailure": False,
            "mutateOperations": operations,
        },
    )
    if resp.status_code != 200:
        return _error(resp)

    body = resp.json()
    return {
        "ok": True,
        "applied": not dry_run,
        "mode": "DRY RUN — validated server-side, nothing written"
        if dry_run
        else "APPLIED — change is live",
        "results": body.get("mutateOperationResponses", []),
    }


@mcp.tool()
def create_shopping_campaign(
    customer_id: str,
    name: str,
    merchant_id: str,
    feed_label: str,
    priority: int,
    daily_budget: float,
    cpc_bid: float,
    geo_target_id: int = 2203,
    dry_run: bool = True,
) -> dict:
    """Create a standard Shopping campaign, always PAUSED, with Manual CPC.

    Builds budget, campaign, geo targeting, ad group, product ad and an
    "all products" listing group root in one atomic call, so a partial
    skeleton can never be left behind.

    Campaign priority is what lets several Shopping campaigns over the same
    feed arbitrate queries between themselves: Google consults the higher
    priority first, and negative keywords there push queries down to the next
    one. Manual CPC is deliberate — smart bidding sets its own per-auction bid
    and erases the bid difference the priority structure depends on.

    The campaign is created PAUSED and this tool cannot enable it; use
    set_campaign_status for that, after checking the setup.

    Args:
        customer_id: Ads account id, dashes optional.
        name: Campaign name. Must be unique in the account.
        merchant_id: Merchant Center account id supplying the products.
        feed_label: Merchant Center feed label to draw from, e.g. VYPRODEJ.
        priority: 0 (low) to 3. Higher priority is consulted first.
        daily_budget: Daily budget in account currency, e.g. 1200 for 1200 CZK.
        cpc_bid: Ad group max CPC in account currency, e.g. 2.5 for 2.50 CZK.
        geo_target_id: Geo target constant. 2203 Czechia, 2703 Slovakia.
        dry_run: True validates only. Pass False to actually apply.
    """
    if priority not in (0, 1, 2, 3):
        return {"ok": False, "error": "priority must be 0, 1, 2 or 3"}
    if daily_budget <= 0 or cpc_bid <= 0:
        return {"ok": False, "error": "daily_budget and cpc_bid must be positive"}
    if not feed_label.strip():
        return {"ok": False, "error": "feed_label is required"}

    cid = _cid(customer_id)
    clash = _search(
        customer_id,
        "SELECT campaign.id FROM campaign "
        f"WHERE campaign.name = '{name}' AND campaign.status != 'REMOVED'",
    )
    if clash:
        return {"ok": False, "error": f"a campaign named {name!r} already exists"}

    budget_micros = int(round(float(daily_budget) * 1_000_000))
    bid_micros = int(round(float(cpc_bid) * 1_000_000))
    budget_rn = f"customers/{cid}/campaignBudgets/-1"
    campaign_rn = f"customers/{cid}/campaigns/-2"
    ad_group_rn = f"customers/{cid}/adGroups/-3"

    operations = [
        {
            "campaignBudgetOperation": {
                "create": {
                    "resourceName": budget_rn,
                    "name": f"{name} — budget",
                    "amountMicros": str(budget_micros),
                    "deliveryMethod": "STANDARD",
                    "explicitlyShared": False,
                }
            }
        },
        {
            "campaignOperation": {
                "create": {
                    "resourceName": campaign_rn,
                    "name": name,
                    "status": "PAUSED",
                    "advertisingChannelType": "SHOPPING",
                    "campaignBudget": budget_rn,
                    # Required on every new campaign since the EU political
                    # advertising regulation; the API rejects a create without it.
                    "containsEuPoliticalAdvertising": (
                        "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING"
                    ),
                    "manualCpc": {"enhancedCpcEnabled": False},
                    "shoppingSetting": {
                        "merchantId": str(int(merchant_id)),
                        "feedLabel": feed_label.strip(),
                        "campaignPriority": int(priority),
                    },
                }
            }
        },
        {
            "campaignCriterionOperation": {
                "create": {
                    "campaign": campaign_rn,
                    "location": {
                        "geoTargetConstant": f"geoTargetConstants/{int(geo_target_id)}"
                    },
                }
            }
        },
        {
            "adGroupOperation": {
                "create": {
                    "resourceName": ad_group_rn,
                    "name": f"{name} — all products",
                    "campaign": campaign_rn,
                    "type": "SHOPPING_PRODUCT_ADS",
                    "cpcBidMicros": str(bid_micros),
                    "status": "ENABLED",
                }
            }
        },
        {
            "adGroupAdOperation": {
                "create": {
                    "adGroup": ad_group_rn,
                    "status": "ENABLED",
                    "ad": {"shoppingProductAd": {}},
                }
            }
        },
        {
            "adGroupCriterionOperation": {
                "create": {
                    "adGroup": ad_group_rn,
                    "status": "ENABLED",
                    "listingGroup": {"type": "UNIT"},
                    "cpcBidMicros": str(bid_micros),
                }
            }
        },
    ]

    result = _mutate_multi(customer_id, operations, dry_run)
    result["change"] = {
        "campaign": name,
        "status": "PAUSED",
        "merchant_id": str(merchant_id),
        "feed_label": feed_label.strip(),
        "priority": int(priority),
        "daily_budget": budget_micros / 1e6,
        "cpc_bid": bid_micros / 1e6,
        "geo_target_id": int(geo_target_id),
        "bidding": "MANUAL_CPC",
    }
    return result


@mcp.tool()
def create_search_campaign(
    customer_id: str,
    name: str,
    daily_budget: float,
    geo_target_id: int = 2203,
    language_id: int = 1021,
    dry_run: bool = True,
) -> dict:
    """Create a Search campaign, always PAUSED, with Manual CPC.

    Search only — the Search partner network and Display expansion are both
    switched off, so spend cannot leak to placements nobody chose. Bids are
    set per ad group, which is what lets one campaign price informational
    traffic differently from commercial traffic.

    The campaign is created PAUSED and this tool cannot enable it; use
    set_campaign_status for that, after the ad groups and ads are in place.

    Args:
        customer_id: Ads account id, dashes optional.
        name: Campaign name. Must be unique in the account.
        daily_budget: Daily budget in account currency, e.g. 2000 for 2000 CZK.
        geo_target_id: Geo target constant. 2203 Czechia, 2703 Slovakia.
        language_id: Language constant. 1021 Czech, 1000 English.
        dry_run: True validates only. Pass False to actually apply.
    """
    if daily_budget <= 0:
        return {"ok": False, "error": "daily_budget must be positive"}

    cid = _cid(customer_id)
    clash = _search(
        customer_id,
        "SELECT campaign.id FROM campaign "
        f"WHERE campaign.name = '{name}' AND campaign.status != 'REMOVED'",
    )
    if clash:
        return {"ok": False, "error": f"a campaign named {name!r} already exists"}

    budget_micros = int(round(float(daily_budget) * 1_000_000))
    budget_rn = f"customers/{cid}/campaignBudgets/-1"
    campaign_rn = f"customers/{cid}/campaigns/-2"

    operations = [
        {
            "campaignBudgetOperation": {
                "create": {
                    "resourceName": budget_rn,
                    "name": f"{name} — budget",
                    "amountMicros": str(budget_micros),
                    "deliveryMethod": "STANDARD",
                    "explicitlyShared": False,
                }
            }
        },
        {
            "campaignOperation": {
                "create": {
                    "resourceName": campaign_rn,
                    "name": name,
                    "status": "PAUSED",
                    "advertisingChannelType": "SEARCH",
                    "campaignBudget": budget_rn,
                    "containsEuPoliticalAdvertising": (
                        "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING"
                    ),
                    "manualCpc": {"enhancedCpcEnabled": False},
                    "networkSettings": {
                        "targetGoogleSearch": True,
                        "targetSearchNetwork": False,
                        "targetContentNetwork": False,
                        "targetPartnerSearchNetwork": False,
                    },
                }
            }
        },
        {
            "campaignCriterionOperation": {
                "create": {
                    "campaign": campaign_rn,
                    "location": {
                        "geoTargetConstant": f"geoTargetConstants/{int(geo_target_id)}"
                    },
                }
            }
        },
        {
            "campaignCriterionOperation": {
                "create": {
                    "campaign": campaign_rn,
                    "language": {
                        "languageConstant": f"languageConstants/{int(language_id)}"
                    },
                }
            }
        },
    ]

    result = _mutate_multi(customer_id, operations, dry_run)
    result["change"] = {
        "campaign": name,
        "status": "PAUSED",
        "daily_budget": budget_micros / 1e6,
        "bidding": "MANUAL_CPC",
        "networks": "Google Search only",
        "geo_target_id": int(geo_target_id),
        "language_id": int(language_id),
    }
    return result


@mcp.tool()
def create_ad_group(
    customer_id: str,
    campaign_id: str,
    name: str,
    cpc_bid: float,
    dry_run: bool = True,
) -> dict:
    """Create a Search ad group with its own max CPC.

    Args:
        customer_id: Ads account id, dashes optional.
        campaign_id: Numeric campaign id the ad group belongs to.
        name: Ad group name. Must be unique within the campaign.
        cpc_bid: Max CPC in account currency, e.g. 8 for 8 CZK.
        dry_run: True validates only. Pass False to actually apply.
    """
    if cpc_bid <= 0:
        return {"ok": False, "error": "cpc_bid must be positive"}

    cid = _cid(customer_id)
    bid_micros = int(round(float(cpc_bid) * 1_000_000))
    result = _mutate(
        customer_id,
        "adGroups",
        [
            {
                "create": {
                    "name": name,
                    "campaign": f"customers/{cid}/campaigns/{int(campaign_id)}",
                    "type": "SEARCH_STANDARD",
                    "cpcBidMicros": str(bid_micros),
                    "status": "ENABLED",
                }
            }
        ],
        dry_run,
    )
    result["change"] = {"ad_group": name, "cpc_bid": bid_micros / 1e6}
    return result


@mcp.tool()
def add_keywords(
    customer_id: str,
    ad_group_id: str,
    keywords: list[str],
    match_type: str = "PHRASE",
    dry_run: bool = True,
) -> dict:
    """Add positive keywords to a Search ad group.

    Args:
        customer_id: Ads account id, dashes optional.
        ad_group_id: Numeric ad group id.
        keywords: Keyword texts to target.
        match_type: EXACT, PHRASE or BROAD.
        dry_run: True validates only. Pass False to actually apply.
    """
    match_type = match_type.upper()
    if match_type not in MATCH_TYPES:
        return {"ok": False, "error": f"match_type must be one of {sorted(MATCH_TYPES)}"}
    if not keywords:
        return {"ok": False, "error": "keywords is empty"}

    cid = _cid(customer_id)
    operations = [
        {
            "create": {
                "adGroup": f"customers/{cid}/adGroups/{int(ad_group_id)}",
                "status": "ENABLED",
                "keyword": {"text": kw, "matchType": match_type},
            }
        }
        for kw in keywords
    ]
    result = _mutate(customer_id, "adGroupCriteria", operations, dry_run)
    result["change"] = {"match_type": match_type, "count": len(keywords)}
    return result


@mcp.tool()
def create_responsive_search_ad(
    customer_id: str,
    ad_group_id: str,
    final_url: str,
    headlines: list[str],
    descriptions: list[str],
    path1: str = "",
    path2: str = "",
    headline_pins: dict[str, int] | None = None,
    dry_run: bool = True,
) -> dict:
    """Create a responsive search ad in an ad group.

    Google requires at least 3 headlines and 2 descriptions; headlines are
    capped at 30 characters and descriptions at 90. Those limits are checked
    here so an over-long line is reported by name rather than as an opaque
    API error.

    Args:
        customer_id: Ads account id, dashes optional.
        ad_group_id: Numeric ad group id.
        final_url: Landing page URL.
        headlines: 3-15 headlines, max 30 characters each.
        descriptions: 2-4 descriptions, max 90 characters each.
        path1: Optional display-URL path segment, max 15 characters.
        path2: Optional second display-URL path segment, max 15 characters.
        headline_pins: Optional {headline text: position 1-3}. Several headlines
            pinned to one position rotate within it.
        dry_run: True validates only. Pass False to actually apply.
    """
    pins = headline_pins or {}
    unknown = [h for h in pins if h not in headlines]
    if unknown:
        return {"ok": False, "error": f"pinned headlines not in headlines: {unknown}"}
    bad = {h: p for h, p in pins.items() if p not in (1, 2, 3)}
    if bad:
        return {"ok": False, "error": f"pin positions must be 1-3: {bad}"}
    if not 3 <= len(headlines) <= 15:
        return {"ok": False, "error": f"need 3-15 headlines, got {len(headlines)}"}
    if not 2 <= len(descriptions) <= 4:
        return {"ok": False, "error": f"need 2-4 descriptions, got {len(descriptions)}"}

    # Keyword insertion counts as its default text, as Google measures it.
    shown = lambda t: re.sub(r"\{keyword:([^}]*)\}", r"\1", t, flags=re.I)
    too_long = [h for h in headlines if len(shown(h)) > 30]
    if too_long:
        return {"ok": False, "error": f"headlines over 30 chars: {too_long}"}
    too_long = [d for d in descriptions if len(shown(d)) > 90]
    if too_long:
        return {"ok": False, "error": f"descriptions over 90 chars: {too_long}"}
    for label, p in (("path1", path1), ("path2", path2)):
        if p and len(p) > 15:
            return {"ok": False, "error": f"{label} over 15 chars: {p!r}"}

    cid = _cid(customer_id)
    rsa = {
        "headlines": [
            {"text": h, **({"pinnedField": f"HEADLINE_{pins[h]}"} if h in pins else {})}
            for h in headlines
        ],
        "descriptions": [{"text": d} for d in descriptions],
    }
    if path1:
        rsa["path1"] = path1
    if path2:
        rsa["path2"] = path2

    result = _mutate(
        customer_id,
        "adGroupAds",
        [
            {
                "create": {
                    "adGroup": f"customers/{cid}/adGroups/{int(ad_group_id)}",
                    "status": "ENABLED",
                    "ad": {"finalUrls": [final_url], "responsiveSearchAd": rsa},
                }
            }
        ],
        dry_run,
    )
    result["change"] = {
        "final_url": final_url,
        "headlines": len(headlines),
        "descriptions": len(descriptions),
        "pinned": pins or None,
    }
    return result


YOUNG_AGE_RANGES = ["AGE_RANGE_18_24", "AGE_RANGE_25_34"]
# Audience age dimensions take plain ages; 65+ is "no maxAge".
MIN_AGE = {"AGE_RANGE_18_24": 18, "AGE_RANGE_25_34": 25, "AGE_RANGE_35_44": 35,
           "AGE_RANGE_45_54": 45, "AGE_RANGE_55_64": 55, "AGE_RANGE_65_UP": 65}
MAX_AGE = {"AGE_RANGE_18_24": 24, "AGE_RANGE_25_34": 34, "AGE_RANGE_35_44": 44,
           "AGE_RANGE_45_54": 54, "AGE_RANGE_55_64": 64}


def _image_asset_op(cid: str, rn: str, name: str, path: str) -> dict:
    import base64

    with open(path, "rb") as f:
        data = base64.b64encode(f.read()).decode()
    return {"assetOperation": {"create": {
        "resourceName": rn, "name": name[:128], "type": "IMAGE", "imageAsset": {"data": data}}}}


@mcp.tool()
def create_display_campaign(
    customer_id: str,
    name: str,
    daily_budget: float,
    ad_groups: list[dict],
    logo_asset_id: str,
    business_name: str,
    exclude_age_ranges: list[str] | None = None,
    display_url: str = "",
    geo_target_id: int = 2203,
    language_id: int = 1021,
    end_date: str = "",
    dry_run: bool = True,
) -> dict:
    """Create a contextual Display campaign, always PAUSED, in one atomic mutate.

    Each ad group gets topic targeting (contextual - health is a restricted
    category for personalised advertising, so no audiences), optimised
    targeting off, optional age exclusions, uploaded image ads and an optional
    responsive display ad. Bidding is Maximize conversions.

    Args:
        customer_id: Ads account id, dashes optional.
        name: Campaign name, must be unused.
        daily_budget: Daily budget in account currency.
        ad_groups: List of {"name", "final_url", "topic_ids": [int],
            "image_ads": [paths], "responsive": {"headlines": [<=30, 1-5],
            "long_headline": <=90, "descriptions": [<=90, 1-5],
            "landscape_images": [paths 1.91:1], "square_images": [paths 1:1]}}.
            Image ads must use a size Google accepts (e.g. 300x250, 728x90)
            and be at most 150 KB.
        logo_asset_id: Existing square logo image asset id.
        business_name: Shown on responsive ads, max 25 characters.
        exclude_age_ranges: e.g. ["AGE_RANGE_18_24", "AGE_RANGE_25_34"].
        display_url: Shown on image ads (required by Google for them).
        geo_target_id: Location, 2203 = Czechia.
        language_id: Language, 1021 = Czech.
        end_date: Optional last day YYYY-MM-DD; the campaign stops at 23:59 that day.
        dry_run: True validates only. Pass False to actually apply.
    """
    if daily_budget <= 0 or not ad_groups:
        return {"ok": False, "error": "need a positive budget and at least one ad group"}
    problems = []
    for g in ad_groups:
        paths = list(g.get("image_ads", []))
        rsp = g.get("responsive")
        if rsp:
            paths += rsp.get("landscape_images", []) + rsp.get("square_images", [])
            if not 1 <= len(rsp.get("headlines", [])) <= 5 or not 1 <= len(rsp.get("descriptions", [])) <= 5:
                problems.append(f"{g['name']}: responsive needs 1-5 headlines and descriptions")
            problems += [f"{g['name']}: headline >30 {h!r}" for h in rsp.get("headlines", []) if len(h) > 30]
            problems += [f"{g['name']}: description >90 {d!r}" for d in rsp.get("descriptions", []) if len(d) > 90]
            if len(rsp.get("long_headline", "")) > 90 or not rsp.get("long_headline"):
                problems.append(f"{g['name']}: long_headline missing or >90")
        problems += [f"missing file {p}" for p in paths if not os.path.isfile(p)]
        problems += [f"image ad over 150 KB: {p}" for p in g.get("image_ads", [])
                     if os.path.isfile(p) and os.path.getsize(p) > 150 * 1024]
    if problems:
        return {"ok": False, "error": problems}

    cid = _cid(customer_id)
    existing = _search(cid, "SELECT campaign.name FROM campaign WHERE campaign.status != REMOVED")
    if any(r["campaign"]["name"] == name for r in existing):
        return {"ok": False, "error": f"a campaign named {name!r} already exists"}

    budget_rn, campaign_rn = f"customers/{cid}/campaignBudgets/-1", f"customers/{cid}/campaigns/-2"
    ops = [
        {"campaignBudgetOperation": {"create": {
            "resourceName": budget_rn, "name": f"{name} budget",
            "amountMicros": str(int(round(daily_budget * 1_000_000))),
            "deliveryMethod": "STANDARD", "explicitlyShared": False}}},
        {"campaignOperation": {"create": {
            "resourceName": campaign_rn, "name": name, "status": "PAUSED",
            "advertisingChannelType": "DISPLAY", "campaignBudget": budget_rn,
            "maximizeConversions": {},
            **({"endDateTime": f"{end_date} 23:59:59"} if end_date else {}),
            "containsEuPoliticalAdvertising": "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING"}}},
        {"campaignCriterionOperation": {"create": {
            "campaign": campaign_rn, "location": {"geoTargetConstant": f"geoTargetConstants/{int(geo_target_id)}"}}}},
        {"campaignCriterionOperation": {"create": {
            "campaign": campaign_rn, "language": {"languageConstant": f"languageConstants/{int(language_id)}"}}}},
    ]
    temp = -10
    summary = []
    for g in ad_groups:
        ag_rn = f"customers/{cid}/adGroups/{temp}"; temp -= 1
        ops.append({"adGroupOperation": {"create": {
            "resourceName": ag_rn, "name": g["name"], "campaign": campaign_rn,
            "status": "ENABLED", "type": "DISPLAY_STANDARD", "optimizedTargetingEnabled": False}}})
        for t in g.get("topic_ids", []):
            ops.append({"adGroupCriterionOperation": {"create": {
                "adGroup": ag_rn, "topic": {"topicConstant": f"topicConstants/{int(t)}"}}}})
        for a in exclude_age_ranges or []:
            ops.append({"adGroupCriterionOperation": {"create": {
                "adGroup": ag_rn, "negative": True, "ageRange": {"type": a}}}})
        for p in g.get("image_ads", []):
            rn = f"customers/{cid}/assets/{temp}"; temp -= 1
            ops.append(_image_asset_op(cid, rn, f"{name} | {os.path.basename(p)}", p))
            ops.append({"adGroupAdOperation": {"create": {"adGroup": ag_rn, "status": "ENABLED", "ad": {
                "name": os.path.basename(p)[:255], "finalUrls": [g["final_url"]],
                "displayUrl": display_url, "imageAd": {"imageAsset": {"asset": rn}}}}}})
        rsp = g.get("responsive")
        if rsp:
            refs = {}
            for field, key in (("marketingImages", "landscape_images"), ("squareMarketingImages", "square_images")):
                refs[field] = []
                for p in rsp.get(key, []):
                    rn = f"customers/{cid}/assets/{temp}"; temp -= 1
                    ops.append(_image_asset_op(cid, rn, f"{name} | {os.path.basename(p)}", p))
                    refs[field].append({"asset": rn})
            ops.append({"adGroupAdOperation": {"create": {"adGroup": ag_rn, "status": "ENABLED", "ad": {
                "name": f"RDA | {g['name']}"[:255], "finalUrls": [g["final_url"]],
                "responsiveDisplayAd": {
                    **refs,
                    "squareLogoImages": [{"asset": f"customers/{cid}/assets/{int(logo_asset_id)}"}],
                    "mainColor": "#064740", "accentColor": "#064740",   # brand green of the new logo (docs/brand)
                    "headlines": [{"text": h} for h in rsp["headlines"]],
                    "longHeadline": {"text": rsp["long_headline"]},
                    "descriptions": [{"text": d} for d in rsp["descriptions"]],
                    "businessName": business_name}}}}})
        summary.append({"ad_group": g["name"], "image_ads": len(g.get("image_ads", [])),
                        "responsive": bool(rsp), "topics": g.get("topic_ids", [])})

    result = _mutate_multi(cid, ops, dry_run)
    result["change"] = {"campaign": name, "status": "PAUSED", "daily_budget": daily_budget,
                        "operations": len(ops), "ad_groups": summary}
    return result


@mcp.tool()
def create_demand_gen_campaign(
    customer_id: str,
    name: str,
    daily_budget: float,
    ad_group_name: str,
    final_url: str,
    headlines: list[str],
    descriptions: list[str],
    landscape_images: list[str],
    square_images: list[str],
    logo_asset_id: str,
    tall_portrait_images: list[str] | None = None,
    portrait_images: list[str] | None = None,
    business_name: str = "",
    extra_ad_groups: list[dict] | None = None,
    exclude_age_ranges: list[str] | None = None,
    geo_target_id: int = 2203,
    language_id: int = 1021,
    end_date: str = "",
    dry_run: bool = True,
) -> dict:
    """Create a Demand Gen campaign with image (multi-asset) ads, always PAUSED.

    Budget, campaign, ad groups (CZ location + language each), image uploads
    and ads go out as one atomic mutate, so a dry run validates everything
    including the images' aspect ratios, and a failure leaves nothing
    half-built. Bidding is Maximize conversions on all Demand Gen channels,
    like the existing DMG campaigns. Enable with set_campaign_status once checked.

    Args:
        customer_id: Ads account id, dashes optional.
        name: Campaign name, must be unused.
        daily_budget: Daily budget in account currency.
        ad_group_name: Name of the first ad group.
        final_url: Landing page of the first ad group.
        headlines: 1-5, max 40 characters each.
        descriptions: 1-5, max 90 characters each.
        landscape_images: Local file paths, 1.91:1 (e.g. 1200x628).
        square_images: Local file paths, 1:1 (e.g. 1200x1200).
        logo_asset_id: Existing 1:1 logo image asset id to reuse.
        tall_portrait_images: Optional local paths, 9:16 (e.g. 1080x1920).
        portrait_images: Optional local paths, 4:5 (e.g. 1200x1500).
        business_name: Advertiser name shown on the ad, max 25 characters.
        extra_ad_groups: More ad groups, each a dict with the same keys as the
            first one: name, final_url, headlines, descriptions,
            landscape_images, square_images, tall_portrait_images, portrait_images.
        exclude_age_ranges: e.g. ["AGE_RANGE_18_24", "AGE_RANGE_25_34"].
        geo_target_id: Location criterion, 2203 = Czechia.
        language_id: Language criterion, 1021 = Czech.
        end_date: Optional last day YYYY-MM-DD; the campaign stops at 23:59 that day.
        dry_run: True validates only. Pass False to actually apply.
    """
    if daily_budget <= 0:
        return {"ok": False, "error": "daily_budget must be positive"}
    if len(business_name) > 25:
        return {"ok": False, "error": "business_name over 25 characters"}
    groups = [{"name": ad_group_name, "final_url": final_url, "headlines": headlines,
               "descriptions": descriptions, "landscape_images": landscape_images,
               "square_images": square_images, "tall_portrait_images": tall_portrait_images or [],
               "portrait_images": portrait_images or []}] + list(extra_ad_groups or [])
    problems = []
    for g in groups:
        if not 1 <= len(g.get("headlines", [])) <= 5 or not 1 <= len(g.get("descriptions", [])) <= 5:
            problems.append(f"{g['name']}: need 1-5 headlines and 1-5 descriptions")
        problems += [f"{g['name']}: >40 {h!r}" for h in g.get("headlines", []) if len(h) > 40]
        problems += [f"{g['name']}: >90 {d!r}" for d in g.get("descriptions", []) if len(d) > 90]
        if not g.get("landscape_images") or not g.get("square_images"):
            problems.append(f"{g['name']}: need at least one landscape and one square image")
        for key in ("landscape_images", "square_images", "tall_portrait_images", "portrait_images"):
            problems += [f"missing file {p}" for p in g.get(key) or [] if not os.path.isfile(p)]
    if problems:
        return {"ok": False, "error": problems}

    cid = _cid(customer_id)
    existing = _search(cid, "SELECT campaign.name FROM campaign WHERE campaign.status != REMOVED")
    if any(r["campaign"]["name"] == name for r in existing):
        return {"ok": False, "error": f"a campaign named {name!r} already exists"}

    budget_rn = f"customers/{cid}/campaignBudgets/-1"
    campaign_rn = f"customers/{cid}/campaigns/-2"
    ops = [
        {"campaignBudgetOperation": {"create": {
            "resourceName": budget_rn, "name": f"{name} budget",
            "amountMicros": str(int(round(daily_budget * 1_000_000))),
            "deliveryMethod": "STANDARD", "explicitlyShared": False}}},
        {"campaignOperation": {"create": {
            "resourceName": campaign_rn, "name": name, "status": "PAUSED",
            "advertisingChannelType": "DEMAND_GEN", "campaignBudget": budget_rn,
            "maximizeConversions": {},
            **({"endDateTime": f"{end_date} 23:59:59"} if end_date else {}),
            "containsEuPoliticalAdvertising": "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING"}}},
    ]
    temp = -3
    summary = []
    # Demand Gen ad groups are "audience grouped": demographics cannot be added
    # as negative age criteria, only as an Audience with an age dimension.
    audience_rn = None
    if exclude_age_ranges:
        order = ["AGE_RANGE_18_24", "AGE_RANGE_25_34", "AGE_RANGE_35_44",
                 "AGE_RANGE_45_54", "AGE_RANGE_55_64", "AGE_RANGE_65_UP"]
        keep = [a for a in order if a not in exclude_age_ranges]
        if not keep or order.index(keep[-1]) - order.index(keep[0]) + 1 != len(keep):
            return {"ok": False, "error": "kept age ranges must be contiguous"}
        audience_rn = f"customers/{cid}/audiences/{temp}"; temp -= 1
        ops.append({"audienceOperation": {"create": {
            "resourceName": audience_rn, "name": f"{name} | age {keep[0][10:]}+"[:255],
            "dimensions": [{"age": {"ageRanges": [{"minAge": MIN_AGE[keep[0]], **(
                {} if keep[-1] == "AGE_RANGE_65_UP" else {"maxAge": MAX_AGE[keep[-1]]})}],
                                    "includeUndetermined": True}}]}}})
    fields = {"marketingImages": "landscape_images", "squareMarketingImages": "square_images",
              "tallPortraitMarketingImages": "tall_portrait_images", "portraitMarketingImages": "portrait_images"}
    for g in groups:
        ad_group_rn = f"customers/{cid}/adGroups/{temp}"; temp -= 1
        ops.append({"adGroupOperation": {"create": {
            "resourceName": ad_group_rn, "name": g["name"], "campaign": campaign_rn, "status": "ENABLED"}}})
        # New Demand Gen campaigns take location and language per ad group;
        # campaign-level criteria are rejected.
        ops.append({"adGroupCriterionOperation": {"create": {
            "adGroup": ad_group_rn, "location": {"geoTargetConstant": f"geoTargetConstants/{int(geo_target_id)}"}}}})
        ops.append({"adGroupCriterionOperation": {"create": {
            "adGroup": ad_group_rn, "language": {"languageConstant": f"languageConstants/{int(language_id)}"}}}})
        if audience_rn:
            ops.append({"adGroupCriterionOperation": {"create": {
                "adGroup": ad_group_rn, "audience": {"audience": audience_rn}}}})
        ad_images = {}
        for field, key in fields.items():
            refs = []
            for path in g.get(key) or []:
                asset_rn = f"customers/{cid}/assets/{temp}"; temp -= 1
                ops.append(_image_asset_op(cid, asset_rn, f"{name} | {os.path.basename(path)}", path))
                refs.append({"asset": asset_rn})
            if refs:
                ad_images[field] = refs
        ops.append({"adGroupAdOperation": {"create": {
            "adGroup": ad_group_rn, "status": "ENABLED",
            "ad": {"name": g["name"], "finalUrls": [g["final_url"]],
                   "demandGenMultiAssetAd": {
                       **ad_images,
                       "logoImages": [{"asset": f"customers/{cid}/assets/{int(logo_asset_id)}"}],
                       "headlines": [{"text": h} for h in g["headlines"]],
                       "descriptions": [{"text": d} for d in g["descriptions"]],
                       "businessName": business_name}}}}})
        summary.append({"ad_group": g["name"], "images": {k: len(v) for k, v in ad_images.items()}})

    result = _mutate_multi(cid, ops, dry_run)
    result["change"] = {"campaign": name, "status": "PAUSED", "daily_budget": daily_budget,
                        "operations": len(ops), "ad_groups": summary}
    return result


@mcp.tool()
def add_asset_group_audience_signals(
    customer_id: str,
    pairs: list[dict],
    dry_run: bool = True,
) -> dict:
    """Add audience signals to Performance Max asset groups.

    A signal is a starting hint for PMax, not a targeting restriction, so it
    widens nothing and blocks nothing. Pairs whose asset group already has
    that audience are skipped.

    Args:
        customer_id: Ads account id, dashes optional.
        pairs: [{"asset_group_id": "...", "audience_id": "..."}, ...]
        dry_run: True validates only. Pass False to actually apply.
    """
    cid = _cid(customer_id)
    existing = {
        (r["assetGroup"]["id"], r["assetGroupSignal"]["audience"]["audience"].split("/")[-1])
        for r in _search(
            cid,
            "SELECT asset_group.id, asset_group_signal.audience.audience FROM asset_group_signal "
            "WHERE asset_group_signal.audience.audience IS NOT NULL",
        )
        if "audience" in r["assetGroupSignal"]
    }
    todo = [p for p in pairs if (str(int(p["asset_group_id"])), str(int(p["audience_id"]))) not in existing]
    if not todo:
        return {"ok": True, "applied": False, "mode": "nothing to do", "skipped": len(pairs)}
    result = _mutate(
        cid,
        "assetGroupSignals",
        [{"create": {
            "assetGroup": f"customers/{cid}/assetGroups/{int(p['asset_group_id'])}",
            "audience": {"audience": f"customers/{cid}/audiences/{int(p['audience_id'])}"},
        }} for p in todo],
        dry_run,
    )
    result["change"] = {"added": len(todo), "skipped_existing": len(pairs) - len(todo)}
    return result


@mcp.tool()
def add_asset_group_search_themes(
    customer_id: str,
    asset_group_id: str,
    themes: list[str],
    dry_run: bool = True,
) -> dict:
    """Add search themes to a Performance Max asset group.

    Themes tell PMax which searches the asset group is relevant for (on top of
    the feed and landing pages). Themes already on the group are skipped; a
    theme Google rejects (policy, length) is dropped and reported rather than
    failing the rest. Google allows up to 50 per asset group.

    Args:
        customer_id: Ads account id, dashes optional.
        asset_group_id: Numeric asset group id.
        themes: Search theme texts, max 80 characters each.
        dry_run: True validates only. Pass False to actually apply.
    """
    cid = _cid(customer_id)
    agid = int(asset_group_id)
    have = {
        r["assetGroupSignal"]["searchTheme"]["text"].lower()
        for r in _search(cid, "SELECT asset_group_signal.search_theme.text FROM asset_group_signal "
                              f"WHERE asset_group.id = {agid}")
        if "searchTheme" in r["assetGroupSignal"]
    }
    todo = list(dict.fromkeys(t.strip() for t in themes if t.strip() and t.strip().lower() not in have))
    if len(have) + len(todo) > 50:
        return {"ok": False, "error": f"would exceed 50 themes ({len(have)} existing + {len(todo)} new)"}
    rejected = []
    while todo:
        result = _mutate(
            cid, "assetGroupSignals",
            [{"create": {"assetGroup": f"customers/{cid}/assetGroups/{agid}", "searchTheme": {"text": t}}} for t in todo],
            dry_run,
        )
        if result.get("ok"):
            result["change"] = {"added": todo, "rejected": rejected, "already_there": len(have)}
            return result
        bad = {
            f["index"] for e in result.get("errors", [])
            for f in (e.get("field") or []) if f.get("fieldName") == "operations" and "index" in f
        }
        if not bad:
            return result
        rejected += [{"theme": todo[i], "reason": next((e.get("message") for e in result["errors"]
                      if any(f.get("index") == i for f in (e.get("field") or []))), "")} for i in sorted(bad)]
        todo = [t for i, t in enumerate(todo) if i not in bad]
    return {"ok": True, "applied": False, "mode": "nothing to add", "change": {"rejected": rejected, "already_there": len(have)}}


@mcp.tool()
def attach_negative_list(
    customer_id: str,
    shared_set_id: str,
    campaign_ids: list[str],
    dry_run: bool = True,
) -> dict:
    """Attach a shared negative keyword list to campaigns.

    Lists are matched by id, not name - names are not unique (an account can have two
    "Brand KW" lists with very different contents), so the
    response echoes the list's name, size and a sample to check it is the
    intended one. Campaigns that already use the list are skipped.

    Args:
        customer_id: Ads account id, dashes optional.
        shared_set_id: Numeric shared set id of a NEGATIVE_KEYWORDS list.
        campaign_ids: Campaigns to attach it to.
        dry_run: True validates only. Pass False to actually apply.
    """
    cid = _cid(customer_id)
    sid = int(shared_set_id)
    info = _search(
        cid,
        "SELECT shared_set.name, shared_set.type, shared_set.status, shared_set.member_count "
        f"FROM shared_set WHERE shared_set.id = {sid}",
    )
    if not info:
        return {"ok": False, "error": f"shared set {sid} not found"}
    ss = info[0]["sharedSet"]
    if ss.get("type") != "NEGATIVE_KEYWORDS" or ss.get("status") != "ENABLED":
        return {"ok": False, "error": f"shared set {sid} is {ss.get('type')} / {ss.get('status')}"}
    sample = [
        r["sharedCriterion"].get("keyword", {}).get("text")
        for r in _search(cid, f"SELECT shared_criterion.keyword.text FROM shared_criterion WHERE shared_set.id = {sid} LIMIT 10")
    ]
    attached = {
        r["campaign"]["id"]
        for r in _search(
            cid,
            "SELECT campaign.id FROM campaign_shared_set "
            f"WHERE shared_set.id = {sid} AND campaign_shared_set.status = ENABLED",
        )
    }
    todo = [str(int(c)) for c in campaign_ids if str(int(c)) not in attached]
    out = {"list": ss.get("name"), "members": ss.get("memberCount"), "sample": sample,
           "already_attached": sorted(set(map(str, campaign_ids)) & attached)}
    if not todo:
        return {"ok": True, "applied": False, "mode": "nothing to do", **out}
    result = _mutate(
        cid,
        "campaignSharedSets",
        [{"create": {"campaign": f"customers/{cid}/campaigns/{c}",
                     "sharedSet": f"customers/{cid}/sharedSets/{sid}"}} for c in todo],
        dry_run,
    )
    return {**result, **out, "attached_to": todo}


@mcp.tool()
def set_conversion_action(
    customer_id: str,
    conversion_action_id: str,
    primary_for_goal: bool | None = None,
    always_use_default_value: bool | None = None,
    default_value: float | None = None,
    dry_run: bool = True,
) -> dict:
    """Change how a conversion action counts toward bidding and value.

    primary_for_goal decides whether the action feeds bidding (primary) or is
    only reported (secondary) - flipping it changes what every campaign using
    that goal category optimises for. Only the fields you pass are changed.
    Removing an action is deliberately not offered.

    Args:
        customer_id: Ads account id, dashes optional.
        conversion_action_id: Numeric conversion action id.
        primary_for_goal: True = primary (used for bidding), False = secondary.
        always_use_default_value: True ignores the value sent with the conversion.
        default_value: Value used when none is sent (or always, see above).
        dry_run: True validates only. Pass False to actually apply.
    """
    cid = _cid(customer_id)
    rows = _search(
        cid,
        "SELECT conversion_action.name, conversion_action.primary_for_goal, "
        "conversion_action.category, conversion_action.value_settings.default_value, "
        "conversion_action.value_settings.always_use_default_value FROM conversion_action "
        f"WHERE conversion_action.id = {int(conversion_action_id)}",
    )
    if not rows:
        return {"ok": False, "error": f"conversion action {conversion_action_id} not found"}
    current = rows[0]["conversionAction"]
    update, mask = {"resourceName": f"customers/{cid}/conversionActions/{int(conversion_action_id)}"}, []
    if primary_for_goal is not None:
        update["primaryForGoal"] = bool(primary_for_goal)
        mask.append("primaryForGoal")
    if always_use_default_value is not None or default_value is not None:
        update["valueSettings"] = {}
        if always_use_default_value is not None:
            update["valueSettings"]["alwaysUseDefaultValue"] = bool(always_use_default_value)
            mask.append("valueSettings.alwaysUseDefaultValue")
        if default_value is not None:
            update["valueSettings"]["defaultValue"] = float(default_value)
            mask.append("valueSettings.defaultValue")
    if not mask:
        return {"ok": False, "error": "nothing to change"}

    result = _mutate(cid, "conversionActions", [{"update": update, "updateMask": ",".join(mask)}], dry_run)
    result["change"] = {
        "conversion_action": current.get("name"),
        "category": current.get("category"),
        "from": {"primary_for_goal": current.get("primaryForGoal"), **current.get("valueSettings", {})},
        "to": {k: v for k, v in update.items() if k != "resourceName"},
    }
    return result


UTM_SUFFIX ="utm_source=google&utm_medium=cpc&utm_campaign={_campaign}&utm_id={campaignid}"


@mcp.tool()
def sync_utm_tagging(
    customer_id: str,
    campaign_ids: list[str] | None = None,
    dry_run: bool = True,
) -> dict:
    """Tag campaigns with manual UTMs alongside auto-tagging.

    Sets each campaign's final URL suffix to UTM_SUFFIX and its custom
    parameter {_campaign} to the URL-encoded campaign name. GA4 still prefers
    the gclid; the UTMs fill in where the gclid cannot be resolved, which is
    what shows up as "(organic)" / "(not set)" campaigns under google / cpc.
    A suffix rather than a {lpurl}? tracking template keeps landing pages that
    already carry a query string intact.

    Idempotent: campaigns already tagged with the current name are skipped, so
    re-run it after creating or renaming campaigns. A campaign that has some
    other suffix or tracking template is reported and left alone. Campaigns
    are mutated one by one so one rejected type cannot block the rest.

    Args:
        customer_id: Ads account id, dashes optional.
        campaign_ids: Limit to these campaigns; default all non-removed.
        dry_run: True validates only. Pass False to actually apply.
    """
    from urllib.parse import quote

    cid = _cid(customer_id)
    rows = _search(
        cid,
        "SELECT campaign.id, campaign.name, campaign.advertising_channel_type, "
        "campaign.final_url_suffix, campaign.tracking_url_template, "
        "campaign.url_custom_parameters FROM campaign WHERE campaign.status != REMOVED",
    )
    wanted = {str(int(i)) for i in campaign_ids} if campaign_ids else None
    out = {"tagged": [], "already_ok": [], "skipped_other_tracking": [], "failed": []}
    for r in rows:
        c = r["campaign"]
        if wanted and c["id"] not in wanted:
            continue
        label = f'{c["id"]} {c["advertisingChannelType"]} {c["name"]}'
        value = quote(c["name"], safe="")
        params = {p["key"]: p.get("value") for p in c.get("urlCustomParameters", [])}
        suffix, template = c.get("finalUrlSuffix", ""), c.get("trackingUrlTemplate", "")
        if suffix == UTM_SUFFIX and params.get("campaign") == value and not template:
            out["already_ok"].append(label)
            continue
        if (suffix and suffix != UTM_SUFFIX) or template:
            out["skipped_other_tracking"].append({"campaign": label, "suffix": suffix, "template": template})
            continue
        params["campaign"] = value
        res = _mutate(
            cid,
            "campaigns",
            [{
                "update": {
                    "resourceName": f"customers/{cid}/campaigns/{c['id']}",
                    "finalUrlSuffix": UTM_SUFFIX,
                    "urlCustomParameters": [{"key": k, "value": v} for k, v in params.items()],
                },
                "updateMask": "finalUrlSuffix,urlCustomParameters",
            }],
            dry_run,
        )
        if res.get("ok"):
            out["tagged"].append(label)
        else:
            out["failed"].append({"campaign": label, "error": res.get("errors") or res.get("message")})
    return {
        "ok": not out["failed"],
        "applied": not dry_run,
        "mode": "DRY RUN — validated server-side, nothing written" if dry_run else "APPLIED — change is live",
        "suffix": UTM_SUFFIX,
        "counts": {k: len(v) for k, v in out.items()},
        **out,
    }


@mcp.tool()
def set_ad_group_bid(
    customer_id: str,
    ad_group_id: str,
    cpc_bid: float,
    dry_run: bool = True,
    confirm_large_change: bool = False,
) -> dict:
    """Change an ad group's default max CPC, in account currency (not micros).

    Keywords without their own bid follow this default.

    Args:
        customer_id: Ads account id, dashes optional.
        ad_group_id: Numeric ad group id.
        cpc_bid: New max CPC, e.g. 12 for 12 CZK.
        dry_run: True validates only. Pass False to actually apply.
        confirm_large_change: Required when the change is more than 3x up or down.
    """
    if cpc_bid <= 0:
        return {"ok": False, "error": "cpc_bid must be positive"}
    rows = _search(
        customer_id,
        "SELECT ad_group.name, ad_group.cpc_bid_micros FROM ad_group "
        f"WHERE ad_group.id = {int(ad_group_id)}",
    )
    if not rows:
        return {"ok": False, "error": f"ad group {ad_group_id} not found"}
    current = int(rows[0]["adGroup"].get("cpcBidMicros", 0))
    new = int(round(float(cpc_bid) * 1_000_000))
    if current:
        ratio = new / current
        if (ratio > 3 or ratio < 1 / 3) and not confirm_large_change:
            return {
                "ok": False,
                "error": f"bid would change {ratio:.2f}x ({current / 1e6:g} -> {cpc_bid:g}); "
                "pass confirm_large_change=True if intended",
            }

    result = _mutate(
        customer_id,
        "adGroups",
        [
            {
                "update": {
                    "resourceName": f"customers/{_cid(customer_id)}/adGroups/{int(ad_group_id)}",
                    "cpcBidMicros": str(new),
                },
                "updateMask": "cpcBidMicros",
            }
        ],
        dry_run,
    )
    result["change"] = {
        "ad_group": rows[0]["adGroup"].get("name"),
        "from": current / 1e6,
        "to": new / 1e6,
    }
    return result


@mcp.tool()
def set_ad_status(
    customer_id: str, ad_group_id: str, ad_id: str, status: str, dry_run: bool = True
) -> dict:
    """Pause or enable a single ad. Removing is deliberately not offered.

    Args:
        customer_id: Ads account id, dashes optional.
        ad_group_id: Numeric ad group id.
        ad_id: Numeric ad id.
        status: ENABLED or PAUSED.
        dry_run: True validates only. Pass False to actually apply.
    """
    status = status.upper()
    if status not in ALLOWED_STATUSES:
        return {"ok": False, "error": f"status must be one of {sorted(ALLOWED_STATUSES)}"}
    rows = _search(
        customer_id,
        "SELECT ad_group_ad.status, ad_group.name FROM ad_group_ad "
        f"WHERE ad_group.id = {int(ad_group_id)} AND ad_group_ad.ad.id = {int(ad_id)}",
    )
    if not rows:
        return {"ok": False, "error": f"ad {ad_id} not found in ad group {ad_group_id}"}

    result = _mutate(
        customer_id,
        "adGroupAds",
        [
            {
                "update": {
                    "resourceName": f"customers/{_cid(customer_id)}/adGroupAds/{int(ad_group_id)}~{int(ad_id)}",
                    "status": status,
                },
                "updateMask": "status",
            }
        ],
        dry_run,
    )
    result["change"] = {
        "ad_group": rows[0]["adGroup"].get("name"),
        "ad_id": int(ad_id),
        "from": rows[0]["adGroupAd"].get("status"),
        "to": status,
    }
    return result


@mcp.tool()
def add_campaign_sitelinks(
    customer_id: str, campaign_id: str, sitelinks: list[dict], dry_run: bool = True
) -> dict:
    """Attach sitelinks to one campaign.

    Campaign-level sitelinks take precedence over account-level ones, so this
    controls which links a campaign shows without touching other campaigns.
    Each sitelink: {"text": max 25, "url": ..., "description1": max 35,
    "description2": max 35}; descriptions are optional but go in pairs.

    Args:
        customer_id: Ads account id, dashes optional.
        campaign_id: Numeric campaign id.
        sitelinks: List of sitelink dicts as above.
        dry_run: True validates only. Pass False to actually apply.
    """
    if not sitelinks:
        return {"ok": False, "error": "sitelinks is empty"}
    problems = []
    for i, s in enumerate(sitelinks):
        text, d1, d2 = s.get("text", ""), s.get("description1", ""), s.get("description2", "")
        if not text or not s.get("url"):
            problems.append(f"#{i}: text and url are required")
        if len(text) > 25:
            problems.append(f"#{i}: text over 25 chars: {text!r}")
        for d in (d1, d2):
            if len(d) > 35:
                problems.append(f"#{i}: description over 35 chars: {d!r}")
        if bool(d1) != bool(d2):
            problems.append(f"#{i}: give both descriptions or neither")
    if problems:
        return {"ok": False, "error": problems}

    cid = _cid(customer_id)
    campaign_rn = f"customers/{cid}/campaigns/{int(campaign_id)}"
    operations = []
    for i, s in enumerate(sitelinks, start=1):
        asset_rn = f"customers/{cid}/assets/-{i}"
        sitelink = {"linkText": s["text"]}
        if s.get("description1"):
            sitelink["description1"] = s["description1"]
            sitelink["description2"] = s["description2"]
        operations.append(
            {
                "assetOperation": {
                    "create": {
                        "resourceName": asset_rn,
                        "finalUrls": [s["url"]],
                        "sitelinkAsset": sitelink,
                    }
                }
            }
        )
        operations.append(
            {
                "campaignAssetOperation": {
                    "create": {"campaign": campaign_rn, "asset": asset_rn, "fieldType": "SITELINK"}
                }
            }
        )

    result = _mutate_multi(customer_id, operations, dry_run)
    result.pop("results", None)
    result["change"] = {"campaign_id": int(campaign_id), "sitelinks": [s["text"] for s in sitelinks]}
    return result


@mcp.tool()
def rename_campaign(customer_id: str, campaign_id: str, name: str, dry_run: bool = True) -> dict:
    """Rename a campaign.

    Args:
        customer_id: Ads account id, dashes optional.
        campaign_id: Numeric campaign id.
        name: New name. Must be unique in the account.
        dry_run: True validates only. Pass False to actually apply.
    """
    if not name.strip():
        return {"ok": False, "error": "name is empty"}
    rows = _search(
        customer_id,
        f"SELECT campaign.name FROM campaign WHERE campaign.id = {int(campaign_id)}",
    )
    if not rows:
        return {"ok": False, "error": f"campaign {campaign_id} not found"}

    result = _mutate(
        customer_id,
        "campaigns",
        [
            {
                "update": {
                    "resourceName": f"customers/{_cid(customer_id)}/campaigns/{int(campaign_id)}",
                    "name": name.strip(),
                },
                "updateMask": "name",
            }
        ],
        dry_run,
    )
    result["change"] = {"from": rows[0]["campaign"].get("name"), "to": name.strip()}
    return result


@mcp.tool()
def set_shopping_priority(customer_id: str, campaign_id: str, priority: int, dry_run: bool = True) -> dict:
    """Set a standard Shopping campaign's priority (0 = low, 1 = medium, 2 = high).

    When several Shopping campaigns can show the same product, the higher
    priority one serves; query sculpting uses a cheap high-priority catch-all
    with negatives that push valuable queries down to a low-priority campaign.

    Args:
        customer_id: Ads account id, dashes optional.
        campaign_id: Numeric campaign id.
        priority: 0, 1 or 2.
        dry_run: True validates only. Pass False to actually apply.
    """
    if priority not in (0, 1, 2):
        return {"ok": False, "error": "priority must be 0, 1 or 2"}
    rows = _search(customer_id, "SELECT campaign.name, campaign.shopping_setting.campaign_priority "
                                f"FROM campaign WHERE campaign.id = {int(campaign_id)}")
    if not rows:
        return {"ok": False, "error": f"campaign {campaign_id} not found"}
    result = _mutate(customer_id, "campaigns", [{
        "update": {"resourceName": f"customers/{_cid(customer_id)}/campaigns/{int(campaign_id)}",
                   "shoppingSetting": {"campaignPriority": int(priority)}},
        "updateMask": "shoppingSetting.campaignPriority"}], dry_run)
    result["change"] = {"campaign": rows[0]["campaign"].get("name"),
                        "from": rows[0]["campaign"].get("shoppingSetting", {}).get("campaignPriority"), "to": priority}
    return result


BIDDING_STRATEGIES = {"MANUAL_CPC", "MAXIMIZE_CONVERSIONS", "MAXIMIZE_CONVERSION_VALUE", "MAXIMIZE_CLICKS"}


@mcp.tool()
def set_campaign_bidding(
    customer_id: str,
    campaign_id: str,
    strategy: str,
    target_cpa: float = 0,
    target_roas: float = 0,
    max_cpc: float = 0,
    dry_run: bool = True,
) -> dict:
    """Switch a campaign's bid strategy.

    Search supports all three strategies. Standard Shopping supports
    MANUAL_CPC and MAXIMIZE_CONVERSION_VALUE, not MAXIMIZE_CONVERSIONS; the
    API rejects the unsupported combination, which the dry run surfaces.

    Args:
        customer_id: Ads account id, dashes optional.
        campaign_id: Numeric campaign id.
        strategy: MANUAL_CPC, MAXIMIZE_CONVERSIONS, MAXIMIZE_CONVERSION_VALUE or
            MAXIMIZE_CLICKS (traffic; useful while a campaign has no conversion data).
        target_cpa: Optional target CPA in account currency, MAXIMIZE_CONVERSIONS only. 0 = none.
        target_roas: Optional target ROAS as a ratio (4.5 = 450 %), MAXIMIZE_CONVERSION_VALUE only. 0 = none.
        max_cpc: CPC ceiling in account currency, MAXIMIZE_CLICKS only. 0 = none.
        dry_run: True validates only. Pass False to actually apply.
    """
    strategy = strategy.upper()
    if strategy not in BIDDING_STRATEGIES:
        return {"ok": False, "error": f"strategy must be one of {sorted(BIDDING_STRATEGIES)}"}
    if target_cpa and strategy != "MAXIMIZE_CONVERSIONS":
        return {"ok": False, "error": "target_cpa only applies to MAXIMIZE_CONVERSIONS"}
    if target_roas and strategy != "MAXIMIZE_CONVERSION_VALUE":
        return {"ok": False, "error": "target_roas only applies to MAXIMIZE_CONVERSION_VALUE"}
    if max_cpc and strategy != "MAXIMIZE_CLICKS":
        return {"ok": False, "error": "max_cpc only applies to MAXIMIZE_CLICKS"}

    rows = _search(
        customer_id,
        "SELECT campaign.name, campaign.bidding_strategy_type FROM campaign "
        f"WHERE campaign.id = {int(campaign_id)}",
    )
    if not rows:
        return {"ok": False, "error": f"campaign {campaign_id} not found"}
    current = rows[0]["campaign"]

    # Setting one member of the bidding oneof clears the others, so the mask
    # names only the strategy being set.
    if strategy == "MANUAL_CPC":
        field, value, mask = "manualCpc", {"enhancedCpcEnabled": False}, "manualCpc.enhancedCpcEnabled"
    elif strategy == "MAXIMIZE_CONVERSIONS":
        value = {"targetCpaMicros": str(int(round(target_cpa * 1_000_000)))} if target_cpa else {}
        field = "maximizeConversions"
        mask = "maximizeConversions.targetCpaMicros"
    elif strategy == "MAXIMIZE_CLICKS":
        # Maximize clicks is the TargetSpend strategy in the API.
        value = {"cpcBidCeilingMicros": str(int(round(max_cpc * 1_000_000)))} if max_cpc else {}
        field = "targetSpend"
        mask = "targetSpend.cpcBidCeilingMicros"
    else:
        value = {"targetRoas": float(target_roas)} if target_roas else {}
        field = "maximizeConversionValue"
        mask = "maximizeConversionValue.targetRoas"

    result = _mutate(
        customer_id,
        "campaigns",
        [
            {
                "update": {
                    "resourceName": f"customers/{_cid(customer_id)}/campaigns/{int(campaign_id)}",
                    field: value,
                },
                "updateMask": mask,
            }
        ],
        dry_run,
    )
    result["change"] = {
        "campaign": current.get("name"),
        "from": current.get("biddingStrategyType"),
        "to": strategy,
        "target_cpa": target_cpa or None,
        "target_roas": target_roas or None,
        "max_cpc": max_cpc or None,
    }
    return result


@mcp.tool()
def set_shopping_product_filter(
    customer_id: str,
    ad_group_id: str,
    brands: list[str],
    cpc_bid: float,
    dry_run: bool = True,
) -> dict:
    """Limit a standard Shopping ad group to the given brands.

    Replaces an "all products" listing tree with: root split by brand, each
    listed brand included at cpc_bid, everything else excluded. Only a tree
    that is still the single "all products" node is replaced, so a
    hand-built tree is never overwritten.

    Args:
        customer_id: Ads account id, dashes optional.
        ad_group_id: Numeric Shopping ad group id.
        brands: Brand values exactly as in the feed, e.g. ["Unilabs"].
        cpc_bid: Max CPC for the included brands, in account currency.
        dry_run: True validates only. Pass False to actually apply.
    """
    brands = [b.strip() for b in brands if b.strip()]
    if not brands:
        return {"ok": False, "error": "brands is empty"}
    if cpc_bid <= 0:
        return {"ok": False, "error": "cpc_bid must be positive"}

    cid = _cid(customer_id)
    ag = int(ad_group_id)
    nodes = _search(
        customer_id,
        "SELECT ad_group_criterion.resource_name, ad_group_criterion.listing_group.type "
        "FROM ad_group_criterion WHERE ad_group_criterion.type = 'LISTING_GROUP' "
        f"AND ad_group.id = {ag} AND ad_group_criterion.status != 'REMOVED'",
    )
    if len(nodes) != 1 or nodes[0]["adGroupCriterion"]["listingGroup"]["type"] != "UNIT":
        return {
            "ok": False,
            "error": (
                f"ad group {ag} has {len(nodes)} listing group nodes, not a single "
                "'all products' unit; refusing to overwrite a custom tree"
            ),
        }

    bid_micros = str(int(round(float(cpc_bid) * 1_000_000)))
    root = f"customers/{cid}/adGroupCriteria/{ag}~-1"
    ad_group_rn = f"customers/{cid}/adGroups/{ag}"
    operations = [
        {"remove": nodes[0]["adGroupCriterion"]["resourceName"]},
        {
            "create": {
                "resourceName": root,
                "adGroup": ad_group_rn,
                "status": "ENABLED",
                "listingGroup": {"type": "SUBDIVISION"},
            }
        },
    ]
    for brand in brands:
        operations.append(
            {
                "create": {
                    "adGroup": ad_group_rn,
                    "status": "ENABLED",
                    "cpcBidMicros": bid_micros,
                    "listingGroup": {
                        "type": "UNIT",
                        "parentAdGroupCriterion": root,
                        "caseValue": {"productBrand": {"value": brand}},
                    },
                }
            }
        )
    # "Everything else" in the brand dimension, excluded.
    operations.append(
        {
            "create": {
                "adGroup": ad_group_rn,
                "status": "ENABLED",
                "negative": True,
                "listingGroup": {
                    "type": "UNIT",
                    "parentAdGroupCriterion": root,
                    "caseValue": {"productBrand": {}},
                },
            }
        }
    )

    result = _mutate(customer_id, "adGroupCriteria", operations, dry_run)
    result["change"] = {
        "ad_group": ag,
        "included_brands": brands,
        "cpc_bid": int(bid_micros) / 1e6,
        "everything_else": "excluded",
    }
    return result


@mcp.tool()
def exclude_brand_from_pmax(
    customer_id: str, campaign_id: str, brand: str, dry_run: bool = True
) -> dict:
    """Exclude one brand from every asset group of a Performance Max campaign.

    Each included product group is replaced by a subdivision with the same
    condition, split by brand: the brand excluded, every other brand still
    included. Other products keep serving exactly as before. Asset groups whose
    included node is already a brand node are left alone. All changes for the
    campaign go out in one atomic request.

    Args:
        customer_id: Ads account id, dashes optional.
        campaign_id: Numeric PMax campaign id.
        brand: Brand value exactly as in the feed, e.g. "Unilabs".
        dry_run: True validates only. Pass False to actually apply.
    """
    brand = brand.strip()
    if not brand:
        return {"ok": False, "error": "brand is empty"}

    cid = _cid(customer_id)
    dims = [
        "product_brand.value", "product_type.value", "product_type.level",
        "product_custom_attribute.value", "product_custom_attribute.index",
        "product_category.category_id", "product_category.level",
        "product_item_id.value", "product_channel.channel", "product_condition.condition",
    ]
    case_fields = ", ".join(f"asset_group_listing_group_filter.case_value.{d}" for d in dims)
    rows = _search(
        customer_id,
        "SELECT campaign.name, campaign.advertising_channel_type, asset_group.id, "
        "asset_group_listing_group_filter.resource_name, asset_group_listing_group_filter.type, "
        "asset_group_listing_group_filter.parent_listing_group_filter, "
        f"asset_group_listing_group_filter.listing_source, {case_fields} "
        "FROM asset_group_listing_group_filter "
        f"WHERE campaign.id = {int(campaign_id)} AND asset_group.status != 'REMOVED'",
    )
    if not rows:
        return {"ok": False, "error": f"no listing groups found for campaign {campaign_id}"}
    if rows[0]["campaign"].get("advertisingChannelType") != "PERFORMANCE_MAX":
        return {"ok": False, "error": f"campaign {campaign_id} is not Performance Max"}

    operations, touched, skipped, temp = [], [], [], 0
    for row in rows:
        node = row["assetGroupListingGroupFilter"]
        if node.get("type") != "UNIT_INCLUDED":
            continue
        case_value = node.get("caseValue", {})
        asset_group = row["assetGroup"]["id"]
        if "productBrand" in case_value:
            skipped.append(asset_group)
            continue

        temp -= 1
        sub = f"customers/{cid}/assetGroupListingGroupFilters/{asset_group}~{temp}"
        common = {
            "assetGroup": f"customers/{cid}/assetGroups/{asset_group}",
            "listingSource": node.get("listingSource", "SHOPPING"),
        }
        subdivision = {**common, "resourceName": sub, "type": "SUBDIVISION", "caseValue": case_value}
        if node.get("parentListingGroupFilter"):
            subdivision["parentListingGroupFilter"] = node["parentListingGroupFilter"]
        operations += [
            {"remove": node["resourceName"]},
            {"create": subdivision},
            {
                "create": {
                    **common,
                    "type": "UNIT_EXCLUDED",
                    "parentListingGroupFilter": sub,
                    "caseValue": {"productBrand": {"value": brand}},
                }
            },
            {
                "create": {
                    **common,
                    "type": "UNIT_INCLUDED",
                    "parentListingGroupFilter": sub,
                    "caseValue": {"productBrand": {}},
                }
            },
        ]
        touched.append(asset_group)

    if not operations:
        return {"ok": True, "applied": False, "note": "nothing to change", "skipped_asset_groups": skipped}

    result = _mutate(customer_id, "assetGroupListingGroupFilters", operations, dry_run)
    result.pop("results", None)
    result["change"] = {
        "campaign": rows[0]["campaign"].get("name"),
        "brand_excluded": brand,
        "asset_groups_changed": len(touched),
        "asset_groups_skipped": len(skipped),
    }
    return result


if __name__ == "__main__":
    mcp.run()
