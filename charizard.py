#!/usr/bin/env python3
"""Watches Fanatics Collect Buy Now for graded Charizards from 2016 or earlier
and alerts you when one is well under its recent eBay sale prices.

It never buys. Listings come from Crawlora and eBay sales from CompsAPI. It does
not use your Fanatics account.

  python3 charizard.py scan      scan if one is due, and send alerts
  python3 charizard.py preview   scan now and print values, without alerts
"""
import datetime
import json
import os
import re
import statistics
import sys
import time
import urllib.parse
import zoneinfo

from bot import Api, ApiError

SETTINGS = {
    "last_year": 2016,        # newest card year to include
    "discount": 0.25,         # alert when at least this far under value
    "min_price": 20,          # skip listings cheaper than this, in dollars
    "min_sales": 4,           # matching sales needed to value a card
    "scan_hours": [8, 20],    # two scans a day, from these Eastern hours
    "value_days": 14,         # look a card's value up again after this
    "max_pages": 12,          # 100 listings each
    "alerts_per_scan": 10,
    "lookups_per_scan": 6,    # eBay lookups in one scan
    "lookups_per_month": 78,  # of the 100 on the free plan; bot.py has the rest
    "credits_per_month": 1800,  # of Crawlora's 2,000 on the free plan
}
STATE = "charizard.json"
EASTERN = zoneinfo.ZoneInfo("America/New_York")
SALES_API = "https://api.compsapi.com/v1/comps"
LIST_API = "https://api.crawlora.net/api/v1/fanaticscollect/search"

SAME = {"first": "1st", "jpn": "japanese", "japan": "japanese", "jp": "japanese",
        "rev": "reverse", "signed": "auto", "autograph": "auto", "autographed": "auto",
        "grey": "gray", "stamp": "stamped", "deutsch": "german", "chinese": "chinese"}
# If one title has any of these and the other does not, they are different cards.
SPECIAL = {"1st", "shadowless", "japanese", "german", "french", "italian", "spanish",
           "korean", "chinese", "dutch", "portuguese", "russian", "polish", "reverse",
           "auto", "error", "promo", "celebrations", "reprint", "custom", "proxy",
           "classic", "lot", "topps", "carddass", "bandai", "kfc", "blaine", "blaines",
           "dark", "shining", "gold", "star", "delta", "crystal", "lv", "ex", "gx",
           "mega", "staff", "prerelease", "stamped", "cosmos", "cracked", "jumbo",
           "sealed", "pack", "gray", "4th", "uk", "rarity", "symbol", "poncho",
           "nonholo", "baseset2", "legendary", "pikachu", "secret", "full", "metal",
           "sticker", "coin", "movie", "vending", "cd", "deck", "trophy"}
PLAIN = {"pokemon", "charizard", "holo", "hologram", "holographic", "foil", "the", "of",
         "and", "card", "cards", "game", "tcg", "edition", "ed", "unlimited", "mint",
         "gem", "mt", "nm", "nrmt", "ex-mt", "exmt", "vg", "vgex", "good", "gd", "pr",
         "fr", "psa", "cgc", "bgs", "sgc", "tag", "beckett", "wotc", "rare", "english",
         "graded", "slab", "no", "number", "s"}


def tokens(title):
    t = str(title or "").lower().replace("é", "e").replace("’", "'").replace("'s", "")
    t = re.sub(r"non[- ]?holo\w*", " nonholo ", t)
    t = re.sub(r"base set (2|ii)\b(?!/)", " base set baseset2 ", t)
    t = re.sub(r"\b(vg|ex|nm)[-/ ](ex|mt|m)\b\+?", " ", t)     # condition words
    t = re.sub(r"\b(psa|cgc|bgs|sgc|tag|beckett)\s+\d+(\.\d)?\s+ex\b", " ", t)
    t = re.sub(r"\b(psa|cgc|bgs|sgc|tag|beckett)\s+\d+(\.\d)?", " ", t)
    return {SAME.get(w, w) for w in re.findall(r"[a-z0-9]+", t)}


def same_card(lot_title, sale_title):
    a, b = tokens(lot_title), tokens(sale_title)
    if "charizard" not in b or (a & SPECIAL) != (b & SPECIAL):
        return False
    number = re.search(r"#\s*0*(\d+)", lot_title)
    numbers = {x.lstrip("0") for x in re.findall(
        r"#\s*(\d+)|\b(\d{1,3})/\d{1,3}\b", sale_title) for x in x if x}
    if number and numbers and number[1] not in numbers:
        return False
    years = re.findall(r"\b(?:19|20)\d\d\b", sale_title)
    year = re.search(r"\b(?:19|20)\d\d\b", lot_title)
    if year and years and all(abs(int(y) - int(year[0])) > 1 for y in years):
        return False
    set_words = {w for w in a - PLAIN - SPECIAL if not w.isdigit()}
    return not set_words or len(set_words & b) * 2 >= len(set_words)


def search_text(title):
    """A short search: sellers word titles differently, so ask for only the main
    words here and let same_card() check each result."""
    want = tokens(title) - PLAIN
    words, special = [], []
    for w in re.findall(r"[a-z0-9]+", title.lower().replace("'s", "")):
        w = SAME.get(w, w)
        if w not in want or w in words + special or w.isdigit():
            continue
        (special if w in SPECIAL else words).append(w)
    return " ".join(["charizard"] + special[:2] + words[:2])


def money(x):
    try:
        return float(x["amount"] if isinstance(x, dict) else x)
    except (KeyError, TypeError, ValueError):
        return 0.0


def guide_price(row):
    """Fanatics' own estimate, if the feed passes it on."""
    for box in (row, row.get("extras") or {}):
        for k, v in box.items():
            if re.search(r"guide_?value|estimated_?value|market_?value", k, re.I) and money(v):
                return money(v)
    return 0.0


class Watcher:
    def __init__(self, state, fetch, s=SETTINGS, clock=time.time, log=print):
        self.state, self.fetch, self.s, self.now, self.log = state, fetch, s, clock, log
        for k, v in (("last_scan", 0), ("calls", []), ("credits", []), ("cards", {}),
                     ("told", {})):
            state.setdefault(k, v)

    def left(self, kind):
        month = datetime.datetime.fromtimestamp(self.now(), datetime.timezone.utc).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        self.state[kind] = [t for t in self.state[kind] if t >= month]
        limit = {"calls": "lookups_per_month", "credits": "credits_per_month"}[kind]
        return self.s[limit] - len(self.state[kind])

    def call(self, kind, url, **query):
        if self.left(kind) <= 0:
            raise ApiError("this month's free lookups are used up")
        self.state[kind].append(self.now())
        out = self.fetch(kind, url, query)
        rows = out.get("items") if kind == "calls" else (out.get("data") or {}).get("results")
        if not isinstance(rows, list):
            raise ApiError("unexpected response")
        return rows

    def due(self):
        """True once per slot: after 8 AM and after 8 PM Eastern by default."""
        now = datetime.datetime.fromtimestamp(self.now(), EASTERN)
        slots = [(now - datetime.timedelta(days=d)).replace(
            hour=h, minute=0, second=0, microsecond=0)
            for d in (0, 1) for h in self.s["scan_hours"]]
        return self.state["last_scan"] < max(x for x in slots if x <= now).timestamp()

    def listings(self):
        found = {}
        for page in range(1, self.s["max_pages"] + 1):
            rows = self.call("credits", LIST_API, q="charizard", marketplace="FIXED",
                             status="LIVE", max_year=self.s["last_year"], min_grade=1,
                             sort="recently_added", per_page=100, page=page)
            if page == 1 and rows and "preview" in sys.argv:
                self.log("  SAMPLE " + json.dumps(
                    {k: v for k, v in rows[0].items() if "image" not in k})[:3000])
            for x in rows:
                title = str(x.get("title") or "")
                year = x.get("year") or (re.findall(r"\b(?:19|20)\d\d\b", title) or [0])[0]
                price = money(x.get("asking_price")) or money(x.get("current_price"))
                try:
                    grade = f"{float(x['grade']):g}"
                    ok = (0 < int(year) <= self.s["last_year"] and float(grade) >= 1 and
                          x.get("marketplace", "FIXED") == "FIXED" and
                          "charizard" in title.lower() and price >= self.s["min_price"])
                    grader = {"BVG": "BGS", "CSG": "CGC"}.get(
                        x["grading_service"], x["grading_service"])
                    if ok and grader in ("PSA", "CGC", "BGS", "SGC"):
                        found[str(x["id"])] = {
                            "id": str(x["id"]), "title": title, "url": x["url"],
                            "price": price, "grader": grader, "grade": grade,
                            "guide": guide_price(x), "great": bool(x.get("great_price")),
                            "offers": bool(x.get("allow_offers"))}
                except (KeyError, TypeError, ValueError):
                    continue  # ungraded, or missing something we need
            if len(rows) < 100:
                break
        return list(found.values())

    def card_id(self, x):
        return " ".join(sorted(tokens(x["title"]))) + f"|{x['grader']}|{x['grade']}"

    def known(self, x):
        v = self.state["cards"].get(self.card_id(x))
        return v if v and v["ts"] > self.now() - self.s["value_days"] * 86400 else None

    def value(self, x):
        """{"n", "value"} from eBay sales of the same card and grade."""
        items = self.call("calls", SALES_API, q=search_text(x["title"]),
                          grader=x["grader"], grade=x["grade"], days=90)
        sales = []
        for i in items:
            if same_card(x["title"], i.get("title")) and money(i.get("price")):
                sales.append((str(i.get("last_sold") or ""), money(i["price"])))
        sales.sort(reverse=True)
        out = {"n": len(sales), "value": None, "seen": len(items), "ts": self.now()}
        if len(sales) >= self.s["min_sales"]:
            prices = [p for _, p in sales]
            # Falling price? Trust the newest three over the older ones.
            out["value"] = round(min(statistics.median(prices),
                                     statistics.median(prices[:3])), 2)
        self.state["cards"][self.card_id(x)] = out
        return out

    def scan(self):
        s, keep = self.s, 1 - self.s["discount"]
        found = self.listings()
        first_seen = self.state.setdefault("seen", {})
        fresh = [x["id"] for x in found if x["id"] not in first_seen]
        live = {x["id"] for x in found}
        self.state["seen"] = {i: t for i, t in first_seen.items() if i in live}
        self.state["seen"].update({i: self.now() for i in fresh})
        self.state["told"] = {i: p for i, p in self.state["told"].items() if i in live}
        self.state["cards"] = {k: v for k, v in self.state["cards"].items()
                               if v["ts"] > self.now() - s["value_days"] * 86400}

        # eBay lookups are limited, so check the likeliest bargains first.
        def promising(x):
            return x["great"] or 0 < x["price"] <= keep * x["guide"]
        queue = [x for x in found if promising(x) and not self.known(x)]
        queue.sort(key=lambda x: (x["id"] not in fresh,
                                  x["price"] / x["guide"] if x["guide"] else 1))
        budget = s["lookups_per_scan"]
        for x in queue:
            if budget <= 0 or self.known(x):
                continue
            budget -= 1
            try:
                v = self.value(x)
            except ApiError as e:
                self.log(f"  could not value a card: {e}")
                break
            worth = f"${v['value']:,.0f}" if v["value"] else "unknown"
            self.log(f"  {x['title']}: ${x['price']:,.0f}, eBay value {worth} from "
                     f"{v['n']} matching sales of {v['seen']} (guide ${x['guide']:,.0f})")
        deals = []
        for x in found:
            v, told = self.known(x), self.state["told"].get(x["id"])
            if (v and v["value"] and x["price"] <= keep * v["value"] and
                    (told is None or x["price"] < told * 0.95)):
                deals.append((x, v))
        deals.sort(key=lambda d: d[0]["price"] / d[1]["value"])
        self.state["last_scan"] = self.now()
        self.log(f"{len(found)} graded Charizards listed, {len(fresh)} new, "
                 f"{sum(map(promising, found))} promising, {len(deals)} great buys. Left this "
                 f"month: {self.left('calls')} eBay lookups, {self.left('credits')} credits")
        return deals[:s["alerts_per_scan"]]

    def message(self, deals):
        lines = []
        for x, v in deals:
            off = 1 - x["price"] / v["value"]
            title = x["title"].replace("`", "'")
            lines.append(
                f"### `{title}`\n"
                f"- **Buy Now price:** ${x['price']:,.2f}"
                f"{' (accepts offers)' if x['offers'] else ''}\n"
                f"- **Recent eBay value:** ${v['value']:,.0f}, from {v['n']} matching sales\n"
                f"- **Discount:** {off:.0%}\n"
                f"- [Open on Fanatics Collect]({x['url']})")
        return ("\n\n".join(lines) +
                "\n\nBefore tax and shipping. Check the card and version before you buy.")

    def alert(self, deals, post, user):
        number = self.state.get("issue")
        if deals:
            body = {"body": f"@{user}\n\n{self.message(deals)}"}
            if not (number and post(f"/issues/{number}/comments", body)):
                number = None
        if not number:
            text = ("Charizard alerts are on. Graded Charizards from 2016 or earlier that "
                    "are a great price on Fanatics Collect Buy Now will be posted here.")
            made = post("/issues", {"title": "Charizard alerts", "body": f"@{user}\n\n{text}"
                                    + (f"\n\n{self.message(deals)}" if deals else "")})
            if not made:
                raise ApiError("GitHub would not create the alerts thread")
            self.state["issue"] = made["number"]
        for x, _ in deals:
            self.state["told"][x["id"]] = x["price"]


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("scan", "preview"):
        sys.exit(__doc__)
    keys = {"calls": os.environ.get("COMPSAPI_KEY", "").strip(),
            "credits": os.environ.get("CRAWLORA_KEY", "").strip()}
    if not all(keys.values()):
        return print("Waiting for the CRAWLORA_KEY and COMPSAPI_KEY secrets")
    state = {}
    if os.path.exists(STATE):
        with open(STATE) as f:
            state = json.load(f)
    # CompsAPI's free plan allows 10 requests a minute.
    apis = {"calls": Api(SALES_API, 6.5), "credits": Api(LIST_API, 2)}
    headers = {"calls": "X-API-Key", "credits": "x-api-key"}

    def fetch(kind, url, query):
        out = apis[kind].send(f"{url}?{urllib.parse.urlencode(query)}", "lookup",
                              headers={headers[kind]: keys[kind]})
        return out if isinstance(out, dict) else {}

    def post(path, body):
        return apis["credits"].send(
            f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}{path}",
            "GitHub alert", json.dumps(body).encode(),
            {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"})

    w = Watcher(state, fetch)
    try:
        if sys.argv[1] == "preview":
            for x, v in w.scan():
                print(f"  WOULD ALERT ${x['price']:,.0f} vs ${v['value']:,.0f} {x['title']}")
        elif w.due():
            w.alert(w.scan(), post, os.environ["GITHUB_REPOSITORY"].split("/")[0])
        else:
            print("No scan due yet")
    finally:  # always keep the lookup counts, even after an error
        with open(STATE, "w") as f:
            json.dump(state, f)


if __name__ == "__main__":
    try:
        main()
    except ApiError as e:
        sys.exit(f"Error: {e}")
