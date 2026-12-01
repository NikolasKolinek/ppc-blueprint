"""Small GA4 Admin API helper (the GA MCP server is read-only).

  ga4_admin.py audiences PROPERTY            list audiences
  ga4_admin.py create-purchasers PROPERTY NAME DAYS [--apply]
      create an audience of users with a `purchase` event. Without --apply
      prints the request. Needs a login with the analytics.edit scope.
"""
import json, os, sys
import google.auth
from google.auth.transport.requests import AuthorizedSession

API = "https://analyticsadmin.googleapis.com/v1alpha"
H = {"X-Goog-User-Project": os.environ["QUOTA_PROJECT"]}


def session(scope):
    creds, _ = google.auth.default(scopes=[f"https://www.googleapis.com/auth/{scope}"])
    return AuthorizedSession(creds)


def main():
    cmd, prop = sys.argv[1], sys.argv[2]
    if cmd == "audiences":
        r = session("analytics.readonly").get(f"{API}/properties/{prop}/audiences", params={"pageSize": 200}, headers=H)
        r.raise_for_status()
        for a in r.json().get("audiences", []):
            print(a["name"].split("/")[-1], "|", a["displayName"], "| days", a.get("membershipDurationDays"))
        return
    if cmd == "create-purchasers":
        name, days = sys.argv[3], int(sys.argv[4])
        body = {
            "displayName": name,
            "description": "Users with a purchase event. Recreated so it is shared to Google Ads.",
            "membershipDurationDays": days,
            "filterClauses": [{"clauseType": "INCLUDE", "simpleFilter": {
                "scope": "AUDIENCE_FILTER_SCOPE_ACROSS_ALL_SESSIONS",
                "filterExpression": {"andGroup": {"filterExpressions": [
                    {"orGroup": {"filterExpressions": [{"eventFilter": {"eventName": "purchase"}}]}}]}}}}],
        }
        if "--apply" not in sys.argv:
            print(json.dumps(body, indent=1)); return
        existing = session("analytics.readonly").get(f"{API}/properties/{prop}/audiences", params={"pageSize": 200}, headers=H).json()
        if any(a["displayName"] == name for a in existing.get("audiences", [])):
            print("already exists:", name); return
        r = session("analytics.edit").post(f"{API}/properties/{prop}/audiences", json=body, headers=H)
        print(r.status_code, r.text[:800])
        sys.exit(0 if r.ok else 1)
    sys.exit(__doc__)


if __name__ == "__main__":
    main()
