"""Finds graded Buy It Now deals on eBay, through eBay's official Browse API.

charizard.py runs this as part of its scan once EBAY_CLIENT_ID and
EBAY_CLIENT_SECRET are set. It never buys. It saves no seller details, and only a
scrambled ID for each listing it has already told you about.
"""
import base64
import hashlib
import json
import re
import urllib.parse

from bot import ApiError

TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
SETTINGS = {
    "min_feedback": 98.0,     # seller's positive feedback, percent
    "min_ratings": 100,       # seller's number of ratings
    "history_pages": 12,      # pages of past Fanatics sales to load per game
    "lookups_per_scan": 2,    # eBay sold-price checks, shared with charizard.py
    "alerts_per_scan": 10,
}
CATEGORY = "183454"           # individual trading cards from card games
GRADED = "2750"               # eBay's condition ID for graded cards
WARNING = {"proxy", "custom", "reprint", "replica", "fake", "orica", "lot", "read",
           "damaged", "cracked", "choose", "pick", "bundle", "digital", "empty"}


def login(send, client_id, secret):
    basic = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
    body = urllib.parse.urlencode({"grant_type": "client_credentials",
                                   "scope": "https://api.ebay.com/oauth/api_scope"}).encode()
    out = send(TOKEN_URL, "eBay login", body, {
        "Authorization": f"Basic {basic}",
        "Content-Type": "application/x-www-form-urlencoded"})
    if not isinstance(out, dict) or "access_token" not in out:
        raise ApiError("eBay login failed")
    return out["access_token"]


def grade_of(title):
    """('PSA', '10') from an eBay title, or None if unclear."""
    found = {(g.upper(), f"{float(n):g}") for g, n in re.findall(
        r"\b(PSA|CGC|BGS|SGC)\b[\s:-]*(?:(?:GEM|MINT|MT|PRISTINE|PERFECT|NM)[\s-]*){0,3}"
        r"(10|[1-9](?:\.5)?)(?![\d.])", title, re.I)}
    return found.pop() if len(found) == 1 else None


class EbayScan:
    def __init__(self, watcher, watches, same, search, s=SETTINGS):
        """same(watch, sale_title, listing_title) -> bool; search(query) -> eBay JSON."""
        self.w, self.watches, self.same, self.search, self.s = (
            watcher, watches, same, search, s)
        for k in ("book", "book_page", "ebay_sent", "ebay_worth"):
            watcher.state.setdefault(k, {})

    # ------------------------------------- price book: real past Fanatics sales
    def load_sales(self, watch):
        w, book, name = self.w, self.w.state["book"], watch["name"]
        done = w.state["book_page"].get(name, 1)
        pages = [1] + ([done + 1] if done < self.s["history_pages"] else [])
        query = {k: watch[k] for k in ("q", "min_year", "max_year") if k in watch}
        for page in pages:
            rows = w.call("credits", w.list_api, status="SOLD", min_grade=1, min_price=10,
                          sort="latest_sale_date", per_page=100, page=page, **query)
            for x in rows:
                title = " ".join(str(x.get("title") or "").split())
                grade, sold = grade_of(title), float(
                    (x.get("extras") or {}).get("soldDate") or 0)
                amount = (x.get("current_price") or x.get("asking_price") or {}).get("amount")
                if not (grade and sold and amount and "#" in title
                        and set(watch["need"]) <= w.words(title)):
                    continue
                premium = 1 + w.s["buyer_premium"] * (x.get("marketplace") != "FIXED")
                book[str(x["id"])] = [name, title, *grade, round(amount * premium, 2), sold]
            if page > 1:
                w.state["book_page"][name] = page if len(rows) == 100 else 999

    def prices(self):
        """{(watch, grader, grade): [(sale title, value, number of sales)]}"""
        oldest = self.w.now() - self.w.s["sales_days"] * 86400
        self.w.state["book"] = {k: v for k, v in self.w.state["book"].items() if v[5] > oldest}
        cards = {}
        for name, title, grader, grade, price, sold in self.w.state["book"].values():
            key = (name, self.w.pool(grader, grade), grade, self.w.identity(title))
            cards.setdefault(key, [title, []])[1].append((sold, price))
        out = {}
        for (name, grader, grade, _), (title, sales) in cards.items():
            value = self.w.middle(sales)
            if value:
                out.setdefault((name, grader, grade), []).append(
                    (title, value, len(sales), self.w.lowest(sales)))
        return out

    # ----------------------------------------------------------- eBay listings
    def listings(self, watch):
        top = watch.get("max_price", "")
        words = watch["q"].replace("gundam card game", "gundam")
        out = self.search({
            "q": f"{words} (PSA,CGC,BGS,SGC)", "category_ids": CATEGORY,
            "filter": f"buyingOptions:{{FIXED_PRICE}},conditionIds:{{{GRADED}}},"
                      f"price:[{watch['min_price']}..{top}],priceCurrency:USD,"
                      "itemLocationCountry:US",
            "sort": "newlyListed", "limit": 200})
        for x in (out or {}).get("itemSummaries") or []:
            try:
                title, seller = str(x["title"]), x.get("seller") or {}
                price = float(x["price"]["value"])
                ship = min((float(o["shippingCost"]["value"])
                            for o in x.get("shippingOptions") or [] if o.get("shippingCost")),
                           default=0.0)
                year = re.search(r"\b(19|20)\d\d\b", title)
                if (x["price"]["currency"] != "USD" or not grade_of(title)
                        or not watch["min_price"] < price < watch.get("max_price", 1e9)
                        or float(seller.get("feedbackPercentage") or 0) < self.s["min_feedback"]
                        or int(seller.get("feedbackScore") or 0) < self.s["min_ratings"]
                        or self.w.words(title) & WARNING
                        or (year and int(year[0]) > watch.get("max_year", 9999))):
                    continue
                yield {"id": hashlib.sha256(x["itemId"].encode()).hexdigest()[:16],
                       "title": title, "url": x["itemWebUrl"].split("?")[0],
                       "price": price, "cost": price + ship}
            except (KeyError, TypeError, ValueError):
                continue

    def scan(self):
        w, s, deals = self.w, self.s, []
        for watch in self.watches:
            try:
                self.load_sales(watch)
            except ApiError as e:
                w.log(f"  could not load past sales for {watch['name']}: {e}")
        book, now = self.prices(), w.now()
        sent = w.state["ebay_sent"] = {k: t for k, t in w.state["ebay_sent"].items()
                                       if t > now - 90 * 86400}
        for watch in self.watches:
            rows = matched = 0
            try:
                for x in self.listings(watch):
                    rows += 1
                    grader, grade = grade_of(x["title"])
                    fits = [c for c in book.get((watch["name"], w.pool(grader, grade), grade), [])
                            if self.same(watch, c[0], x["title"])]
                    if not fits:
                        continue
                    matched += 1
                    # If several cards fit, trust only the cheapest.
                    title, value, n, low = min(fits, key=lambda c: c[1])
                    if (x["id"] not in sent and w.good(x["cost"], value)
                            and not w.sold_lately(x["cost"], low)):
                        deals.append({**x, "card": title, "grader": grader, "grade": grade,
                                      "site_grade": grade, "watch": watch["name"],
                                      "value": value, "n": n})
            except ApiError as e:
                w.log(f"  could not search eBay for {watch['name']}: {e}")
                continue
            w.log(f"  eBay {watch['name']}: {rows} checked, {matched} matched to past sales")
        deals.sort(key=lambda d: d["cost"] / d["value"])
        checks, keep = min(s["lookups_per_scan"], w.allowance("calls")), []
        known = w.state["ebay_worth"] = {
            k: v for k, v in w.state["ebay_worth"].items()
            if len(v) > 3 and v[2] > now - w.s["fresh_days" if v[0] else "retry_days"] * 86400}
        for d in deals:
            d["note"] = f"Fanatics about ${d['value']:,.0f} from {d['n']} sales"
            card = w.card_id({**d, "title": d["card"]})
            if card not in known and checks > 0:
                checks -= 1
                try:
                    value, n, low = w.ebay_value({**d, "title": d["card"]})
                    known[card] = [value, n, now, low]
                except ApiError as e:
                    w.log(f"  a price check failed: {e}")
            value, n, _, low = known.get(card) or (None, 0, 0, None)
            if not value or w.sold_lately(d["cost"], low):
                continue  # no real eBay sales to back it up, or one just sold for as little
            d["note"] += f", eBay about ${value:,.0f} from {n} sale{'s' * (n != 1)}"
            d["value"] = min(d["value"], value)
            if (w.good(d["cost"], d["value"]) and len(keep) < s["alerts_per_scan"]
                    and w.survives({**d, "title": d["card"]}, d["cost"], d["value"])):
                keep.append(d)
        w.log(f"eBay: {len(keep)} great buys, from {len(w.state['book'])} past sales on file")
        return keep[:s["alerts_per_scan"]]

    def message(self, deals):
        return "\n\n".join(
            f"### eBay: `{d['card'].replace('`', chr(39))}`\n"
            f"- **Buy It Now:** ${d['cost']:,.2f} with listed shipping, when checked\n"
            f"- **Value:** about ${d['value']:,.0f} ({d['note']})\n"
            f"- **Discount:** {1 - d['cost'] / d['value']:.0%}\n"
            f"- [Open on eBay]({d['url']})\n"
            f"- Check the photos, version and certification number before you buy."
            for d in deals)
