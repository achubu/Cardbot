"""Turns the card bots' recorded sales into prices.json for the inventory app.

Usage: make_prices.py cc_paper.db charizard.json prices.json
Rows with "c" belong to one card on the watch list. Rows with "x" hold extras for one
card: "near" (sales of nearby grades) and "pop" (CGC population), never prices. "h" is the sale history:
[day number since 1970, price] or, for watch list cards, [day, price, source, sale id, title].
"near" is [day, price, source, grade, sale id, title].
"""
import json, os, re, sqlite3, statistics, sys, time, collections
db, state, out = sys.argv[1:4]
now, rows = time.time(), []
YEAR = 365 * 86400

def row(src, title, grader, grade, sales, value=None, **more):
    sales = sorted(sales, reverse=True)
    p = [x[1] for x in sales]
    rows.append({"t": title, "g": grader, "r": grade, "n": len(p),
                 "v": round(value or statistics.median(p), 2), "lo": min(p), "hi": max(p),
                 "d": time.strftime("%Y-%m-%d", time.gmtime(sales[0][0])), "s": src,
                 "h": [[int(x[0] // 86400), round(x[1], 2), *x[2:]] for x in sales[:60]][::-1], **more})

G = r"\b(psa|cgc|bgs|beckett|sgc)\b"
cc = collections.defaultdict(list)
for key, price, ts in sqlite3.connect(db).execute(
        "SELECT t.key||'|'||(COALESCE(v.variant,'') LIKE '%center%'),t.price,t.ts FROM trades t "
        "LEFT JOIN variants v ON v.mint=t.mint WHERE t.ts>?", (now - YEAR,)):
    cc[key].append((ts, price))
for key, sales in cc.items():
    name, year, grader, grade, center = key.split("|")
    m = re.search(G + r" (\d+(?: 5\b)?)( pristine)?", name); num = re.search(r"\d+(\.\d)?", grade)
    if not (m and num): continue
    title = (name[:m.start()] + name[m.end():]).strip()
    if center == "1" and "center" not in title: title += " pokemon center version"
    if "pristine" in name or "pristine" in grade: title += " pristine"
    row("Collector Crypt", " ".join(title.split()), {"beckett": "BGS"}.get(m[1], m[1].upper()), num[0], sales)

data = json.load(open(state))
fan = collections.defaultdict(list)
for watch, title, grader, grade, price, ts in data.get("book", {}).values():
    t = re.sub(r"\b(PSA|CGC|BGS|SGC)\s+\d+(\.\d)?\b", " ", title)
    prist = " pristine" if re.search("pristine", t, re.I) else ""
    t = re.sub(r"\b(GEM|MINT|NM|MT|EX|VG|PRISTINE|EXMT|NM-MT|VG-EX|EX-MT)\b\+?", " ", t)
    fan[(" ".join(t.split()).strip(" -+") + prist, grader, grade)].append((ts, price))
for (t, g, r), sales in fan.items(): row("Fanatics", t, g, r, sales)

root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
load = lambda f: json.load(open(os.path.join(root, f)))
found = data.get("watch_sales") or load("watch_sales.json")
for c in load("watch_cards.json"):
    sales = sorted(([*x[:3], k[1:], *x[3:4]] for k, x in found.get(c["id"], {}).items()
                    if x[0] > now - YEAR), reverse=True)
    if sales:
        p = [x[1] for x in sales]
        row("eBay and Fanatics", c["name"] + " " + c["set"], c["grader"], c["grade"], sales,
            min(statistics.median(p), statistics.median(p[:5])), c="ebay-" + c["id"])
extra = {}
for c in load("watch_cards.json"):
    own = [x for x in found.get(c["id"], {}).values() if x[0] > now - YEAR]
    near = sorted([*x[:4], k[1:], *x[4:5]] for k, x in data.get("near_sales", {}).get(c["id"], {}).items()
                  if x[0] > now - YEAR)
    if near and len(own) < 3:
        extra["ebay-" + c["id"]] = {"near": [[int(x[0] // 86400), *x[1:]] for x in near[-120:]]}
pops = load("pop.json")
for cid, c in load("pop_cards.json").items():
    v = [{"n": ", ".join(filter(None, (p["set"], p["no"] and "#" + p["no"], p["ver"], p["lang"]))),
          "t": p["total"], "by": p["by"], "a": p["auth"], "d": p["day"]}
         for p in (pops.get(i) for i in c["ids"]) if p]
    if v:
        extra.setdefault(cid, {})["pop"] = {"v": v, "sure": c["sure"]}
rows += [{"x": cid, "n": 0, "d": "", "s": "extras", **e} for cid, e in extra.items()]
open(out, "w").write("[\n" + ",\n".join(json.dumps(r, separators=(",", ":"), ensure_ascii=False) for r in rows) + "\n]\n")
print(len(rows), collections.Counter(r["s"] for r in rows), "sales", sum(r["n"] for r in rows))
