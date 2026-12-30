"""Turns the card bot's recorded sales into prices.json for the inventory app."""
import json, re, sqlite3, statistics, sys, time, collections
db, state, out = sys.argv[1:4]
now, rows = time.time(), []
def add(src, title, grader, grade, sales):
    sales.sort(reverse=True); p = [x[1] for x in sales]
    rows.append({"t": title, "g": grader, "r": grade, "n": len(p), "v": round(statistics.median(p), 2),
                 "lo": min(p), "hi": max(p), "d": time.strftime("%Y-%m-%d", time.gmtime(sales[0][0])), "s": src})
G = r"\b(psa|cgc|bgs|beckett|sgc)\b"
cc = collections.defaultdict(list)
for key, price, ts in sqlite3.connect(db).execute("SELECT t.key||'|'||(COALESCE(v.variant,'') LIKE '%center%'),t.price,t.ts FROM trades t LEFT JOIN variants v ON v.mint=t.mint WHERE t.ts>?", (now - 90*86400,)):
    cc[key].append((ts, round(price, 2)))
for key, sales in cc.items():
    name, year, grader, grade, center = key.split("|")
    m = re.search(G + r" (\d+(?: 5\b)?)( pristine)?", name); num = re.search(r"\d+(\.\d)?", grade)
    if not (m and num): continue
    title = (name[:m.start()] + name[m.end():]).strip()
    if center == "1" and "center" not in title: title += " pokemon center version"
    if "pristine" in name or "pristine" in grade: title += " pristine"
    add("Collector Crypt", " ".join(title.split()), {"beckett": "BGS"}.get(m[1], m[1].upper()), num[0], sales)
fan = collections.defaultdict(list)
for watch, title, grader, grade, price, ts in json.load(open(state)).get("book", {}).values():
    t = re.sub(r"\b(PSA|CGC|BGS|SGC)\s+\d+(\.\d)?\b", " ", title)
    prist = " pristine" if re.search("pristine", t, re.I) else ""
    t = re.sub(r"\b(GEM|MINT|NM|MT|EX|VG|PRISTINE|EXMT|NM-MT|VG-EX|EX-MT)\b\+?", " ", t)
    fan[(" ".join(t.split()).strip(" -+") + prist, grader, grade)].append((ts, price))
for (t, g, r), sales in fan.items(): add("Fanatics", t, g, r, sales)
open(out, "w").write("[\n" + ",\n".join(json.dumps(r, separators=(",", ":"), ensure_ascii=False) for r in rows) + "\n]\n")
print(len(rows), collections.Counter(r["s"] for r in rows), "sales", sum(r["n"] for r in rows))
