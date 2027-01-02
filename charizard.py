#!/usr/bin/env python3
"""Watches Fanatics Collect Buy Now for graded cards you care about (see WATCHES)
and alerts you when one is well under what it has really been selling for, on both
Fanatics Collect and eBay.

It never buys. Fanatics listings and past sales come from Crawlora, and eBay sales
from CompsAPI. It does not use your Fanatics account.

  python3 charizard.py scan      scan if one is due, and send alerts
  python3 charizard.py preview   scan now and print values, without alerts
  python3 charizard.py nearby    look up sales of nearby grades for the watch list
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
import ebay
import watch
from sales_pool import SalesPool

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
    "min_saving": 5,          # and at least this many dollars under
    "check_ratio": 0.85,      # look closer when price / Fanatics guide is below this
    "min_sales": 4,           # matching sales needed to value a card
    "sales_days": 120,        # how far back Fanatics sales count
    "buyer_premium": 0.20,    # paid on top of the winning bid in Fanatics auctions
    "scan_hours": [8, 20],    # two scans a day, from these Eastern hours
    "value_days": 14,         # look a card's value up again after this
    "fresh_days": 1,          # but never alert on a value older than this
    "retry_days": 5,          # look again for a card with no eBay sales after this
    "low_days": 21,           # no deal if a copy sold this recently for about
    "low_margin": 1.15,       # the same price, or up to this much more
    "alerts_per_scan": 10,
    "sale_checks_per_scan": 30,  # most Fanatics past-sale lookups in one scan
    "lookups_per_scan": 6,    # most eBay lookups in one scan
    "lookups_per_month": 88,  # of the 100 on the free plan; bot.py has the rest
    "trawl_per_month": 225,   # of Trawl's 250 free credits; bot.py has the rest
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
    before = [w for w in re.findall(r"[a-z]+", title.split("#")[0].lower())
              if w not in ("sr", "scr", "sec", "lr", "r", "uc", "c", "l", "sp", "ur", "rare")]
    return before[-1] if before else ""


def game_search(watch, title):
    code = card_code(title)
    if not code:
        return None
    words = list(watch["need"])
    if "-" not in code and name_word(title) not in words:
        words.append(name_word(title))
    return " ".join(w for w in words + [code] if w)


def reprint(title):
    """One Piece's Premium Booster (PRB) reprints cards under their old numbers."""
    return bool(re.search(r"premium booster|\b(prb|rpb)[- ]?\d|\bthe best\b", str(title).lower()))


def set_words(watch, title):
    """Words of the set name, which sellers and PSA put in front of the character."""
    skip = PLAIN | SPECIAL | GAME_SPECIAL | CONDITION | set(watch["need"]) | {
        "dragon", "ball", "super", "league", "legends", "booster", "starter", "monkey", "art", name_word(title)}
    words = re.findall(r"[a-z]+", title.split("#")[0].lower().replace("'s", ""))
    return [w for w in dict.fromkeys(words) if len(w) > 3 and w not in skip]


def same_game_card(watch, ours, theirs):
    a, b, code = tokens(ours), tokens(theirs), card_code(ours)
    if (not code or not set(watch["need"]) <= b or (a & GAME_SPECIAL) != (b & GAME_SPECIAL)
            or reprint(ours) != reprint(theirs)):
        return False
    if "-" in code:
        if re.sub(r"\W", "", code) in re.sub(r"\W", "", theirs.lower()):
            return True
        # PSA's own wording has no full code: "OP05-AWAKENING OF THE NEW ERA #119".
        start, _, number = code.rpartition("-")
        t = theirs.lower()
        if not re.search(rf"(?<![\w-])#?\s?0*{re.escape(number.lstrip('0'))}(?![\w/-])", t) or (
                name_word(ours) not in b):
            return False
        sets = set(re.findall(r"\b(?:op|eb|st|fb|sb|gd)\d\d\b", t))
        words = set_words(watch, ours)
        return start in sets if sets else bool(words) and len(set(words) & b) * 2 >= len(words)
    return code in {w.lstrip("0") for w in b} and (
        not name_word(ours) or name_word(ours) in b)


def money(x):
    try:
        return float(x["amount"] if isinstance(x, dict) else x)
    except (KeyError, TypeError, ValueError):
        return 0.0


CONDITION = {"gem", "mint", "mt", "nm", "nrmt", "exmt", "vg", "vgex", "good", "gd", "pr",
             "fr", "poor", "fair", "excellent", "very", "near"}


def identity(title):
    """The words that say which card it is, without the grade's description."""
    return " ".join(sorted(tokens(title) - CONDITION))


def pool(grader, grade):
    """9.5s sell for about the same whoever graded them, so share their sales."""
    return "ANY" if str(grade) == "9.5" else grader


def quality(grader, grade, title):
    """A number for comparing copies of one card: higher is better."""
    score, top = float(grade), tokens(title) & {"pristine", "black"}
    if score == 10 and "black" in top and grader == "BGS":
        return 10.8
    if score == 10 and grader in ("PSA", "BGS"):
        return 10.6     # usually worth a little more than a CGC Pristine 10
    if score == 10 and top:
        return 10.5     # CGC Pristine 10, well above a plain CGC 10
    return score + (0.1 if grader == "PSA" else 0)


class Watcher:
    list_api, sales_api, words = LIST_API, SALES_API, staticmethod(tokens)
    money = staticmethod(money)
    pool, identity = staticmethod(pool), staticmethod(identity)
    watchlist = services = None  # set in main()
    ebay = None  # set in main() once the eBay keys exist

    def __init__(self, state, fetch, s=SETTINGS, clock=time.time, log=print):
        self.state, self.fetch, self.s, self.now, self.log = state, fetch, s, clock, log
        for k, v in (("last_scan", 0), ("calls", []), ("credits", []), ("worth", {}),
                     ("sent", {})):
            state.setdefault(k, v)

    # -------------------------------------------------------- limits and timing
    def left(self, kind):
        if kind == "calls" and self.services:
            return self.services.left()
        month = datetime.datetime.fromtimestamp(self.now(), datetime.timezone.utc).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        self.state[kind] = [t for t in self.state[kind] if t >= month]
        limit = {"calls": "lookups_per_month", "credits": "credits_per_month"}[kind]
        return self.s[limit] - len(self.state[kind])

    def allowance(self, kind):
        """Spread the month's free lookups over the scans that are left."""
        now = datetime.datetime.fromtimestamp(self.now(), datetime.timezone.utc)
        end = (now.replace(day=1) + datetime.timedelta(days=32)).replace(day=1)
        scans = max(1, (end - now).days * len(self.s["scan_hours"]))
        # The watch list needs 9 credits and a few eBay lookups of its own each scan.
        kept = (9 if kind == "credits" else self.watchlist.ebay_turns() + 1) * scans \
            if self.watchlist else 0
        spare = self.left(kind) - kept - ((4 if self.ebay else 2) * len(WATCHES) * scans if kind == "credits" else 0)
        most = self.s["lookups_per_scan" if kind == "calls" else "sale_checks_per_scan"]
        return min(most, max(1, 2 * -(-spare // scans)))

    def call(self, kind, url, **query):
        if kind == "calls" and self.services:
            return self.services.search(query["q"], query["grader"], query["grade"], query["days"])
        if self.left(kind) <= 0:
            raise ApiError("this month's free lookups are used up")
        self.state[kind].append(self.now())
        out = self.fetch(kind, url, query)
        box, name = (out, "items") if kind == "calls" else (out.get("data") or {}, "results")
        rows = box.get(name)
        if name in box and rows is None or box.get("total") == 0:
            return []  # nothing found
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
                "site_grade": x["grade"],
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

    # ------------------------------------------------------------- what it is worth
    def card_id(self, x):
        return identity(x["title"]) + (
            f"|{pool(x['grader'], x['grade'])}|{x['grade']}")

    def known(self, x):
        v = self.state["worth"].get(self.card_id(x))
        return v if v and v["ts"] > self.now() - self.s["value_days"] * 86400 else None

    def matching(self, x):
        """(search text, a test for whether another title is the same card)."""
        watch = next(w for w in WATCHES if w["name"] == x["watch"])
        if watch["need"] == ["charizard"]:
            return search_text(x["title"]), lambda t: same_card(x["title"], t)
        return game_search(watch, x["title"]), lambda t: same_game_card(watch, x["title"], t)

    def ebay_searches(self, x):
        """Searches to try on eBay. Many sellers write only the end of the card number,
        so the set name and that come first, then the whole number."""
        query, _ = self.matching(x)
        watch, code = next(w for w in WATCHES if w["name"] == x["watch"]), card_code(x["title"])
        if query and watch["need"] != ["charizard"] and "-" in code:
            words, name = set_words(watch, x["title"]), name_word(x["title"])
            if words:
                return [" ".join(dict.fromkeys(w for w in (
                    *watch["need"], name, code.rpartition("-")[2], words[0]) if w)), query]
        return [query] if query else []

    def lowest(self, sales):
        """The lowest recent sale, leaving out junk far below the rest."""
        recent = [p for t, p in sales if t > self.now() - self.s["low_days"] * 86400]
        mid = statistics.median(p for _, p in sales) if len(sales) >= 4 else 0
        return min((p for p in recent if p >= .3 * mid), default=None)

    def middle(self, sales):
        """A careful typical price from (date, price) pairs, or None if too few."""
        prices = [p for _, p in sorted(sales, reverse=True)]
        if len(prices) < self.s["min_sales"]:
            return None
        # Falling price? Trust the newest three over the older ones.
        return round(min(statistics.median(prices), statistics.median(prices[:3])), 2)

    def check_fanatics(self, x):
        """Value the card from its real past sales on Fanatics Collect."""
        query, same = self.matching(x)
        shared = pool(x["grader"], x["grade"]) == "ANY"
        only = {} if shared else {"grading_service": x["grader"]}
        label = r"(?:CGC|BGS|SGC)" if shared else x["grader"]
        rows = self.call("credits", LIST_API, q=query, status="SOLD", **only, min_grade=x["site_grade"],
                         max_grade=x["site_grade"], sort="latest_sale_date",
                         per_page=100, page=1) if query else []
        sales = []
        for i in rows:
            title = str(i.get("title") or "")
            sold = float((i.get("extras") or {}).get("soldDate") or 0)
            price = money(i.get("current_price")) or money(i.get("asking_price"))
            m = re.search(rf"\b{label}\s+(\d+(?:\.\d)?)\b", title, re.I)
            if (price and same(title) and (m or not shared) and (not m or f"{float(m[1]):g}" == x["grade"])
                    and sold > self.now() - self.s["sales_days"] * 86400):
                auction = i.get("marketplace") != "FIXED"
                sales.append((sold, price * (1 + self.s["buyer_premium"] * auction)))
        self.state["worth"][self.card_id(x)] = {
            "ts": self.now(), "fanatics": self.middle(sales), "fanatics_n": len(sales),
            "low": self.lowest(sales),
            "ebay": None, "ebay_n": None}

    def ebay_value(self, x):
        """(typical eBay sale price or None, number of matching sales, lowest recent one)."""
        _, same = self.matching(x)
        sales = {}
        for query in self.ebay_searches(x):
            for i in self.call("calls", SALES_API, q=query, grader=x["grader"], grade=x["grade"], days=90):
                price, title = money(i.get("price")), str(i.get("title") or "")
                if price and same(title):
                    try:
                        when = datetime.datetime.fromisoformat(
                            str(i.get("last_sold"))[:10]).replace(tzinfo=datetime.timezone.utc).timestamp()
                    except ValueError:
                        when = 0.0
                    sales[str(i.get("item_id") or len(sales))] = (when, price)
            if len(sales) >= 2:
                break
        rows = list(sales.values())
        # Even one or two real sales say more than none.
        value = self.middle(rows) or (round(statistics.median(p for _, p in rows), 2) if rows else None)
        return value, len(rows), self.lowest(rows)

    def check_ebay(self, x):
        v = self.state["worth"][self.card_id(x)]
        v["ebay"], v["ebay_n"], low = self.ebay_value(x)
        v["low"] = min((p for p in (v.get("low"), low) if p), default=None)

    # ------------------------------------------------------------------- deals
    def cheap(self, x):
        return 0 < x["price"] <= self.s["check_ratio"] * x["guide"]

    def better_copy(self, x):
        """The cheapest better-graded copy now on Fanatics Buy Now, or None."""
        def plain(title):
            return re.sub(r"\b(pristine|black label)\b", "", title, flags=re.I)
        query, same = self.matching({**x, "title": plain(x["title"])})
        mine, best = quality(x["grader"], x["grade"], x["title"]), None
        for i in self.call("credits", LIST_API, q=query, marketplace="FIXED", status="LIVE",
                           min_grade=1, sort="lowest_price", per_page=100, page=1) if query else []:
            title = " ".join(str(i.get("title") or "").split())
            price = money(i.get("asking_price")) or money(i.get("current_price"))
            grader = i.get("grading_service")
            m = re.search(rf"\b{re.escape(str(grader))}\s+(\d+(?:\.\d)?)\b", title, re.I)
            if (price and m and str(i.get("id")) != x["id"] and same(plain(title))
                    and quality(grader, m[1], title) > mine
                    and (not best or price < best[0])):
                best = (price, f"{grader} {m[1]}"
                        + (" Pristine" if "pristine" in tokens(title) else ""))
        return best

    def survives(self, x, price, value):
        """False if a better-graded copy costs about the same. A card is not worth
        more than a better copy of it, so that price caps the value."""
        try:
            best = self.better_copy(x)
        except ApiError as e:
            self.log(f"  could not compare other copies: {e}")
            return True
        if best and not self.good(price, min(value, best[0])):
            self.log(f"  skipped {x['title']} at ${price:,.0f}: a {best[1]} is ${best[0]:,.0f}")
            return False
        return True

    def good(self, price, value):
        return (price <= (1 - self.s["discount"]) * value
                and value - price >= self.s["min_saving"])

    def sold_lately(self, price, low):
        """True if a copy just sold for about this price, so it is no bargain."""
        return bool(low) and low <= price * self.s["low_margin"]

    def verdict(self, x, sure=True):
        """(value, note) if this is a great buy, else None. Only a value that real eBay
        sales back up counts as sure."""
        v = self.known(x)
        values = [v[k] for k in ("fanatics", "ebay") if v[k]] if v else []
        if not values:
            return None
        value = min(values)  # both must agree that it is cheap
        if not self.good(x["price"], value) or self.sold_lately(x["price"], v.get("low")):
            return None
        if sure and not v["ebay"]:
            return None
        note = [f"{name} about ${v[k]:,.0f} from {v[k + '_n']} sales"
                for k, name in (("fanatics", "Fanatics"), ("ebay", "eBay")) if v[k]]
        return value, ", ".join(note)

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
        self.state["worth"] = {k: v for k, v in self.state["worth"].items()
                                if v["ts"] > now - s["value_days"] * 86400}
        self.state["sent"] = {k: v for k, v in self.state["sent"].items()
                              if v["ts"] > now - 90 * 86400}

        # Lookups are limited, so check the likeliest bargains first.
        cheap = sorted((x for x in found.values() if self.cheap(x)),
                       key=lambda x: (x["sure"] < 3, x["price"] / x["guide"]))

        def check(kind, look, wanted):
            budget, failures = self.allowance(kind), 0
            for x in wanted:
                if budget <= 0:
                    break
                if look == self.check_fanatics and self.known(x):
                    continue  # another copy of the same card was just checked
                if look == self.check_ebay and self.known(x)["ebay_n"] is not None:
                    continue
                budget -= 1
                try:
                    look(x)
                except ApiError as e:
                    self.log(f"  a price check failed: {e}")
                    failures += 1
                    if failures == 3:
                        break

        check("credits", self.check_fanatics, cheap)
        # eBay is the scarcer one: confirm likely deals, then cards Fanatics lacks.
        hits = [x for x in found.values() if self.verdict(x, False)]
        # Prices move, so look again before an alert if the value is not from today.
        for x in hits:
            sent, v = self.state["sent"].get(x["id"]), self.known(x)
            if v and v["ts"] < now - s["retry_days" if v["ebay_n"] is not None and not v["ebay"]
                                       else "fresh_days"] * 86400 and not (
                    sent and x["price"] >= sent["price"] * 0.95):
                del self.state["worth"][self.card_id(x)]
        check("credits", self.check_fanatics, hits)
        hits = [x for x in hits if self.verdict(x, False)]
        gaps = [x for x in cheap if self.known(x) and not self.known(x)["fanatics"]
                and x["sure"] >= 3]
        check("calls", self.check_ebay, hits + gaps)
        deals = []
        for x in found.values():
            good, sent = self.verdict(x), self.state["sent"].get(x["id"])
            if good and (not sent or x["price"] < sent["price"] * 0.95):
                deals.append((x, *good))
        deals.sort(key=lambda d: d[0]["price"] / d[1])
        deals = [d for d in deals[:2 * s["alerts_per_scan"]]
                 if self.survives(d[0], d[0]["price"], d[1])]
        self.state["last_scan"] = now
        self.log(f"{len(found)} cards checked, {len(deals)} great buys, "
                 f"{sum(not self.known(x) for x in cheap)} waiting for a price check. "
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

    def alert(self, deals, post, user, ebay_deals=(), watch_deals=()):
        number = self.state.get("issue")
        text_of_deals = "\n\n".join(
            ([self.watchlist.message(watch_deals)] if watch_deals else [])
            + ([self.ebay.message(ebay_deals)] if ebay_deals else [])
            + ([self.message(deals)] if deals else []))
        if text_of_deals:
            body = {"body": f"@{user}\n\n{text_of_deals}"}
            if not (number and post(f"/issues/{number}/comments", body)):
                number = None
        if not number:
            text = ("Deal alerts are on. Great prices on Fanatics Collect Buy Now will be "
                    "posted here for: " + "; ".join(w["name"] for w in WATCHES) + ".")
            made = post("/issues", {"title": "Fanatics deal alerts", "body": f"@{user}\n\n{text}"
                                    + (f"\n\n{text_of_deals}" if text_of_deals else "")})
            if not made:
                raise ApiError("GitHub would not create the alerts thread")
            self.state["issue"] = made["number"]
        for x, *_ in deals:
            self.state["sent"][x["id"]] = {"price": x["price"], "ts": self.now()}
        for d in watch_deals:
            self.state["watch_sent"][d["id"]] = self.now()
        for d in ebay_deals:
            self.state["ebay_sent"][d["id"]] = self.now()


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("scan", "preview", "nearby"):
        sys.exit(__doc__)
    keys = {"calls": os.environ.get("COMPSAPI_KEY", "").strip(),
            "credits": os.environ.get("CRAWLORA_KEY", "").strip()}
    services = {"compsapi": keys["calls"], "trawl": os.environ.get("TRAWL_KEY", "").strip()}
    if not keys["credits"] or not any(services.values()):
        return print("Waiting for the CRAWLORA_KEY and COMPSAPI_KEY or TRAWL_KEY secrets")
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
    w.services = SalesPool(
        state.setdefault("sales_pool", {}), services,
        {"compsapi": SETTINGS["lookups_per_month"], "trawl": SETTINGS["trawl_per_month"]},
        lambda url, path, head: apis["calls"].send(url, path, headers=head, quota=True),
        time.time)
    app = [os.environ.get(k, "").strip() for k in ("EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET")]
    search = None
    if all(app):
        site, token = Api("https://api.ebay.com", 1), []

        def search(query):
            if not token:
                token.append(ebay.login(site.send, *app))
            return site.send(f"{ebay.SEARCH_URL}?{urllib.parse.urlencode(query)}", "eBay search",
                             headers={"Authorization": f"Bearer {token[0]}",
                                      "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"})
        w.ebay = ebay.EbayScan(
            w, WATCHES, lambda watch, sale, listing: (
                same_card(sale, listing) if watch["need"] == ["charizard"]
                else same_game_card(watch, sale, listing)), search)
    w.watchlist = watch.WatchList(w, search)
    try:
        if sys.argv[1] != "scan" or w.due():
            w.services.sync()
        if sys.argv[1] == "nearby":
            return w.watchlist.nearby()
        if sys.argv[1] == "preview":
            for x, value, note in w.scan():
                print(f"  WOULD ALERT ${x['price']:,.0f} vs ${value:,.0f} {x['title']} ({note})")
            for d in w.ebay.scan() if w.ebay else ():
                print(f"  WOULD ALERT eBay ${d['cost']:,.0f} vs ${d['value']:,.0f} {d['title']}")
            for d in w.watchlist.scan():
                print(f"  WOULD ALERT watch ${d['cost']:,.0f} vs ${d['value']:,.0f} "
                      f"{d['card']['name']} {d['card']['grader']} {d['card']['grade']} {d['url']}")
        elif w.due():
            deals = w.scan()
            w.alert(deals, post, os.environ["GITHUB_REPOSITORY"].split("/")[0],
                    w.ebay.scan() if w.ebay else (), w.watchlist.scan())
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
