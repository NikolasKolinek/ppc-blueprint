"""Export a campaigns/search_specs/*.json Search spec to Sklik.

Two eta ads per group, as in Google: evergreen and promo (promo lines match the
spec's promo_regex, default %/pondělí/akce/sleva). Bids are scaled from the Google
ones by --bid-scale. {KeyWord:x} becomes x (Sklik has no keyword insertion);
keyword-level URLs are dropped – the group URL is used.

Usage: build_sklik_campaign.py SPEC --budget 500 [--bid-scale 0.7] [--apply] [--enable]
"""
import argparse, json, os, re, sys

sys.path.insert(0, os.path.dirname(__file__))
import server  # noqa: E402

T = {n: getattr(getattr(server, n), "fn", getattr(server, n))
     for n in ("create_search_campaign", "create_group", "add_keywords", "create_text_ad", "set_campaign_status")}
PROMO = re.compile(r"%|pondělí|akc|slev", re.I)


def plain(text):  # Sklik has no keyword insertion: use the default text
    return re.sub(r"\{KeyWord:([^}]*)\}", r"\1", text, flags=re.I)


def kw(k):
    return k[0] if isinstance(k, list) else k


def ads(spec, g):
    promo_re = re.compile(spec["promo_regex"], re.I) if spec.get("promo_regex") else PROMO
    gh = [plain(h) for h in g["headlines"] if not promo_re.search(h)]
    gd = [d for d in g["descriptions"] if not promo_re.search(d)]
    common_h = [h for h in spec["common_headlines"] if not promo_re.search(h) and not h.startswith(spec.get("brand_prefix", "\x00"))]
    ship = next(d for d in spec["common_descriptions"] if not promo_re.search(d))
    promo_h = next((h for h in spec["common_headlines"] if promo_re.search(h)), None)
    promo_d = next((d for d in spec["common_descriptions"] if promo_re.search(d)), None)
    h3 = spec.get("sklik_headline3") or next((h for h in common_h if "Doprava" in h), common_h[0])
    h2 = gh[1] if len(gh) > 1 else next(h for h in common_h if h != h3)
    out = {"evergreen": dict(headline1=gh[0], headline2=h2, headline3=h3,
                             description=(gd or g["descriptions"] or [ship])[0], description2=ship)}
    if promo_d and promo_h:
        out["promo"] = dict(headline1=gh[0], headline2=promo_h, headline3=h3,
                            description=(gd or [ship])[0], description2=promo_d)
    return out


def ok(res, what):
    if not res.get("ok"):
        sys.exit(f"FAILED {what}: {json.dumps(res, ensure_ascii=False)[:800]}")
    return res


def new_id(res, key):
    for k in (key, key[:-1] + "Id"):
        v = res.get(k)
        if v:
            return v[0] if isinstance(v, list) else v
    sys.exit(f"no id in response: {json.dumps(res, ensure_ascii=False)[:500]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec"); ap.add_argument("--budget", type=float, required=True)
    ap.add_argument("--bid-scale", type=float, default=0.7)
    ap.add_argument("--apply", action="store_true"); ap.add_argument("--enable", action="store_true")
    a = ap.parse_args()
    spec = json.load(open(a.spec))

    # local validation of everything via the tools' own dry runs
    ok(T["create_search_campaign"](spec["name"], a.budget, spec["negatives"], dry_run=True), "campaign")
    for g in spec["groups"]:
        ok(T["create_group"](1, g["name"], round(g["bid"] * a.bid_scale, 1), dry_run=True), g["name"])
        ok(T["add_keywords"](1, [kw(k) for k in g["keywords"]], g.get("match", "PHRASE").lower(), dry_run=True), g["name"] + " kw")
        for kind, ad in ads(spec, g).items():
            ok(T["create_text_ad"](1, final_url=g["url"], dry_run=True, **ad), f"{g['name']} {kind}")
    print("dry run ok:", len(spec["groups"]), "groups")
    if not a.apply:
        return

    res = ok(T["create_search_campaign"](spec["name"], a.budget, spec["negatives"], dry_run=False), "campaign")
    camp = new_id(res, "campaignIds"); print("campaign", camp)
    for g in spec["groups"]:
        res = ok(T["create_group"](camp, g["name"], round(g["bid"] * a.bid_scale, 1), dry_run=False), g["name"])
        grp = new_id(res, "groupIds")
        ok(T["add_keywords"](grp, [kw(k) for k in g["keywords"]], g.get("match", "PHRASE").lower(), dry_run=False), g["name"] + " kw")
        ids = {k: new_id(ok(T["create_text_ad"](grp, final_url=g["url"], dry_run=False, **ad), k), "adIds")
               for k, ad in ads(spec, g).items()}
        print(f"  {grp} {g['name']}: {len(g['keywords'])} kw, ads {ids}")
    if a.enable:
        print("enable", ok(T["set_campaign_status"](camp, "active", dry_run=False), "enable").get("mode"))


if __name__ == "__main__":
    main()
