#!/usr/bin/env python3
"""Watches Fanatics Collect Buy Now for graded cards you care about (see WATCHES)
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

# What to look for. Every word in "need" must be in the title.
WATCHES = [
    {"name": "Charizard, 2016 or earlier", "q": "charizard", "need": ["charizard"],
     "max_year": 2016, "min_price": 20},
    {"name": "Dragon Ball Fusion World", "q": "dragon ball fusion world",
     "need": ["fusion", "world"], "min_price": 10, "max_price": 100},
    {"name": "Gundam TCG", "q": "gundam card game", "need": ["gundam"],
     "min_year": 2025, "min_price": 10, "max_price": 100},
    {"name": "Riftbound", "q": "riftbound", "need": ["riftbound"],
     "min_price": 10, "max_price": 100},
    {"name": "One Piece: Luffy", "q": "one piece luffy", "need": ["one", "piece", "luffy"],
     "min_price": 10, "max_price": 100},
    {"name": "One Piece: Nami", "q": "one piece nami", "need": ["one", "piece", "nami"],
     "min_price": 10, "max_price": 100},
]
SETTINGS = {
    "discount": 0.25,         # alert when at least this far under value
    "check_ratio": 0.85,      # check eBay when price / Fanatics guide is below this
    "min_sales": 4,           # matching eBay sales needed to value a card
    "scan_hours": [8, 20],    # two scans a day, from these Eastern hours
    "value_days": 14,         # look a card's value up again after this
    "alerts_per_scan": 10,
    "lookups_per_scan": 6,    # most eBay lookups in one scan
    "lookups_per_month": 78,  # of the 100 on the free plan; bot.py has the rest
    "credits_per_month": 1800,  # of Crawlora's 2,000 on the free plan
}
STATE = "charizard.json"
EASTERN = zoneinfo.ZoneInfo("America/New_York")
SALES_API = "https://api.compsapi.com/v1/comps"
LIST_API = "https://api.crawlora.net/api/v1/fanaticscollect/search"

SAME = {"first": "1st", "jpn": "japanese", "japan": "japanese", "jp": "japanese",
        "jap": "japanese", "cn": "chinese", "deutsch": "german", "rev": "reverse",
        "signed": "auto", "autograph": "auto", "autographed": "auto", "grey": "gray",
        "stamp": "stamped", "alternate": "alt", "aa": "alt"}
# If one title has any of these and the other does not, they are different cards.
SPECIAL = {"1st", "shadowless", "japanese", "german", "french", "italian", "spanish",
           "korean", "chinese", "dutch", "portuguese", "russian", "polish", "reverse",
           "auto", "error", "promo", "celebrations", "reprint", "custom", "proxy",
           "classic", "lot", "topps", "carddass", "bandai", "kfc", "blaine",
           "dark", "shining", "gold", "star", "delta", "crystal", "lv", "ex", "gx",
           "mega", "staff", "prerelease", "stamped", "cosmos", "cracked", "jumbo",
           "sealed", "pack", "gray", "4th", "uk", "rarity", "symbol", "poncho",
           "nonholo", "baseset2", "legendary", "pikachu", "secret", "full", "metal",
           "sticker", "coin", "movie", "vending", "cd", "deck", "trophy", "pristine"}
GAME_SPECIAL = {"japanese", "chinese", "korean", "french", "german", "italian", "spanish",
                "alt", "manga", "parallel", "signature", "showcase", "overnumbered",
                "serialized", "winner", "championship", "treasure", "anniversary",
                "pristine", "black", "wanted", "auto", "lot", "proxy", "custom",
                "reprint", "jumbo", "error", "gold", "sp", "judge"}
PLAIN = {"pokemon", "charizard", "holo", "hologram", "holographic", "foil", "the", "of",
         "and", "card", "cards", "game", "tcg", "edition", "ed", "unlimited", "mint",
         "gem", "mt", "nm", "nrmt", "exmt", "vg", "vgex", "good", "gd", "pr",
         "fr", "psa", "cgc", "bgs", "sgc", "tag", "beckett", "wotc", "rare", "english",
         "graded", "slab", "no", "number", "s"}
GRADERS = r"(?:psa|cgc|bgs|sgc|tag|beckett)"


def tokens(title):
    t = str(title or "").lower().replace("é", "e").replace("’", "'").replace("'s", "")
    t = re.sub(r"non[- ]?holo\w*", " nonholo ", t)
    t = re.sub(r"base set (2|ii)\b(?!/)", " base set baseset2 ", t)
    t = re.sub(r"\b(vg|ex|nm)[-/ ](ex|mt|m)\b\+?", " ", t)     # condition words
    t = re.sub(rf"\b{GRADERS}\s+\d+(\.\d)?(\s+ex\b)?", " ", t)
    return {SAME.get(w, w) for w in re.findall(r"[a-z0-9]+", t)}


def same_card(ours, theirs):
    """Is this eBay title the same Charizard?"""
    a, b = tokens(ours), tokens(theirs)
    if "charizard" not in b or (a & SPECIAL) != (b & SPECIAL):
        return False
    number = re.search(r"#\s*0*(\d+)", ours)
    numbers = {x.lstrip("0") for pair in re.findall(
        r"#\s*(\d+)|\b(\d{1,3})/\d{1,3}\b", theirs) for x in pair if x}
    if number and numbers and number[1] not in numbers:
        return False
    years = re.findall(r"\b(?:19|20)\d\d\b", theirs)
    year = re.search(r"\b(?:19|20)\d\d\b", ours)
    if year and years and all(abs(int(y) - int(year[0])) > 1 for y in years):
        return False
    set_words = {w for w in a - PLAIN - SPECIAL if not w.isdigit()}
    return not set_words or len(set_words & b) * 2 >= len(set_words)


def search_text(title):
    """A short search: sellers word titles differently, so ask for only the main
    words here and let same_card() check each result."""
    want = tokens(title) - PLAIN - {"pristine"}
    words, special = [], []
    for w in re.findall(r"[a-z0-9]+", title.lower().replace("'s", "")):
        w = SAME.get(w, w)
        if w in want and w not in words + special and not w.isdigit():
            (special if w in SPECIAL else words).append(w)
    return " ".join(["charizard"] + special[:2] + words[:2])


def card_code(title):
    """'st10-006', '66' or '136a' from '#ST10-006', '#066' or '#136a'."""
    m = re.search(r"#\s*([A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)", title)
    return m[1].lower().lstrip("0") if m else None


def name_word(title):
    """The word just before the card number, usually the character."""
    before = re.findall(r"[a-z]+", title.split("#")[0].lower())
    return before[-1] if before else ""


def game_search(watch, title):
    code = card_code(title)
    if not code:
        return None
    words = list(watch["need"])
    if "-" not in code and name_word(title) not in words:
        words.append(name_word(title))
    return " ".join(w for w in words + [code] if w)


def same_game_card(watch, ours, theirs):
    a, b, code = tokens(ours), tokens(theirs), card_code(ours)
    if not code or not set(watch["need"]) <= b or (a & GAME_SPECIAL) != (b & GAME_SPECIAL):
        return False
    if "-" in code:
        return re.sub(r"\W", "", code) in re.sub(r"\W", "", theirs.lower())
    return code in {w.lstrip("0") for w in b} and (
        not name_word(ours) or name_word(ours) in b)


def money(x):
    try:
        return float(x["amount"] if isinstance(x, dict) else x)
    except (KeyError, TypeError, ValueError):
        return 0.0


class Watcher:
    def __init__(self, state, fetch, s=SETTINGS, clock=time.time, log=print):
        self.state, self.fetch, self.s, self.now, self.log = state, fetch, s, clock, log
        for k, v in (("last_scan", 0), ("calls", []), ("credits", []), ("priced", {}),
                     ("sent", {})):
            state.setdefault(k, v)

    # -------------------------------------------------------- limits and timing
    def left(self, kind):
        month = datetime.datetime.fromtimestamp(self.now(), datetime.timezone.utc).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        self.state[kind] = [t for t in self.state[kind] if t >= month]
        limit = {"calls": "lookups_per_month", "credits": "credits_per_month"}[kind]
        return self.s[limit] - len(self.state[kind])

    def allowance(self):
        """Spread the month's eBay lookups over the scans that are left."""
        now = datetime.datetime.fromtimestamp(self.now(), datetime.timezone.utc)
        end = (now.replace(day=1) + datetime.timedelta(days=32)).replace(day=1)
        scans = max(1, (end - now).days * len(self.s["scan_hours"]))
        return min(self.s["lookups_per_scan"], max(1, 2 * -(-self.left("calls") // scans)))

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

    # ------------------------------------------------------------ Fanatics side
    def read(self, watch, x):
        """One listing in our own shape, or None if it does not qualify."""
        title = " ".join(str(x.get("title") or "").split())
        price = money(x.get("asking_price")) or money(x.get("current_price"))
        extra, year = x.get("extras") or {}, int(x.get("year") or 0)
        grader = {"BVG": "BGS", "CSG": "CGC"}.get(x["grading_service"], x["grading_service"])
        if grader not in ("PSA", "CGC", "BGS", "SGC") or x.get("marketplace") != "FIXED":
            return None
        # Fanatics rounds PSA 1.5 up to 2, so trust the title first.
        m = re.search(rf"\b{grader}\s+(\d+(?:\.\d)?)\b", title, re.I)
        grade = f"{float(m[1] if m else x['grade']):g}"
        if not (set(watch["need"]) <= tokens(title)
                and watch["min_price"] < price < watch.get("max_price", 1e9)
                and watch.get("min_year", 0) <= year <= watch.get("max_year", 9999)
                and (year or "max_year" not in watch)):
            return None
        # Without a ratio, Fanatics' "value" is only a placeholder.
        guide = float(extra.get("value") or 0) if extra.get("guidePriceRatio") else 0.0
        return {"id": str(x["id"]), "title": title, "url": x["url"], "price": price,
                "grader": grader, "grade": grade, "guide": guide,
                "sure": int(extra.get("confidenceValue") or 0),
                "offers": bool(x.get("allow_offers")), "watch": watch["name"]}

    def listings(self, watch):
        """The newest listings, and those furthest under Fanatics' guide price."""
        found = {}
        query = {k: watch[k] for k in ("q", "min_year", "max_year", "min_price", "max_price")
                 if k in watch}
        for sort in ("recently_added", "best_value"):
            for x in self.call("credits", LIST_API, marketplace="FIXED", status="LIVE",
                               min_grade=1, sort=sort, per_page=100, page=1, **query):
                try:
                    row = self.read(watch, x)
                except (KeyError, TypeError, ValueError):
                    continue  # ungraded, or missing something we need
                if row:
                    found[row["id"]] = row
        return list(found.values())

    # ---------------------------------------------------------------- eBay side
    def card_id(self, x):
        return " ".join(sorted(tokens(x["title"]))) + f"|{x['grader']}|{x['grade']}"

    def known(self, x):
        v = self.state["priced"].get(self.card_id(x))
        return v if v and v["ts"] > self.now() - self.s["value_days"] * 86400 else None

    def value(self, x):
        """Look up eBay sales of the same card and grade."""
        watch = next(w for w in WATCHES if w["name"] == x["watch"])
        game = watch["need"] != ["charizard"]
        query = game_search(watch, x["title"]) if game else search_text(x["title"])
        items = self.call("calls", SALES_API, q=query, grader=x["grader"],
                          grade=x["grade"], days=90) if query else []
        sales = []
        for i in items:
            title = str(i.get("title") or "")
            if money(i.get("price")) and (same_game_card(watch, x["title"], title) if game
                                          else same_card(x["title"], title)):
                sales.append((str(i.get("last_sold") or ""), money(i["price"])))
        sales.sort(reverse=True)
        prices = [p for _, p in sales]
        out = {"n": len(sales), "seen": len(items), "ts": self.now(), "value": None,
               "rough": round(statistics.median(prices), 2) if prices else None}
        if len(prices) >= self.s["min_sales"]:
            # Falling price? Trust the newest three over the older ones.
            out["value"] = round(min(statistics.median(prices),
                                     statistics.median(prices[:3])), 2)
        self.state["priced"][self.card_id(x)] = out
        return out

    # ------------------------------------------------------------------- deals
    def cheap(self, x):
        return 0 < x["price"] <= self.s["check_ratio"] * x["guide"]

    def verdict(self, x):
        """(value, note) if this is a great buy, else None."""
        v, keep = self.known(x), 1 - self.s["discount"]
        if not v:
            return None
        if v["value"]:
            return ((v["value"], f"eBay, from {v['n']} matching sales")
                    if x["price"] <= keep * v["value"] else None)
        # Too few eBay sales: only trust a well-supported Fanatics guide price,
        # and only if the few eBay sales we did find do not disagree.
        if (x["sure"] >= 3 and 0 < x["price"] <= keep * x["guide"]
                and (not v["rough"] or x["price"] <= 0.85 * v["rough"])):
            return x["guide"], (f"Fanatics' guide only, since eBay had {v['n']} matching "
                                "sales. Check this one yourself")
        return None

    def scan(self):
        s, found, worked = self.s, {}, 0
        for watch in WATCHES:
            try:
                rows = self.listings(watch)
            except ApiError as e:
                self.log(f"  could not search {watch['name']}: {e}")
                continue
            worked += 1
            for x in rows:
                found.setdefault(x["id"], x)
            self.log(f"  {watch['name']}: {len(rows)} checked, "
                     f"{sum(self.cheap(x) for x in rows)} under guide price")
        if not worked:
            raise ApiError("no search worked, will retry")
        now = self.now()
        self.state["priced"] = {k: v for k, v in self.state["priced"].items()
                                if v["ts"] > now - s["value_days"] * 86400}
        self.state["sent"] = {k: v for k, v in self.state["sent"].items()
                              if v["ts"] > now - 90 * 86400}

        # eBay lookups are limited, so check the likeliest bargains first.
        queue = [x for x in found.values() if self.cheap(x) and not self.known(x)]
        queue.sort(key=lambda x: (x["sure"] < 3, x["price"] / x["guide"]))
        budget = self.allowance()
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
            self.log(f"  {x['title']}: ${x['price']:,.0f}, eBay value {worth} from {v['n']} "
                     f"matching sales of {v['seen']} (guide ${x['guide']:,.0f}, "
                     f"confidence {x['sure']})")
        deals = []
        for x in found.values():
            good, sent = self.verdict(x), self.state["sent"].get(x["id"])
            if good and (not sent or x["price"] < sent["price"] * 0.95):
                deals.append((x, *good))
        deals.sort(key=lambda d: d[0]["price"] / d[1])
        self.state["last_scan"] = now
        self.log(f"{len(found)} cards checked, {len(deals)} great buys, "
                 f"{sum(not self.known(x) for x in queue)} waiting for an eBay check. "
                 f"Left this month: {self.left('calls')} eBay lookups, "
                 f"{self.left('credits')} credits")
        return deals[:s["alerts_per_scan"]]

    # ------------------------------------------------------------------ alerts
    def message(self, deals):
        parts = []
        for x, value, note in deals:
            title = x["title"].replace("`", "'")
            parts.append(
                f"### `{title}`\n"
                f"- **Buy Now price:** ${x['price']:,.2f}"
                f"{' (accepts offers)' if x['offers'] else ''}\n"
                f"- **Value:** about ${value:,.0f} ({note})\n"
                f"- **Discount:** {1 - x['price'] / value:.0%}\n"
                f"- [Open on Fanatics Collect]({x['url']})")
        return ("\n\n".join(parts) +
                "\n\nBefore tax and shipping. Check the card and version before you buy.")

    def alert(self, deals, post, user):
        number = self.state.get("issue")
        if deals:
            body = {"body": f"@{user}\n\n{self.message(deals)}"}
            if not (number and post(f"/issues/{number}/comments", body)):
                number = None
        if not number:
            text = ("Deal alerts are on. Great prices on Fanatics Collect Buy Now will be "
                    "posted here for: " + "; ".join(w["name"] for w in WATCHES) + ".")
            made = post("/issues", {"title": "Fanatics deal alerts", "body": f"@{user}\n\n{text}"
                                    + (f"\n\n{self.message(deals)}" if deals else "")})
            if not made:
                raise ApiError("GitHub would not create the alerts thread")
            self.state["issue"] = made["number"]
        for x, *_ in deals:
            self.state["sent"][x["id"]] = {"price": x["price"], "ts": self.now()}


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
    # Free plans: CompsAPI allows 10 requests a minute, Crawlora 5.
    apis = {"calls": Api(SALES_API, 6.5), "credits": Api(LIST_API, 13)}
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
            for x, value, note in w.scan():
                print(f"  WOULD ALERT ${x['price']:,.0f} vs ${value:,.0f} {x['title']} ({note})")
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
