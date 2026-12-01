"""Build a Search campaign from a JSON spec (campaigns/search_specs/*.json).

Each group gets keywords (phrase), and two RSAs: a promo ad using every line,
and an evergreen ad with the promo lines filtered out, so the promo ads can be
paused when the action ends while the campaign keeps running.

Usage: build_search_campaign.py SPEC [--apply]. Without --apply only the local
checks and the campaign dry run happen. The campaign is created PAUSED.

Optional spec keys: customer_id (default CZ), geo (2203), language (1021),
promo_regex (lines matching it only go into the promo ad). Optional group keys:
match (PHRASE), negatives (ad group level, phrase), pin (the first N group
headlines are pinned to position 1), and keywords given as [text, url] pairs
get their own final URL.
"""
import json, os, re, sys

sys.path.insert(0, os.path.dirname(__file__))
import server  # noqa: E402

CID = ""  # spec["customer_id"] is required
for _n in ("create_search_campaign", "add_negative_keywords", "create_ad_group", "add_keywords", "create_responsive_search_ad"):
    setattr(server, _n, getattr(getattr(server, _n), "fn", getattr(server, _n)))  # unwrap FastMCP tools
PROMO = re.compile(r"%|pondělí|akc|slev", re.I)


def kw_text(k):
    return k[0] if isinstance(k, list) else k


def shown(text):  # {KeyWord:default} counts as its default text
    return re.sub(r"\{KeyWord:([^}]*)\}", r"\1", text, flags=re.I)


def dedupe(xs):
    return list(dict.fromkeys(xs))


def ads_for(spec, g):
    ch, cd = spec["common_headlines"], spec["common_descriptions"]
    promo_h = dedupe(g["headlines"] + ch)[:15]
    promo_d = dedupe(g["descriptions"][:2] + cd)[:4]
    ever_h = dedupe([h for h in g["headlines"] + ch if not PROMO.search(h)])[:15]
    ever_d = dedupe([d for d in g["descriptions"] if not PROMO.search(d)] + [d for d in cd if not PROMO.search(d)])[:4]
    if (promo_h, promo_d) == (ever_h, ever_d):  # no promo lines: one ad is enough
        return {"evergreen": (ever_h, ever_d)}
    return {"promo": (promo_h, promo_d), "evergreen": (ever_h, ever_d)}


def check(spec):
    errs = []
    for g in spec["groups"]:
        for kind, (h, d) in ads_for(spec, g).items():
            if len(h) < 3 or len(d) < 2:
                errs.append(f"{g['name']} {kind}: {len(h)} headlines / {len(d)} descriptions")
            errs += [f"{g['name']}: headline {len(shown(x))}ch {x!r}" for x in h if len(shown(x)) > 30]
            errs += [f"{g['name']}: description {len(x)}ch {x!r}" for x in d if len(x) > 90]
        errs += [f"{g['name']}: path {p!r}" for p in g["path"] if len(p) > 15]
        errs += [f"{g['name']}: keyword {kw_text(k)!r}" for k in g["keywords"] if len(kw_text(k)) > 80 or len(kw_text(k).split()) > 10]
    return sorted(set(errs))


def ok(res, what):
    if not res.get("ok"):
        sys.exit(f"FAILED {what}: {json.dumps(res, ensure_ascii=False)[:800]}")
    return res


def main():
    global CID, PROMO
    spec = json.load(open(sys.argv[1]))
    CID = spec.get("customer_id", CID)
    if spec.get("promo_regex"):
        PROMO = re.compile(spec["promo_regex"], re.I)
    geo = dict(geo_target_id=spec.get("geo", 2203), language_id=spec.get("language", 1021))
    apply = "--apply" in sys.argv
    for g in spec["groups"]:
        if g.get("negatives") == "BRANDS":
            g["negatives"] = spec["brand_negatives"]
    errs = check(spec)
    if errs:
        sys.exit("local checks failed:\n" + "\n".join(errs))
    print("local checks ok:", len(spec["groups"]), "groups")

    if not apply:
        ok(server.create_search_campaign(CID, spec["name"], spec["daily_budget"], **geo, dry_run=True), "campaign dry run")
        print("campaign dry run ok")
        return

    existing = server._search(CID, f"SELECT campaign.id, campaign.name FROM campaign WHERE campaign.status != REMOVED")
    camp_id = next((r["campaign"]["id"] for r in existing if r["campaign"]["name"] == spec["name"]), None)
    if camp_id is None:  # fresh build; otherwise resume into the existing campaign
        ok(server.create_search_campaign(CID, spec["name"], spec["daily_budget"], **geo, dry_run=False), "campaign")
        existing = server._search(CID, f"SELECT campaign.id, campaign.name FROM campaign WHERE campaign.status != REMOVED")
        camp_id = next(r["campaign"]["id"] for r in existing if r["campaign"]["name"] == spec["name"])
        ok(server.add_negative_keywords(CID, spec["negatives"], campaign_id=camp_id, dry_run=False), "negatives")
    print("campaign", camp_id)
    have = {r["adGroup"]["name"] for r in server._search(CID, f"SELECT ad_group.name FROM ad_group WHERE campaign.id = {camp_id} AND ad_group.status != REMOVED")}

    for g in spec["groups"]:
        if g["name"] in have:
            print("  skip existing", g["name"]); continue
        res = ok(server.create_ad_group(CID, camp_id, g["name"], g["bid"], dry_run=False), g["name"])
        ag = res["results"][0]["resourceName"].split("/")[-1]
        match = g.get("match", "PHRASE")
        plain = [k for k in g["keywords"] if not isinstance(k, list)]
        if plain:
            ok(server.add_keywords(CID, ag, plain, match, dry_run=False), g["name"] + " keywords")
        own = [k for k in g["keywords"] if isinstance(k, list)]
        if own:  # keywords with their own landing page
            ok(server._mutate(CID, "adGroupCriteria", [{"create": {
                "adGroup": f"customers/{CID}/adGroups/{ag}", "status": "ENABLED",
                "keyword": {"text": t, "matchType": match}, "finalUrls": [u]}} for t, u in own], False), g["name"] + " keyword URLs")
        if g.get("negatives"):
            ok(server.add_negative_keywords(CID, g["negatives"], ad_group_id=ag, dry_run=False), g["name"] + " negatives")
        pins = {h: 1 for h in g["headlines"][:g.get("pin", 0)]}
        ids = {}
        for kind, (h, d) in ads_for(spec, g).items():
            r = ok(server.create_responsive_search_ad(CID, ag, g["url"], h, d, *(g["path"] + ["", ""])[:2],
                                                      headline_pins={k: v for k, v in pins.items() if k in h} or None, dry_run=False), f"{g['name']} {kind} ad")
            ids[kind] = r["results"][0]["resourceName"].split("~")[-1]
        print(f"  {ag} {g['name']}: {len(g['keywords'])} kw, ads {ids}")
    print("DONE, campaign PAUSED:", camp_id)


if __name__ == "__main__":
    main()
