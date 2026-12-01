"""Shopping tiering builder for one product category: hero PMax + Manual Shopping HIGH / MID / LOW (skill
shopping-tiering). Production code from a client rollout, made client-neutral; every account constant comes from the
category config (no defaults). No product is in two campaigns:

  PMax "<Name> | ONG | BOFU | MIX | PMax | Hero"       custom_label_4 = hero, one feed-only asset group per L2
                                                      + "Other" for the remaining L2s
  Manual Shopping HIGH / MID / LOW                     everything else in the category, hero excluded
  existing catch-all PMax                              the category asset groups paused, Top Sellers gets an
                                                      excluded L1 unit (launch)

Query routing in the Manual trio:
  HIGH (prio 2) : brands PHRASE + product lines PHRASE      -> generic queries, cheap
  MID  (prio 1) : brands EXACT + generic words PHRASE + product lines PHRASE + non-hero product names PHRASE
  LOW  (prio 0) : brands EXACT                              -> product intent
  all three     : the client's own-brand negative list (OWN_BRAND_LIST) + an irrelevant-terms list
An account allows 20 negative keyword lists, so only MID gets a shared list; HIGH and LOW carry the brands as
campaign negatives.

A config module (campaigns/tiering_<category>.py) defines the ACCOUNT block – C (customer id), MERCHANT, FEED_LABEL,
GEO, U (site URL), LOGO, BUSINESS_NAME (asset ids), OWN_BRAND_LIST, IRRELEVANT_LIST ("" if none), OWN_BRAND_SET (PMax
brand exclusion shared set), TOP_SELLERS (catch-all campaign id), OWN_BRAND_PREFIX, TIER_CPC {HI, MID, LOW} in account
currency – and the category: L1 or SCOPE, NAME, PMAX_BUDGET, TROAS, TIERS {HI, MID, LOW: (budget, bid)},
GROUPS [(L2, landing page slug, asset group detail)] or [(l1, l2 or None, slug, detail)] with SCOPE, OTHER,
PLAMAX_GROUPS, LINES, ALIASES, NOT_BRANDS, GENERIC, optionally MID_SET, EXCLUDE_BRANDS.
  SCOPE  {l1: None | {"only": [...]} | {"except": [...]}}   items are L2 names or (L2, L3) tuples

Input data: products.json (shopping_product rows of the category: brand, title) and result.json (label sheet rows:
name, custom_label_4). Run through tools/run_env.py. Validate-only calls count toward the daily operation quota –
check the size with `count` (offline) and apply once.
"""
import os, sys, json, re, unicodedata
from urllib.parse import quote
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "mcp", "ads_write_mcp"))
import server  # noqa: E402

C = MERCHANT = FEED_LABEL = LOGO = BUSINESS_NAME = OWN_BRAND_LIST = IRRELEVANT_LIST = TOP_SELLERS = U = None  # from the config
OWN_BRAND_PREFIX = None
SUFFIX = "utm_source=google&utm_medium=cpc&utm_campaign={_campaign}&utm_id={campaignid}"
PACK = re.compile(r"\s\d+([.,]\d+)?\s*(x\s*\d+\s*)?(ml|g|ks|kus\w*|l|kg|mg|pcs|tub\w*|sáč\w*)\b.*$")
TIER_NAMES = {"HI": ("1 HIGH prio | obecné", 2), "MID": ("2 MID prio | značka + kategorie", 1),
              "LOW": ("3 LOW prio | konkrétní produkty", 0)}
rn = lambda kind, n: f"customers/{C}/{kind}/{n}"
OWN_BRAND_SET = None   # BRANDS shared set with the client's own brand – PMax brand exclusion
TIER_CPC = None   # {"HI": …, "MID": …, "LOW": …} in account currency; TIERS in the configs only give the budgets
GEO = None
ACCOUNT_KEYS = ("C", "MERCHANT", "FEED_LABEL", "LOGO", "BUSINESS_NAME", "OWN_BRAND_LIST", "IRRELEVANT_LIST", "TOP_SELLERS",
                "U", "OWN_BRAND_SET", "GEO", "OWN_BRAND_PREFIX", "TIER_CPC")


def use_account(cfg):
    """Account constants from the config – all required (IRRELEVANT_LIST may be "")."""
    g = globals()
    for k in ACCOUNT_KEYS:
        v = getattr(cfg, {"C": "ACCOUNT", "U": "URL"}.get(k, k), None)
        if v is None:
            raise SystemExit(f"config is missing {({'C': 'ACCOUNT', 'U': 'URL'}).get(k, k)}")
        g[k] = v


def scope(cfg):
    """{l1: ("all", excluded items) | ("only", included items)}; an item is an L2 or an (L2, L3) tuple."""
    raw = getattr(cfg, "SCOPE", None) or {cfg.L1: None}
    out = {}
    for l1, spec in raw.items():
        if spec is None:
            out[l1] = ("all", [])
        elif "only" in spec:
            out[l1] = ("only", list(spec["only"]))
        else:
            out[l1] = ("all", list(spec["except"]))
    return out


def groups(cfg):
    """[(selection, landing page slug, detail)] for the asset groups, "Ostatní" last (dropped when nothing is left)."""
    sc = scope(cfg)
    norm = [g if len(g) == 4 else (cfg.L1, *g) for g in cfg.GROUPS]
    out, taken = [], {}
    for l1, l2, url, detail in norm:
        out.append(({l1: ("only", [l2])} if l2 else {l1: sc[l1]}, url, detail))
        taken.setdefault(l1, []).append(l2)
    rest = {}
    for l1, (mode, items) in sc.items():
        t = taken.get(l1, [])
        if None in t:
            continue
        if mode == "all":
            rest[l1] = ("all", items + t)
        elif [i for i in items if i not in t]:
            rest[l1] = ("only", [i for i in items if i not in t])
    if rest:
        out.append((rest, *cfg.OTHER))
    return out


def tree(sel, node, leaf):
    """Listing tree of a selection: node(parent, kind, case) with kind SUBDIVISION / INCLUDED / EXCLUDED returns the
    node, leaf(parent) splits a selected branch by hero. Every subdivision gets its "everything else" unit."""
    pt = lambda level, v=None: {"productType": {"level": level, **({"value": v} if v else {})}}
    root = node(None, "SUBDIVISION", None)
    cats = [(l1, node(root, "SUBDIVISION", pt("LEVEL1", l1))) for l1 in sel]
    node(root, "EXCLUDED", pt("LEVEL1"))
    for (l1, cat), (mode, items) in zip(cats, sel.values()):
        l2s = [i for i in items if isinstance(i, str)]
        l3s = {}
        for i in items:
            if not isinstance(i, str):
                l3s.setdefault(i[0], []).append(i[1])
        if mode == "all" and not items:
            leaf(cat)
        elif mode == "all":
            for l2 in l2s:
                node(cat, "EXCLUDED", pt("LEVEL2", l2))
            for l2, l3 in l3s.items():
                sub = node(cat, "SUBDIVISION", pt("LEVEL2", l2))
                for v in l3:
                    node(sub, "EXCLUDED", pt("LEVEL3", v))
                leaf(node(sub, "SUBDIVISION", pt("LEVEL3")))
            leaf(node(cat, "SUBDIVISION", pt("LEVEL2")))
        else:
            for l2 in l2s:
                leaf(node(cat, "SUBDIVISION", pt("LEVEL2", l2)))
            for l2, l3 in l3s.items():
                sub = node(cat, "SUBDIVISION", pt("LEVEL2", l2))
                for v in l3:
                    leaf(node(sub, "SUBDIVISION", pt("LEVEL3", v)))
                node(sub, "EXCLUDED", pt("LEVEL3"))
            node(cat, "EXCLUDED", pt("LEVEL2"))


def unaccent(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def clean(s):
    # NFKC: compatibility characters such as the superscript in "Harvey⁵" are rejected as keywords
    s = re.sub(r"\(.*?\)", "", unicodedata.normalize("NFKC", s.replace("®", " ").replace("™", " ")).lower().replace("&", " ").replace("'", " ").replace("+", " ")
               .replace("´", "").replace("’", " ")).replace(".", " ")
    return re.sub(r"[^\w\s\-]", " ", re.sub(r"\s+", " ", s)).strip()


def variants(words):
    out = set()
    for w in words:
        w = re.sub(r"\s+", " ", w).strip()
        out |= {v for v in (w, unaccent(w), w.replace("-", " "), unaccent(w).replace("-", " ")) if v}
    return sorted(out)


def pmax_name(cfg, old=False):
    # naming: Oblast | Režim | Funnel | Publikum | Typ | Detail (skill google-ads); old=True finds legacy "PLA PMAX" names
    return f"{cfg.NAME} | ONG | BOFU | MIX | {'PLA PMAX' if old else 'PMax'} | Hero"


def tier_name(cfg, key):
    return f"{cfg.NAME} | ONG | BOFU | MIX | Shopping | {TIER_NAMES[key][0]}"


def mid_list_name(cfg):
    return f"Manual Shopping {cfg.LIST_NAME} – MID (značky přesná, kategorie, názvy produktů)"


def brand_terms(cfg, products):
    raw = sorted({clean(p.get("brand") or "") for p in products} - {""})
    terms = set()
    for b in raw:
        if (OWN_BRAND_PREFIX and b.startswith(OWN_BRAND_PREFIX)) or b in cfg.NOT_BRANDS:
            continue
        terms |= set(variants([b] + cfg.ALIASES.get(b, [])))
    gen = set(variants(cfg.GENERIC))
    return sorted(t for t in terms if t not in gen and t not in cfg.NOT_BRANDS and len(t) >= 3)


def product_names(cfg, result_rows, brands, lines):
    """Non-hero names minus pack size; skip brand + generic only (MID owns those) and names with a product line."""
    gen = set(variants(cfg.GENERIC))
    out = set()
    for r in result_rows:
        if r.get("custom_label_4") == "hero":
            continue
        name = PACK.sub("", " " + clean(r["Název"])).strip()
        words = name.split()[:8]
        while len(" ".join(words)) > 80:
            words = words[:-1]
        if len(words) < 3:
            continue
        name = " ".join(words)
        b = next((b for b in brands if name.startswith(b + " ")), "")
        rest = name[len(b):].strip()
        if not rest or rest in gen or all(w in gen for w in rest.split()):
            continue
        if any(re.search(rf"\b{re.escape(l)}\b", name) or re.search(rf"\b{re.escape(l)}\b", unaccent(name)) for l in lines):
            continue
        out.add(name)
    return sorted({v for n in out for v in (n, unaccent(n))})


def pmax_ops(cfg):
    name = pmax_name(cfg)
    budget, camp = rn("campaignBudgets", -1), rn("campaigns", -2)
    ops = [
        {"campaignBudgetOperation": {"create": {"resourceName": budget, "name": f"{name} budget",
            "amountMicros": str(cfg.PMAX_BUDGET * 1_000_000), "deliveryMethod": "STANDARD", "explicitlyShared": False}}},
        {"campaignOperation": {"create": {"resourceName": camp, "name": name, "status": "PAUSED",
            "advertisingChannelType": "PERFORMANCE_MAX", "campaignBudget": budget,
            "maximizeConversionValue": {"targetRoas": cfg.TROAS},
            "shoppingSetting": {"merchantId": MERCHANT, "feedLabel": FEED_LABEL},
            "brandGuidelinesEnabled": True,
            "brandGuidelines": {"mainColor": "#064740", "accentColor": "#064740"},   # new logo green, docs/brand
            "assetAutomationSettings": [{"assetAutomationType": "FINAL_URL_EXPANSION_TEXT_ASSET_AUTOMATION",
                                         "assetAutomationStatus": "OPTED_OUT"}],
            "containsEuPoliticalAdvertising": "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING"}}},
        {"campaignAssetOperation": {"create": {"campaign": camp, "asset": rn("assets", LOGO), "fieldType": "LOGO"}}},
        {"campaignAssetOperation": {"create": {"campaign": camp, "asset": rn("assets", BUSINESS_NAME), "fieldType": "BUSINESS_NAME"}}},
        {"campaignCriterionOperation": {"create": {"campaign": camp, "location": {"geoTargetConstant": f"geoTargetConstants/{GEO}"}}}},
        # own-brand exclusion like every PMax
        {"campaignCriterionOperation": {"create": {"campaign": camp, "negative": True,
                                                   "brandList": {"sharedSet": rn("sharedSets", OWN_BRAND_SET)}}}},
    ]   # no language criterion – like the other hero PMax (MIX)
    tmp, fid = -100, -10000
    kinds = {"SUBDIVISION": "SUBDIVISION", "INCLUDED": "UNIT_INCLUDED", "EXCLUDED": "UNIT_EXCLUDED"}
    for sel, url, detail in groups(cfg):   # "Ostatní" last: the named L2s out, everything else of the scope in
        ag = rn("assetGroups", tmp); ag_id = str(tmp); tmp -= 1
        ops.append({"assetGroupOperation": {"create": {"resourceName": ag, "campaign": camp,
                    "name": f"ONG | MIX | Hero | {detail}", "finalUrls": [U + url], "status": "ENABLED"}}})
        def node(parent, kind, case, ag=ag, ag_id=ag_id):
            nonlocal fid
            res = rn("assetGroupListingGroupFilters", f"{ag_id}~{fid}"); fid -= 1
            ops.append({"assetGroupListingGroupFilterOperation": {"create": {"resourceName": res, "assetGroup": ag,
                        "type": kinds[kind], "listingSource": "SHOPPING",
                        **({"parentListingGroupFilter": parent} if parent else {}), **({"caseValue": case} if case else {})}}})
            return res
        def leaf(parent, node=node):
            ex = getattr(cfg, "EXCLUDE_BRANDS", [])   # brands served by other campaigns (Unilabs = Krevní testy)
            if ex:
                hero = node(parent, "SUBDIVISION", {"productCustomAttribute": {"index": "INDEX4", "value": "hero"}})
                for b in ex:
                    node(hero, "EXCLUDED", {"productBrand": {"value": b}})
                node(hero, "INCLUDED", {"productBrand": {}})
            else:
                node(parent, "INCLUDED", {"productCustomAttribute": {"index": "INDEX4", "value": "hero"}})
            node(parent, "EXCLUDED", {"productCustomAttribute": {"index": "INDEX4"}})
        tree(sel, node, leaf)
    return ops


def manual_ops(cfg, mid_set, brands, lines, mid_terms=()):
    # one shared budget for the trio (otherwise it does not keep its priorities) and the tier CPC (TIER_CPC) also on
    # the ad group and every listing-group unit
    b = rn("campaignBudgets", -290)
    slug = "-".join(unicodedata.normalize("NFKD", cfg.NAME).encode("ascii", "ignore").decode().replace("+", " ").split())
    ops = [{"campaignBudgetOperation": {"create": {"resourceName": b, "name": f"PLA-Manual-{slug}",
            "amountMicros": str(sum(t[0] for t in cfg.TIERS.values()) * 1_000_000), "deliveryMethod": "STANDARD",
            "explicitlyShared": True}}}]
    for key, temp in (("HI", -300), ("MID", -400), ("LOW", -500)):
        name, prio = tier_name(cfg, key), TIER_NAMES[key][1]
        bid = getattr(cfg, "TIER_CPC", TIER_CPC)[key]   # SK configs give EUR
        camp, ag = rn("campaigns", temp - 1), rn("adGroups", temp - 2)
        ops += [
            {"campaignOperation": {"create": {"resourceName": camp, "name": name, "status": "PAUSED",
                "advertisingChannelType": "SHOPPING", "campaignBudget": b, "manualCpc": {},
                "shoppingSetting": {"merchantId": MERCHANT, "feedLabel": FEED_LABEL, "campaignPriority": prio},
                "networkSettings": {"targetGoogleSearch": True, "targetSearchNetwork": False, "targetContentNetwork": False},
                "finalUrlSuffix": SUFFIX, "urlCustomParameters": [{"key": "campaign", "value": quote(name)}],
                "containsEuPoliticalAdvertising": "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING"}}},
            {"campaignCriterionOperation": {"create": {"campaign": camp, "location": {"geoTargetConstant": f"geoTargetConstants/{GEO}"}}}},
            {"adGroupOperation": {"create": {"resourceName": ag, "campaign": camp, "name": "ONG | MIX | " + name.split(" | ")[-1],
                "status": "ENABLED", "type": "SHOPPING_PRODUCT_ADS", "cpcBidMicros": str(int(bid * 1_000_000))}}},
            {"adGroupAdOperation": {"create": {"adGroup": ag, "status": "ENABLED", "ad": {"shoppingProductAd": {}}}}},
        ]
        shared = [rn("sharedSets", s) for s in (OWN_BRAND_LIST, IRRELEVANT_LIST) if s] + ([mid_set] if key == "MID" and mid_set else [])   # IRRELEVANT_LIST may be empty
        ops += [{"campaignSharedSetOperation": {"create": {"campaign": camp, "sharedSet": s}}} for s in shared]
        seq = iter(range(-10, -1000, -1))
        def node(parent, kind, case, bid=None, ag=ag, temp=temp, seq=seq):
            rid = rn("adGroupCriteria", f"{temp - 2}~{temp * 10 + next(seq)}") if kind == "SUBDIVISION" else None
            ops.append({"adGroupCriterionOperation": {"create": {
                **({"resourceName": rid} if rid else {}), "adGroup": ag, "status": "ENABLED", "negative": kind == "EXCLUDED",
                **({"cpcBidMicros": str(int(bid * 1_000_000))} if bid else {}),
                "listingGroup": {"type": "SUBDIVISION" if kind == "SUBDIVISION" else "UNIT",
                                 **({"parentAdGroupCriterion": parent} if parent else {}), **({"caseValue": case} if case else {})}}}})
            return rid
        def leaf(parent, node=node, bid=bid):   # hero out (PMax), the rest of the scope bid
            node(parent, "EXCLUDED", {"productCustomAttribute": {"index": "INDEX4", "value": "hero"}})
            ex = getattr(cfg, "EXCLUDE_BRANDS", [])
            if ex:
                rest = node(parent, "SUBDIVISION", {"productCustomAttribute": {"index": "INDEX4"}})
                for b in ex:
                    node(rest, "EXCLUDED", {"productBrand": {"value": b}})
                node(rest, "INCLUDED", {"productBrand": {}}, bid=bid)
            else:
                node(parent, "INCLUDED", {"productCustomAttribute": {"index": "INDEX4"}}, bid=bid)
        tree(scope(cfg), node, leaf)
        neg = lambda text, mt: {"campaignCriterionOperation": {"create": {"campaign": camp, "negative": True,
                                "keyword": {"text": text, "matchType": mt}}}}
        if key == "HI":
            ops += [neg(t, "PHRASE") for t in brands]
        if key == "LOW":
            ops += [neg(t, "EXACT") for t in brands]
        if key in ("HI", "MID"):
            ops += [neg(p, "PHRASE") for p in lines]
        if key == "MID":
            ops += [neg(t, mt) for t, mt in mid_terms]
        ops += [neg(k, "PHRASE") for k in ("pilulky", "pilulce", "pilulku")]
    return ops


def build(cfg, products, result_rows):
    sets = server._search(C, "SELECT shared_set.name, shared_set.type FROM shared_set WHERE shared_set.status = 'ENABLED'")
    camps = {r["campaign"]["name"] for r in server._search(C, "SELECT campaign.name FROM campaign WHERE campaign.status != 'REMOVED'")}
    names = [pmax_name(cfg), pmax_name(cfg, old=True)] + [tier_name(cfg, k) for k in TIER_NAMES]
    reuse = getattr(cfg, "MID_SET", None)   # an existing empty list (no free slot and a stale list cannot be removed)
    in_campaign = reuse == "campaign"       # MID negatives as campaign criteria – no list slot needed (≤ 10 000)
    clash = [n for n in [mid_list_name(cfg)] if n in {r["sharedSet"]["name"] for r in sets} and not reuse] + [n for n in names if n in camps]
    if clash:
        sys.exit(f"already exists: {clash} – rerun is not supported")
    if not reuse and sum(r["sharedSet"]["type"] == "NEGATIVE_KEYWORDS" for r in sets) >= 20:
        sys.exit("no free negative keyword list slot")
    brands = brand_terms(cfg, products)
    lines = variants(cfg.LINES)
    names = product_names(cfg, result_rows, sorted({clean(p.get("brand") or "") for p in products}, key=len, reverse=True), lines)
    gen = variants(cfg.GENERIC)
    mid = [(t, "EXACT") for t in brands] + [(t, "PHRASE") for t in gen] + [(t, "PHRASE") for t in names]
    print({"brands": len(brands), "generic": len(gen), "names": len(names), "mid_list": len(mid)}, "| product lines", len(lines))
    if len(mid) > (9000 if in_campaign else 5000):
        sys.exit("MID negatives over the limit")
    if in_campaign:
        return pmax_ops(cfg) + manual_ops(cfg, None, brands, lines, mid)
    if reuse:
        mid_set, ops = rn("sharedSets", reuse), []
    else:
        mid_set = rn("sharedSets", -10)
        ops = [{"sharedSetOperation": {"create": {"resourceName": mid_set, "name": mid_list_name(cfg), "type": "NEGATIVE_KEYWORDS"}}}]
    ops += [{"sharedCriterionOperation": {"create": {"sharedSet": mid_set, "keyword": {"text": w, "matchType": mt}}}} for w, mt in mid]
    return ops + pmax_ops(cfg) + manual_ops(cfg, mid_set, brands, lines)


def launch(cfg):
    camps = {r["campaign"]["name"]: r["campaign"]["id"] for r in server._search(C, "SELECT campaign.name, campaign.id FROM campaign WHERE campaign.status != 'REMOVED'")}
    ids = [camps.get(pmax_name(cfg)) or camps[pmax_name(cfg, old=True)]] + [camps[tier_name(cfg, k)] for k in TIER_NAMES]
    ops = [{"assetGroupOperation": {"update": {"resourceName": rn("assetGroups", g), "status": "PAUSED"}, "updateMask": "status"}}
           for g in cfg.PLAMAX_GROUPS]
    nodes = [r["assetGroupListingGroupFilter"] for r in server._search(C, f"""SELECT asset_group_listing_group_filter.resource_name,
        asset_group_listing_group_filter.type, asset_group_listing_group_filter.parent_listing_group_filter, asset_group_listing_group_filter.case_value.product_type.level, asset_group_listing_group_filter.case_value.product_type.value,
        asset_group_listing_group_filter.case_value.product_custom_attribute.index, asset_group_listing_group_filter.case_value.product_custom_attribute.value
        FROM asset_group_listing_group_filter WHERE asset_group.id = {TOP_SELLERS}""")]
    root = [n["resourceName"] for n in nodes if not n.get("parentListingGroupFilter")]
    kids = [n for n in nodes if n.get("parentListingGroupFilter") == root[0]]
    ts = lambda i: rn("assetGroupListingGroupFilters", f"{TOP_SELLERS}~{i}")
    lg = lambda res, parent, typ, case: {"assetGroupListingGroupFilterOperation": {"create": {
        **({"resourceName": res} if res else {}), "assetGroup": rn("assetGroups", TOP_SELLERS), "parentListingGroupFilter": parent,
        "type": typ, "listingSource": "SHOPPING", "caseValue": case}}}
    l1_out = [{"productType": {"level": "LEVEL1", "value": l1}} for l1 in scope(cfg)]
    if all("productType" in n.get("caseValue", {}) for n in kids):   # CZ: root split by L1
        ops += [lg(ts(-1 - i), root[0], "UNIT_EXCLUDED", case) for i, case in enumerate(l1_out)]
    elif [n for n in kids if n["type"] == "SUBDIVISION"]:   # SK, a later category: the L1 subdivision exists – add to it
        sub = [n for n in kids if n["type"] == "SUBDIVISION"]
        assert len(sub) == 1, f"unexpected Top Sellers tree: {kids}"
        # an L1 shared with an earlier merged category (SK šport: Suplementy, then Elektro) is already excluded
        done = {n.get("caseValue", {}).get("productType", {}).get("value") for n in nodes
                if n.get("parentListingGroupFilter") == sub[0]["resourceName"] and n["type"] == "UNIT_EXCLUDED"}
        ops += [lg(None, sub[0]["resourceName"], "UNIT_EXCLUDED", case) for case in l1_out
                if case["productType"]["value"] not in done]
    else:   # SK, first category: root split by custom_label_3 = top_seller – the included unit becomes an L1 subdivision
        inc = [n for n in kids if n["type"] == "UNIT_INCLUDED"]
        assert len(inc) == 1, f"unexpected Top Sellers tree: {kids}"
        ops.append({"assetGroupListingGroupFilterOperation": {"remove": inc[0]["resourceName"]}})
        sub = ts(-1)
        ops.append(lg(sub, root[0], "SUBDIVISION", inc[0]["caseValue"]))
        ops += [lg(None, sub, "UNIT_EXCLUDED", case) for case in l1_out]
        ops.append(lg(None, sub, "UNIT_INCLUDED", {"productType": {"level": "LEVEL1"}}))
    ops += [{"campaignOperation": {"update": {"resourceName": rn("campaigns", c), "status": "ENABLED"}, "updateMask": "status"}} for c in ids]
    return ops


def main(cfg):
    """<config>.py build <products.json> <result.json> [--apply] | count <products.json> <result.json> | launch [--apply]"""
    what, apply = sys.argv[1], "--apply" in sys.argv
    use_account(cfg)
    if what in ("build", "count"):
        o = build(cfg, json.load(open(sys.argv[2])), json.load(open(sys.argv[3])))
        if what == "count":   # offline: sizes only, nothing sent to the mutate endpoint
            print("operations", len(o)); return
    elif what == "launch":
        o = launch(cfg)
    else:
        sys.exit(main.__doc__)
    res = server._mutate_multi(C, o, dry_run=not apply)
    print(what, res.get("mode"), "| operations", len(o), "| ok", res.get("ok"))
    if not res.get("ok"):
        print(json.dumps(res, ensure_ascii=False)[:3000]); sys.exit(1)
