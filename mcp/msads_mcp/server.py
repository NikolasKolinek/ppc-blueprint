"""Microsoft Advertising MCP server – STATUS: template (login.py is tested; the API calls below are written from the v13
REST docs without a live account – verify at onboarding). Read-only.

Secrets: secrets/msads_token (developer_token = "…", client_id = "…"), secrets/msads_refresh.json (login.py).
Accounts allowed: client.json → markets[].microsoft_ads (account ids); customer id is looked up per account.
"""
import csv
import io
import json
import os
import re
import time
import zipfile

import requests
from fastmcp import FastMCP

SEC = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "secrets")
CM = "https://clientcenter.api.bingads.microsoft.com/CustomerManagement/v13"
RP = "https://reporting.api.bingads.microsoft.com/Reporting/v13"
SCOPE = "https://ads.microsoft.com/msads.manage offline_access"
mcp = FastMCP(f"msads-{os.environ.get('CLIENT_SLUG', 'client')}")
_s = {"tok": None, "exp": 0, "accounts": None}


def _cfg() -> dict:
    out = {}
    for line in open(os.path.join(SEC, "msads_token")).read().splitlines():
        m = re.match(r'\s*([A-Za-z_ ]+?)\s*[=:]\s*"?([^"]*)"?\s*$', line)
        if m:
            out[m.group(1).strip().lower()] = m.group(2).strip()
    return out


def _allowed() -> set:
    cfg = os.environ.get("CLIENT_CONFIG")
    return {str(m["microsoft_ads"]) for m in json.load(open(cfg)).get("markets", []) if m.get("microsoft_ads")} if cfg else set()


def _h(customer_id: str = "", account_id: str = "") -> dict:
    c = _cfg()
    if time.time() > _s["exp"] - 60:
        path = os.path.join(SEC, "msads_refresh.json")
        t = requests.post("https://login.microsoftonline.com/common/oauth2/v2.0/token", timeout=30, data={
            "grant_type": "refresh_token", "client_id": c["client_id"], "scope": SCOPE,
            "refresh_token": json.load(open(path))["refresh_token"]}).json()
        if "access_token" not in t:
            raise RuntimeError(f"token refresh failed: {t.get('error')} – run mcp/msads_mcp/login.py listen")
        _s.update(tok=t["access_token"], exp=time.time() + t.get("expires_in", 3600))
        if t.get("refresh_token"):
            json.dump({"refresh_token": t["refresh_token"]}, open(path, "w"))
    h = {"Authorization": "Bearer " + _s["tok"], "DeveloperToken": c["developer_token"], "Content-Type": "application/json"}
    if customer_id:
        h["CustomerId"] = customer_id
    if account_id:
        h["CustomerAccountId"] = account_id
    return h


@mcp.tool
def accounts() -> list:
    """Ad accounts the login sees, marked whether they belong to this client (client.json)."""
    if _s["accounts"] is None:
        r = requests.post(CM + "/AccountsInfo/Query", headers=_h(), json={"CustomerId": None, "OnlyParentAccounts": False}, timeout=60)
        r.raise_for_status()
        _s["accounts"] = r.json().get("AccountsInfo", [])
    allowed = _allowed()
    return [{"id": str(a["Id"]), "name": a["Name"], "number": a.get("Number"), "status": a.get("AccountLifeCycleStatus"),
             "client": str(a["Id"]) in allowed} for a in _s["accounts"]]


@mcp.tool
def campaign_report(account_id: str, date_from: str, date_to: str, daily: bool = False) -> list:
    """Spend, impressions, clicks, conversions and revenue per campaign (account currency). Refuses foreign accounts."""
    if account_id not in _allowed():
        raise RuntimeError(f"account {account_id} is not in client.json – refusing")
    f, t = date_from.split("-"), date_to.split("-")
    req = {"ReportRequest": {
        "Type": "CampaignPerformanceReportRequest", "Format": "Csv", "ExcludeReportHeader": True, "ExcludeReportFooter": True,
        "ReturnOnlyCompleteData": False, "Aggregation": "Daily" if daily else "Summary",
        "Columns": (["TimePeriod"] if daily else []) + ["CampaignId", "CampaignName", "CampaignStatus", "Spend", "Impressions",
                                                       "Clicks", "Conversions", "Revenue", "CurrencyCode"],
        "Scope": {"AccountIds": [int(account_id)]},
        "Time": {"CustomDateRangeStart": {"Year": int(f[0]), "Month": int(f[1]), "Day": int(f[2])},
                 "CustomDateRangeEnd": {"Year": int(t[0]), "Month": int(t[1]), "Day": int(t[2])}}}}
    h = _h(account_id=account_id)
    rid = requests.post(RP + "/GenerateReport/Submit", headers=h, json=req, timeout=60).json()["ReportRequestId"]
    for _ in range(60):
        st = requests.post(RP + "/GenerateReport/Poll", headers=h, json={"ReportRequestId": rid}, timeout=60).json()["ReportRequestStatus"]
        if st["Status"] == "Success":
            if not st.get("ReportDownloadUrl"):
                return []
            z = zipfile.ZipFile(io.BytesIO(requests.get(st["ReportDownloadUrl"], timeout=120).content))
            return list(csv.DictReader(io.StringIO(z.read(z.namelist()[0]).decode("utf-8-sig"))))
        if st["Status"] == "Error":
            raise RuntimeError("report failed")
        time.sleep(3)
    raise RuntimeError("report timed out")


if __name__ == "__main__":
    mcp.run()
