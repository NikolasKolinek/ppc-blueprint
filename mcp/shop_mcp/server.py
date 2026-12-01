"""E-shop platform MCP server (orders, revenue, products) – read-only. STATUS per platform:
  shopify     vendor API, template code – test at onboarding (Admin GraphQL, token with read_orders + read_products)
  shoptet     template (REST https://api.myshoptet.com, header Shoptet-Private-API-Token)
  woocommerce template (REST /wp-json/wc/v3, read-only key "ck:cs")
  upgates     template (REST https://<shop>/api/v2, basic auth "login:api_key")

SHOP_PLATFORM picks the adapter, SHOP_TOKEN_FILE holds the token (one line), SHOP_DOMAIN the shop host.
Never returns customer personal data: orders are aggregated (count, revenue, currency) or reduced to code/date/total/status.
"""
import collections
import os

import requests
from fastmcp import FastMCP

PLATFORM = os.environ["SHOP_PLATFORM"]
DOMAIN = os.environ.get("SHOP_DOMAIN", "")
TOKEN_FILE = os.environ["SHOP_TOKEN_FILE"]
mcp = FastMCP(f"{PLATFORM}-{os.environ.get('CLIENT_SLUG', 'client')}")


def _tok() -> str:
    return open(TOKEN_FILE).read().strip()


def _orders(date_from: str, date_to: str) -> list:
    """Normalised orders: code, date, total (with VAT), currency, status. Max ~5 000 per call."""
    out = []
    if PLATFORM == "shopify":
        q = """query($c:String,$q:String){orders(first:250,after:$c,query:$q){pageInfo{hasNextPage endCursor}
               nodes{name createdAt displayFinancialStatus totalPriceSet{shopMoney{amount currencyCode}}}}}"""
        cur = None
        while len(out) < 5000:
            r = requests.post(f"https://{DOMAIN}/admin/api/2025-01/graphql.json", headers={"X-Shopify-Access-Token": _tok()},
                              json={"query": q, "variables": {"c": cur, "q": f"created_at:>={date_from} created_at:<={date_to}"}}, timeout=120)
            d = r.json()["data"]["orders"]
            out += [{"code": n["name"], "date": n["createdAt"][:10], "total": float(n["totalPriceSet"]["shopMoney"]["amount"]),
                     "currency": n["totalPriceSet"]["shopMoney"]["currencyCode"], "status": n["displayFinancialStatus"]} for n in d["nodes"]]
            if not d["pageInfo"]["hasNextPage"]:
                break
            cur = d["pageInfo"]["endCursor"]
    elif PLATFORM == "shoptet":
        page = 1
        while len(out) < 5000:
            r = requests.get("https://api.myshoptet.com/api/orders", headers={"Shoptet-Private-API-Token": _tok()},
                             params={"creationTimeFrom": f"{date_from}T00:00:00+0100", "creationTimeTo": f"{date_to}T23:59:59+0100", "page": page}, timeout=120)
            d = r.json()["data"]
            out += [{"code": o["code"], "date": o["creationTime"][:10], "total": float(o["price"]["withVat"]),
                     "currency": o["price"]["currencyCode"], "status": (o.get("status") or {}).get("name")} for o in d["orders"]]
            if page >= d["paginator"]["pageCount"]:
                break
            page += 1
    elif PLATFORM == "woocommerce":
        ck, cs = _tok().split(":", 1)
        page = 1
        while len(out) < 5000:
            r = requests.get(f"https://{DOMAIN}/wp-json/wc/v3/orders", auth=(ck, cs), timeout=120,
                             params={"after": f"{date_from}T00:00:00", "before": f"{date_to}T23:59:59", "per_page": 100, "page": page})
            rows = r.json()
            out += [{"code": o["number"], "date": o["date_created"][:10], "total": float(o["total"]), "currency": o["currency"],
                     "status": o["status"]} for o in rows]
            if len(rows) < 100:
                break
            page += 1
    elif PLATFORM == "upgates":
        login, key = _tok().split(":", 1)
        page = 1
        while len(out) < 5000:
            r = requests.get(f"https://{DOMAIN}/api/v2/orders", auth=(login, key), timeout=120,
                             params={"creation_time_from": f"{date_from}T00:00:00", "creation_time_to": f"{date_to}T23:59:59", "page": page})
            d = r.json()
            out += [{"code": o["order_number"], "date": o["creation_time"][:10], "total": float(o["order_total"]),
                     "currency": o["currency_id"], "status": o.get("status")} for o in d.get("orders", [])]
            if page >= d.get("number_of_pages", 1):
                break
            page += 1
    else:
        raise RuntimeError(f"unknown SHOP_PLATFORM {PLATFORM}")
    return out


@mcp.tool
def orders_summary(date_from: str, date_to: str, by_day: bool = True) -> dict:
    """Order count and revenue (with VAT) per day and currency, plus status counts. Compare with ad-platform conversions
    to see the attribution gap; never sum currencies."""
    o = _orders(date_from, date_to)
    days = collections.defaultdict(lambda: {"orders": 0, "revenue": 0.0})
    for x in o:
        k = f"{x['date'] if by_day else 'all'} {x['currency']}"
        days[k]["orders"] += 1
        days[k]["revenue"] = round(days[k]["revenue"] + x["total"], 2)
    return {"platform": PLATFORM, "rows": dict(sorted(days.items())), "status": collections.Counter(x["status"] for x in o)}


if __name__ == "__main__":
    mcp.run()
