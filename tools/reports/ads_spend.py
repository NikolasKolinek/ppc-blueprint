"""Read-only: Google Ads spend, conversions and value per campaign for every market in client.json, as a Markdown table.
Used by scheduled jobs through the placeholder {run:tools/reports/ads_spend.py DAYS} (default 7, ending yesterday).
Currencies stay per market – never summed.

    .venv/bin/python tools/run_env.py tools/reports/ads_spend.py [days]
"""
import datetime as dt, importlib.util, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from config import markets, enabled  # noqa: E402

days = int(sys.argv[1]) if len(sys.argv) > 1 else 7
y = dt.date.today() - dt.timedelta(days=1)
start = y - dt.timedelta(days=days - 1)
if not enabled("google_ads"):
    sys.exit("Google Ads connector disabled in client.json")
spec = importlib.util.spec_from_file_location("ads_server", os.path.join(ROOT, "mcp", "ads_write_mcp", "server.py"))
ads = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ads)
for m in [m for m in markets() if m.get("google_ads")]:
    rows = ads._search(m["google_ads"].replace("-", ""), f"""SELECT campaign.id, campaign.name, campaign.status,
        campaign_budget.amount_micros, metrics.cost_micros, metrics.conversions, metrics.conversions_value
        FROM campaign WHERE segments.date BETWEEN '{start}' AND '{y}' AND metrics.cost_micros > 0""")
    cur = m.get("currency", "")
    print(f"\n### Google Ads {m['code']} ({cur}), {start} – {y}\n")
    print("| Campaign | Status | Budget/day | Spend | Spend/day | Conv. | ROAS |\n|---|---|---|---|---|---|---|")
    tot = 0
    for r in sorted(rows, key=lambda r: -int(r["metrics"].get("costMicros", 0))):
        c, mt = r["campaign"], r["metrics"]
        cost, val = int(mt.get("costMicros", 0)) / 1e6, float(mt.get("conversionsValue", 0))
        tot += cost
        print(f"| {c['name']} ({c['id']}) | {c['status']} | {int(r['campaignBudget'].get('amountMicros', 0)) / 1e6:,.0f} | "
              f"{cost:,.0f} | {cost / days:,.0f} | {float(mt.get('conversions', 0)):.0f} | {val / cost if cost else 0:.2f} |")
    print(f"\nTotal {tot:,.0f} {cur}, {tot / days:,.0f} {cur}/day")
