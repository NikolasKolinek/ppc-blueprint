"""Daily anomaly check: one push in the morning – "All good" or "We have a problem". Read-only, no LLM.

Plain thresholds on yesterday vs the median of the 14 days before; everything comes from client.json:
  Google Ads (per market, own currency)  spend jump / drop / stop, zero conversions, ROAS collapse
  Sklik (per market with sklik_user_id)  the same, plus wallet credit < detector.credit_days of spend
  Merchant Center feeds                  per market with merchant_data_source: last upload failed, older than 30 h,
                                         items down > 20 % vs the last run
  Plan pacing                            week-to-date spend vs the approved weekly plan (detector.plan_file, see
                                         plan.example.json); alert above detector.pace_alert of the pro-rated plan.
                                         Other currencies are converted with client.json → fx only for this comparison
                                         and the line says so – currencies are never summed otherwise.
Disabled connectors and markets without an id are skipped with a note. Meta / Microsoft / TikTok have no local API
here yet (hosted or template connectors) – add a check function when the connector is production.

Full detail goes to reports/<date>_detect.md; the push carries one line. Known causes (a planned boost …) go to
tools/detect/expected.json: [{"prefix": "Google Ads CZ spend", "until": "YYYY-MM-DD", "why": "…"}] – matching alerts
go to the report only. A prefix "<name> spend" covers spikes only: drops and a zero day are worded differently and
always alert.

Usage (via tools/run_env.py): tools/detect/daily.py [--no-push | --dry]   (--dry: no push, no state written)
"""
import datetime as dt, importlib.util, json, os, statistics, sys
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from config import CLIENT, NAME, enabled, markets, fx  # noqa: E402
from host import notify  # noqa: E402

DET = CLIENT.get("detector", {})
HIGH, LOW = DET.get("spend_jump", 1.8), DET.get("spend_drop", 0.4)
ROAS_DROP, PACE_ALERT, CREDIT_DAYS = DET.get("roas_drop", 0.5), DET.get("pace_alert", 1.15), DET.get("credit_days", 5)
MIN_ABS = {"CZK": 3000, "EUR": 100, "USD": 100, "PLN": 400, "HUF": 40000, **DET.get("min_abs", {})}  # ignore tiny swings
STATE = os.path.join(ROOT, "tools", "detect", "state.json")
DRY = "--dry" in sys.argv
DAILY = {}   # name -> (currency, {date: cost}) for the plan pacing

today = dt.date.today()
y = today - dt.timedelta(days=1)
base_from, base_to = today - dt.timedelta(days=15), today - dt.timedelta(days=2)


def _load(name, rel):
    """Import a local MCP server module by path (several are called server.py)."""
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def judge(name, unit, minabs, series):
    """series: {date: (cost, conv, value)}; returns (problems, detail line)."""
    yc, yv, yval = series.get(y.isoformat(), (0, 0, 0))
    base = [series[d] for d in series if d != y.isoformat()]
    if len(base) < 7:
        return [], f"{name}: too little history"
    mc = statistics.median(b[0] for b in base)
    mv = statistics.median(b[1] for b in base)
    roas = [b[2] / b[0] for b in base if b[0]]
    mr = statistics.median(roas) if roas else 0
    yr = yval / yc if yc else 0
    p = []
    if mc and yc > HIGH * mc and yc - mc > minabs:
        p.append(f"{name} spend {yc:,.0f} {unit} vs usual {mc:,.0f}")
    # drop wording must not start with "<name> spend": expected.json prefixes explain a rise, never a stop
    if mc and yc == 0:
        p.append(f"{name} stopped: 0 {unit} spend yesterday (usual {mc:,.0f}) – credit, billing or everything paused?")
    elif mc and yc < LOW * mc and mc - yc > minabs:
        p.append(f"{name} dropped: spend {yc:,.0f} {unit} (usual {mc:,.0f})")
    if mv >= 5 and yv == 0:
        p.append(f"{name} 0 conversions (usual {mv:.0f})")
    if mr and yc > 0.3 * mc and yr < ROAS_DROP * mr:
        p.append(f"{name} ROAS {yr:.1f} vs usual {mr:.1f}")
    return p, f"{name}: yesterday {yc:,.0f} {unit}, {yv:.0f} conv, ROAS {yr:.1f} | median {mc:,.0f} {unit}, {mv:.0f} conv, ROAS {mr:.1f}"


def _ads():
    return _load("ads_server", "mcp/ads_write_mcp/server.py")


def google_ads():
    if not enabled("google_ads"):
        return [([], "Google Ads: connector disabled")]
    ms = [m for m in markets() if m.get("google_ads")]
    if not ms:
        return [([], "Google Ads: no account id in client.json → markets, skipped")]
    ads, out = _ads(), []
    for m in ms:
        name, cur = f"Google Ads {m['code']}", m.get("currency", "")
        s = {}
        for r in ads._search(m["google_ads"].replace("-", ""), f"""SELECT segments.date, metrics.cost_micros, metrics.conversions,
                metrics.conversions_value FROM customer WHERE segments.date BETWEEN '{base_from}' AND '{y}'"""):
            mt = r["metrics"]
            s[r["segments"]["date"]] = (int(mt.get("costMicros", 0)) / 1e6, float(mt.get("conversions", 0)),
                                        float(mt.get("conversionsValue", 0)))
        DAILY[name] = (cur, {d: v[0] for d, v in s.items()})
        out.append(judge(name, cur, MIN_ABS.get(cur, 0), s))
    return out


def sklik():
    if not enabled("sklik"):
        return [([], "Sklik: connector disabled")]
    ms = [m for m in markets() if m.get("sklik_user_id")]
    if not ms:
        return [([], "Sklik: no sklik_user_id in client.json → markets, skipped")]
    sk = _load("sklik_server", "mcp/sklik_mcp/server.py")
    info = sk._call("client.get")
    credit = {info["user"]["userId"]: info["user"].get("walletCredit")}
    credit.update({f["userId"]: f.get("walletCredit") for f in info.get("foreignAccounts", [])})
    out, spend7 = [], {}
    for m in ms:
        uid, name, cur = int(m["sklik_user_id"]), f"Sklik {m['code']}", "CZK"
        rep = sk._call("campaigns.createReport", {"dateFrom": str(base_from), "dateTo": str(y)},
                       {"statGranularity": "daily"}, user_id=uid)
        assert rep.get("status") == 200, rep.get("statusMessage")
        s, rows = {}, []
        for off in range(0, int(rep.get("totalCount", 0)), 100):   # readReport pages by at most 100
            body = sk._call("campaigns.readReport", rep["reportId"], {"offset": off, "limit": 100,
                            "displayColumns": ["id", "totalMoney", "conversions", "conversionValue"]}, user_id=uid)
            assert body.get("status") == 200, body.get("statusMessage")
            rows += body.get("report", [])
        for c in rows:
            for st in c.get("stats") or []:
                d = str(st["date"])
                d = f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else d[:10]
                a = s.get(d, (0, 0, 0))
                # totalMoney is in halers, conversionValue already in CZK
                s[d] = (a[0] + st.get("totalMoney", 0) / 100, a[1] + st.get("conversions", 0), a[2] + st.get("conversionValue", 0))
        DAILY[name] = (cur, {d: v[0] for d, v in s.items()})
        out.append(judge(name, cur, MIN_ABS.get(cur, 0), s))
        spend7[uid] = sum(s.get(str(y - dt.timedelta(days=i)), (0,))[0] for i in range(7)) / 7
    # detector.sklik_wallet_user_id: several accounts drawing on one wallet → its credit vs their summed spend
    wallet = DET.get("sklik_wallet_user_id")
    pools = {int(wallet): sum(spend7.values())} if wallet else spend7
    for uid, avg in pools.items():
        cr = credit.get(uid)
        if cr is None:
            continue
        days = (cr / 100) / avg if avg else 99
        line = f"Sklik credit (account {uid}): {cr / 100:,.0f} Kč ≈ {days:.1f} days at {avg:,.0f} Kč/day"
        out.append(([f"Sklik credit {cr / 100:,.0f} Kč – about {days:.1f} days left"] if days < CREDIT_DAYS else [], line))
    return out


def pacing():
    """Week-to-date spend (Monday … yesterday) vs the approved weekly plan; on Monday the finished previous week."""
    path = os.path.join(ROOT, DET.get("plan_file") or "tools/detect/plan.json")
    if not os.path.exists(path):
        return [([], "Plan pacing: no plan file (copy tools/detect/plan.example.json to plan.json)")]
    plan = json.load(open(path))
    base = CLIENT.get("fx", {}).get("report_currency", "")
    monday = y - dt.timedelta(days=y.weekday())
    week = plan.get("weeks", {}).get(str(monday))
    if not week:
        return [([], f"Plan pacing: no plan for the week of {monday}")]
    days = [monday + dt.timedelta(days=i) for i in range((y - monday).days + 1)]
    frac = len(days) / 7
    actual, notes = {}, {}
    for name, (cur, series) in DAILY.items():
        platform = name.rsplit(" ", 1)[0]          # "Google Ads CZ" → "Google Ads"
        v, note = fx(sum(series.get(str(d), 0) for d in days), cur)
        actual[platform] = actual.get(platform, 0) + v
        if note:
            notes.setdefault(platform, set()).add(note)
    # optional groups: {"Xmas Search": {"name_like": "Xmas |%", "channel": "SEARCH"}} – Google Ads campaigns by name
    groups = plan.get("groups", {})
    if groups and enabled("google_ads"):
        ads = _ads()
        for g, rule in groups.items():
            q = f"campaign.name LIKE '{rule['name_like']}'" + (f" AND campaign.advertising_channel_type = '{rule['channel']}'" if rule.get("channel") else "")
            for m in [m for m in markets() if m.get("google_ads")]:
                for r in ads._search(m["google_ads"].replace("-", ""), f"""SELECT metrics.cost_micros FROM campaign
                        WHERE {q} AND segments.date BETWEEN '{monday}' AND '{y}'"""):
                    v, note = fx(int(r["metrics"].get("costMicros", 0)) / 1e6, m.get("currency", ""))
                    actual[g] = actual.get(g, 0) + v
                    if note:
                        notes.setdefault(g, set()).add(note)
    out = []
    for k, weekly in week.items():
        due = weekly * frac
        a = actual.get(k, 0)
        pct = a / due if due else 0
        p = [f"Plan pacing {k}: {a:,.0f} {base} = {pct:.0%} of the plan to date ({due:,.0f} of {weekly:,.0f} {base}/week)"] \
            if due and pct > PACE_ALERT else []
        extra = f" ({'; '.join(sorted(notes[k]))})" if k in notes else ""
        out.append((p, f"Plan {k}, week of {monday} ({len(days)}/7 days): {a:,.0f} {base} vs {due:,.0f} {base} due "
                       f"({pct:.0%}), week plan {weekly:,.0f} {base}{extra}"))
    return out


def feeds(state):
    if not enabled("merchant_center"):
        return [([], "Merchant Center: connector disabled")]
    ms = [m for m in markets() if m.get("merchant_data_source")]
    if not ms:
        return [([], "Feeds: no merchant_data_source (accounts/<id>/dataSources/<id>) in client.json → markets, skipped")]
    import google.auth, google.auth.transport.requests, requests
    cred, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/content"])
    cred.refresh(google.auth.transport.requests.Request())
    h = {"Authorization": f"Bearer {cred.token}"}
    if CLIENT.get("google", {}).get("cloud_project"):
        h["x-goog-user-project"] = CLIENT["google"]["cloud_project"]
    out = []
    for m in ms:
        name = f"Feed {m['code']}"
        r = requests.get(f"https://merchantapi.googleapis.com/datasources/v1/{m['merchant_data_source']}/fileUploads/latest",
                         headers=h, timeout=60).json()
        st, items, t = r.get("processingState"), int(r.get("itemsTotal") or 0), r.get("uploadTime", "")
        age = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(t.replace("Z", "+00:00"))).total_seconds() / 3600 if t else 999
        prev = state.get(name)
        p = []
        if st == "FAILED":
            p.append(f"{name} last upload FAILED")
        if age > 30:
            p.append(f"{name} not refreshed for {age:.0f} h")
        if st == "SUCCEEDED" and prev and items < 0.8 * prev:
            p.append(f"{name} items {items:,} vs {prev:,} last time")
        if st == "SUCCEEDED" and items:
            state[name] = items
        out.append((p, f"{name}: {st}, {items:,} items, {age:.0f} h old (last run {prev or '–'})"))
    return out


def main():
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    checks, errors = [], []
    for label, fn in (("Google Ads", google_ads), ("Sklik", sklik), ("Plan", pacing), ("Feeds", lambda: feeds(state))):
        try:
            checks += fn()
        except Exception as e:   # a broken check is itself a problem worth a push
            errors.append(f"{label} check failed: {type(e).__name__}: {str(e)[:150]}")
    if not DRY:
        json.dump(state, open(STATE, "w"), indent=1)
    exp_path = os.path.join(ROOT, "tools", "detect", "expected.json")
    exp = [e for e in (json.load(open(exp_path)) if os.path.exists(exp_path) else []) if e["until"] >= str(today)]
    known = lambda x: next((e["why"] for e in exp if x.startswith(e["prefix"])), None)
    raw = [x for p, _ in checks for x in p]
    problems = [x for x in raw if not known(x)] + errors
    expected = [f"{x} (expected: {known(x)})" for x in raw if known(x)]
    head = "All good ✅" if not problems else "We have a problem ⚠️ – " + "; ".join(problems)
    body = (f"**{head}**\n\nYesterday {y} vs median {base_from}–{base_to}.\n\n" +
            "\n".join(f"- {line}" for _, line in checks) + "".join(f"\n- ERROR {e}" for e in errors) +
            ("\n\nExpected, not alerted:\n" + "\n".join(f"- {x}" for x in expected) if expected else "") + "\n")
    if DRY:
        print(body)
        return
    os.makedirs(os.path.join(ROOT, "reports"), exist_ok=True)
    with open(os.path.join(ROOT, "reports", f"{today}_detect.md"), "w") as f:
        f.write(body)
    print(head)
    if "--no-push" not in sys.argv:
        notify(f"{NAME} detector", head)


if __name__ == "__main__":
    main()
