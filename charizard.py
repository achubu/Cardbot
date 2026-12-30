#!/usr/bin/env python3
"""Watches Fanatics Collect auctions for graded Charizards from 2016 or earlier
and alerts you when one is well under its recent sale prices.

It never bids. Listings and sale prices come from CompsAPI, not from your account.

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

from bot import Api, ApiError

SETTINGS = {
    "last_year": 2016,        # newest card year to include
    "discount": 0.25,         # alert when at least this far under value
    "buyer_premium": 0.20,    # Fanatics adds this to a winning bid
    "min_guide": 40,          # skip cards worth less than this, in dollars
    "min_sales": 4,           # matching sales needed to value a card
    "alert_hours": 30,        # only alert when this close to the end
    "closing_hours": 4,       # scan more often, and remind you, inside this
    "lookups_per_scan": 6,    # sale lookups in one scan
    "lookups_per_month": 78,  # of the 100 on the free plan; bot.py has the rest
}
STATE = "charizard.json"
API = "https://api.compsapi.com/v1/"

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


def when(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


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


class Watcher:
    def __init__(self, state, fetch, s=SETTINGS, clock=time.time, log=print):
        self.state, self.fetch, self.s, self.now, self.log = state, fetch, s, clock, log
        for k, v in (("last_scan", 0), ("ends", []), ("calls", []), ("prices", {}),
                     ("alerted", {})):
            state.setdefault(k, v)

    def lookups_left(self):
        month = datetime.datetime.fromtimestamp(self.now(), datetime.timezone.utc).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        self.state["calls"] = [t for t in self.state["calls"] if t >= month]
        return self.s["lookups_per_month"] - len(self.state["calls"])

    def call(self, path, **query):
        if self.lookups_left() <= 0:
            raise ApiError("this month's lookups are used up")
        self.state["calls"].append(self.now())
        out = self.fetch(path, query)
        if not isinstance(out, dict) or not isinstance(out.get("items"), list):
            raise ApiError(f"{path}: unexpected response")
        return out["items"]

    def due(self):
        age = self.now() - self.state["last_scan"]
        closing = any(0 < e - self.now() < self.s["closing_hours"] * 3600
                      for e in self.state["ends"])
        return age > 20 * 3600 or (closing and age > 50 * 60)

    def lots(self):
        found = []
        for x in self.call("active", source="fanatics", q="charizard", per_page=200):
            auth, raw = x.get("authenticity") or {}, x.get("raw") or {}
            title = x.get("title") or ""
            year = raw.get("year") or (re.findall(r"\b(?:19|20)\d\d\b", title) or [None])[0]
            try:
                if (int(year) > self.s["last_year"] or x["format"] != "AUCTION" or
                        "charizard" not in title.lower()):
                    continue
                found.append({"id": x["item_id"], "title": title, "url": x["url"],
                              "bid": float(x["price"]), "ends": when(x["ends_at"]),
                              "grader": auth["grader"], "grade": f"{float(auth['grade']):g}",
                              "guide": float(raw.get("guide_value") or 0)})
            except (KeyError, TypeError, ValueError):
                continue  # ungraded, or missing something we need
        return found

    def total(self, lot):
        return lot["bid"] * (1 + self.s["buyer_premium"])

    def value(self, lot):
        """{"n", "value"} from recent matching sales. Looked up once per lot."""
        if lot["id"] in self.state["prices"]:
            return self.state["prices"][lot["id"]]
        items = self.call("comps", q=search_text(lot["title"]),
                          grader=lot["grader"], grade=lot["grade"], days=90)
        sales = []
        for x in items:
            if x.get("item_id") == lot["id"] or not same_card(lot["title"], x.get("title")):
                continue
            try:
                price = float(x["price"])
            except (KeyError, TypeError, ValueError):
                continue
            if price > 0:
                sales.append((str(x.get("last_sold") or ""), price))
        sales.sort(reverse=True)
        out = {"n": len(sales), "value": None, "ends": lot["ends"], "seen": len(items)}
        if len(sales) >= self.s["min_sales"]:
            prices = [p for _, p in sales]
            # Falling price? Trust the newest three over the older ones.
            out["value"] = round(min(statistics.median(prices),
                                     statistics.median(prices[:3])), 2)
        self.state["prices"][lot["id"]] = out
        return out

    def scan(self, preview=False):
        lots = self.lots()
        now, s = self.now(), self.s
        self.state["last_scan"] = now
        self.state["ends"] = sorted({l["ends"] for l in lots})
        for k in ("prices", "alerted"):  # forget auctions that finished
            self.state[k] = {i: v for i, v in self.state[k].items() if v["ends"] > now - 86400}
        keep = 1 - s["discount"]
        near = [l for l in lots if preview or 0 < l["ends"] - now < s["alert_hours"] * 3600]
        # Fanatics' own guide price is free, so use it to skip obvious non-deals.
        cheap = [l for l in near if not l["guide"] or
                 (l["guide"] >= s["min_guide"] and self.total(l) <= keep * l["guide"])]
        cheap.sort(key=lambda l: self.total(l) / l["guide"] if l["guide"] else 1)
        budget, deals = s["lookups_per_scan"], []
        for lot in cheap:
            if lot["id"] not in self.state["prices"]:
                if budget <= 0:
                    continue
                budget -= 1
            try:
                v = self.value(lot)
            except ApiError as e:
                self.log(f"  could not value a card: {e}")
                break
            worth = f"${v['value']:,.0f}" if v["value"] else "unknown"
            self.log(f"  {lot['title']}: ${self.total(lot):,.0f} with premium, value {worth} "
                     f"from {v['n']} matching sales of {v['seen']} "
                     f"(guide ${lot['guide']:,.0f})")
            if not v["value"] or self.total(lot) > keep * v["value"]:
                continue
            closing = lot["ends"] - now < s["closing_hours"] * 3600
            told = self.state["alerted"].get(lot["id"])
            if not told or (closing and not told["closing"]):
                deals.append((lot, v, closing))
        self.log(f"{len(lots)} graded Charizard auctions from {s['last_year']} or earlier, "
                 f"{len(near)} ending soon, {len(deals)} to alert, "
                 f"{self.lookups_left()} lookups left this month")
        return deals

    def message(self, deals):
        lines = []
        for lot, v, closing in deals:
            limit = v["value"] * (1 - self.s["discount"]) / (1 + self.s["buyer_premium"])
            hours = max(0, (lot["ends"] - self.now()) / 3600)
            title = lot["title"].replace("`", "'")
            lines.append(
                f"### `{title}`\n"
                f"- **Bid now:** ${lot['bid']:,.0f} (${self.total(lot):,.0f} with the "
                f"{self.s['buyer_premium']:.0%} buyer's premium)\n"
                f"- **Recent value:** ${v['value']:,.0f}, from {v['n']} matching sales\n"
                f"- **Still a great buy up to a bid of:** ${int(limit):,}\n"
                f"- **Ends in:** about {hours:.0f} hours{' (last reminder)' if closing else ''}\n"
                f"- [Open on Fanatics Collect]({lot['url']})")
        return "\n\n".join(lines) + "\n\nBefore tax and shipping. Check the card and version first."

    def alert(self, deals, post, user):
        number = self.state.get("issue")
        if deals:
            body = {"body": f"@{user}\n\n{self.message(deals)}"}
            if not (number and post(f"/issues/{number}/comments", body)):
                number = None
        if not number:
            text = ("Charizard alerts are on. Graded Charizard auctions from 2016 or "
                    "earlier that look like great buys will be posted here.")
            made = post("/issues", {"title": "Charizard alerts", "body": f"@{user}\n\n{text}"
                                    + (f"\n\n{self.message(deals)}" if deals else "")})
            if not made:
                raise ApiError("GitHub would not create the alerts thread")
            self.state["issue"] = made["number"]
        for lot, _, closing in deals:
            self.state["alerted"][lot["id"]] = {"ends": lot["ends"], "closing": closing}


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("scan", "preview"):
        sys.exit(__doc__)
    key = os.environ.get("COMPSAPI_KEY", "").strip()
    if not key:
        sys.exit("Error: COMPSAPI_KEY is not set")
    state = {}
    if os.path.exists(STATE):
        with open(STATE) as f:
            state = json.load(f)
    api = Api("https://api.compsapi.com", 6.5)  # the free plan allows 10 a minute

    def fetch(path, query):
        return api.send(f"{API}{path}?{urllib.parse.urlencode(query)}", path,
                        headers={"X-API-Key": key})

    def post(path, body):
        return api.send(f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}{path}",
                        "GitHub alert", json.dumps(body).encode(),
                        {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"})

    w = Watcher(state, fetch)
    try:
        if sys.argv[1] == "preview":
            for lot, _, _ in w.scan(preview=True):
                print("  WOULD ALERT", lot["title"])
        elif w.due():
            w.alert(w.scan(), post, os.environ["GITHUB_REPOSITORY"].split("/")[0])
        else:
            print("No scan due yet")
    finally:  # always keep the lookup count, even after an error
        with open(STATE, "w") as f:
            json.dump(state, f)


if __name__ == "__main__":
    try:
        main()
    except ApiError as e:
        sys.exit(f"Error: {e}")
