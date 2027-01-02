"""Watches for good prices on the specific graded cards in watch_cards.json.

charizard.py runs this in its twice-daily scan. eBay Buy It Now is searched for
every card each time. Fanatics listings and past sales are refreshed for a few
cards per scan, in turn, to stay inside the free plans.
"""
import datetime
import hashlib
import json
import os
import re
import statistics

from bot import ApiError
import ebay
from watch_rules import same

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = {
    "fanatics_per_scan": 4,   # cards refreshed on Fanatics each scan (2 lookups each)
    "ebay_per_scan": 1,       # cards whose eBay sales are refreshed each scan
    "ebay_with_trawl": 3,     # the same, once Trawl's larger free plan is set up
    "near_per_scan": 1,       # cards with few sales checked for nearby grades each scan
    "min_sales": 3,
    "sales_days": 365,
}
# Listings from the owner's own shop are not deals. Stored scrambled.
OWN_SHOP = "6750e6e222cdc3b8"


def shop(name):
    return hashlib.sha256(str(name).lower().encode()).hexdigest()[:16]


def typical(sales, now, days=365, least=3):
    """(typical price, number of sales) from [time, price, source] rows."""
    rows = sorted((r for r in sales if r[0] > now - days * 86400), reverse=True)
    if len(rows) < least:
        return None, len(rows)
    prices = [r[1] for r in rows]
    return round(min(statistics.median(prices), statistics.median(prices[:5])), 2), len(rows)


class WatchList:
    def __init__(self, watcher, search=None, s=SETTINGS, cards=None, seed=None):
        self.w, self.search, self.s, st = watcher, search, s, watcher.state
        self.cards = cards if cards is not None else json.load(
            open(os.path.join(HERE, "watch_cards.json")))
        if "watch_sales" not in st:
            st["watch_sales"] = seed if seed is not None else json.load(
                open(os.path.join(HERE, "watch_sales.json")))
        st.setdefault("watch_turn", {})
        st.setdefault("near_sales", {})  # same card, up to one grade higher or lower
        self.recheck()
        # When a card's rules were wrong, raise its "redo" to drop what they let in.
        done, self.redone = st.setdefault("watch_redo", {}), []
        for c in self.cards:
            if c.get("redo", 0) > done.get(c["id"], 0):
                done[c["id"]] = c["redo"]
                self.redone.append(c)
                for kept in ("watch_sales", "near_sales"):
                    st[kept].pop(c["id"], None)

    def recheck(self):
        """Put every stored sale that has a title through today's rules again."""
        st, out = self.w.state, 0
        with open(os.path.join(HERE, "sale_titles.json")) as f:
            titles = json.load(f)   # sales found before titles were kept
        for c in self.cards:
            for kind in ("watch_sales", "near_sales"):
                rows, at = st[kind].get(c["id"], {}), 3 if kind == "watch_sales" else 4
                for k, x in rows.items():
                    if len(x) == at and k in titles:
                        x.append(titles[k])
                for k in [k for k, x in rows.items() if len(x) > at and not same(c, x[at])]:
                    del rows[k]
                    out += 1
        if out:
            self.w.log(f"Watch list: {out} past sales dropped, they are other versions")

    def right_grade(self, card, title):
        pristine = "pristine" in str(title).lower()
        return (ebay.grade_of(title) == (card["grader"], card["grade"])
                and (card["grader"] != "CGC" or card["grade"] != "10"
                     or pristine == card["pristine"]))

    def turn(self, kind, count, cards):
        """The cards that have waited longest for this kind of refresh."""
        seen = self.w.state["watch_turn"].setdefault(kind, {})
        return sorted(cards, key=lambda c: seen.get(c["id"], 0))[:count], seen

    def add_sale(self, card, key, when, price, source, title=""):
        self.w.state["watch_sales"].setdefault(card["id"], {})[key] = [
            int(when), round(price, 2), source, str(title)[:140]]

    def fanatics(self, card):
        """Refresh past sales, and return live Buy Now copies."""
        w, live = self.w, []
        top = str(-(-float(card["grade"]) // 1))[:-2]  # Fanatics rounds grades up
        low = card["grade"] if card["grade"].endswith(".5") else top
        ask = dict(q=card["q"], grading_service=card["grader"], min_grade=low,
                   max_grade=top, per_page=100, page=1)
        for x in w.call("credits", w.list_api, status="SOLD", sort="latest_sale_date", **ask):
            title, sold = str(x.get("title") or ""), (x.get("extras") or {}).get("soldDate")
            price = w.money(x.get("current_price")) or w.money(x.get("asking_price"))
            if price and sold and same(card, title) and self.right_grade(card, title):
                fee = 1 if x.get("marketplace") == "FIXED" else 1 + w.s["buyer_premium"]
                self.add_sale(card, f"F{x['id']}", sold, price * fee, "Fanatics", title)
        for x in w.call("credits", w.list_api, status="LIVE", marketplace="FIXED",
                        sort="lowest_price", **ask):
            title = str(x.get("title") or "")
            price = w.money(x.get("asking_price")) or w.money(x.get("current_price"))
            if price and same(card, title) and self.right_grade(card, title):
                live.append({"id": f"F{x['id']}", "cost": price, "url": x["url"],
                             "site": "Fanatics Collect"})
        return live

    def ebay_sales(self, card):
        for x in self.w.call("calls", self.w.sales_api, q=card["q"], grader=card["grader"],
                             grade=card["grade"], days=90):
            title, price = str(x.get("title") or ""), self.w.money(x.get("price"))
            if price and x.get("last_sold") and same(card, title) and self.right_grade(card, title):
                when = datetime.datetime.fromisoformat(
                    str(x["last_sold"]).replace("Z", "+00:00")).replace(
                    tzinfo=datetime.timezone.utc).timestamp()
                self.add_sale(card, f"E{x.get('item_id')}", when, price, "eBay", title)

    def thin(self):
        """Graded cards with too few sales of their own to judge a price."""
        st, s = self.w.state["watch_sales"], self.s
        return [c for c in self.cards if re.fullmatch(r"[\d.]+", c["grade"]) and typical(
            st.get(c["id"], {}).values(), self.w.now(), s["sales_days"], s["min_sales"])[0] is None]

    def sort_sale(self, card, key, title, when, price, source):
        """File a sale under the card's own grade or under nearby grades."""
        got = ebay.grade_of(title)
        if not (price and when and got and same(card, title)):
            return
        if self.right_grade(card, title):
            self.add_sale(card, key, when, price, source, title)
        elif abs(float(got[1]) - float(card["grade"])) <= 1:
            label = " ".join(got) + (" Pristine" if "pristine" in title.lower() else "")
            self.w.state["near_sales"].setdefault(card["id"], {})[key] = [
                int(when), round(price, 2), source, label, str(title)[:140]]

    def near_fanatics(self, card):
        w, g = self.w, float(card["grade"])
        for x in w.call("credits", w.list_api, status="SOLD", sort="latest_sale_date",
                        q=card["q"], min_grade=int(max(1, g - 1)),
                        max_grade=int(min(10, -(-(g + 1) // 1))), per_page=100, page=1):
            fee = 1 if x.get("marketplace") == "FIXED" else 1 + w.s["buyer_premium"]
            price = w.money(x.get("current_price")) or w.money(x.get("asking_price"))
            self.sort_sale(card, f"F{x['id']}", str(x.get("title") or ""),
                           (x.get("extras") or {}).get("soldDate"), price and price * fee,
                           "Fanatics")

    def near_ebay(self, card):
        w = self.w
        for x in w.call("calls", w.sales_api, q=card["q"], grader="", grade="", days=365):
            if x.get("last_sold"):
                when = datetime.datetime.fromisoformat(
                    str(x["last_sold"]).replace("Z", "+00:00")).replace(
                    tzinfo=datetime.timezone.utc).timestamp()
                self.sort_sale(card, f"E{x.get('item_id')}", str(x.get("title") or ""), when,
                               w.money(x.get("price")), "eBay")

    def nearby(self, count=None):
        """Look for sales of nearby grades for cards that rarely sell."""
        cards, seen = self.turn("near", count, self.redone or self.thin())
        looks = [self.near_fanatics] + ([self.near_ebay] if self.w.left("calls") else [])
        for look in looks:
            for card in cards:
                try:
                    look(card)
                    seen[card["id"]] = self.w.now()
                except ApiError as e:
                    self.w.log(f"  nearby grades: {card['name']}: {e}")
                    break
        if len(looks) == 2:   # found again with a title, or gone
            for card in cards:
                near = self.w.state["near_sales"].get(card["id"], {})
                if seen.get(card["id"]) and any(len(x) > 4 for x in near.values()):
                    for k in [k for k, x in near.items() if len(x) < 5]:
                        del near[k]
        self.w.log(f"Nearby grades: {len(cards)} cards checked, "
                   f"{sum(map(bool, self.w.state['near_sales'].values()))} have some")

    def ebay_live(self, card):
        out = self.search({"q": f"{card['q']} {card['grader']}",
                           "filter": "buyingOptions:{FIXED_PRICE},itemLocationCountry:US",
                           "sort": "newlyListed", "limit": 100}) or {}
        for x in out.get("itemSummaries") or []:
            try:
                title, seller = str(x["title"]), x.get("seller") or {}
                cost = float(x["price"]["value"]) + min(
                    (float(o["shippingCost"]["value"]) for o in x.get("shippingOptions") or []
                     if o.get("shippingCost")), default=0.0)
                if (x["price"]["currency"] == "USD" and same(card, title)
                        and self.right_grade(card, title)
                        and shop(seller.get("username")) != OWN_SHOP
                        and float(seller.get("feedbackPercentage") or 0)
                        >= ebay.SETTINGS["min_feedback"]
                        and int(seller.get("feedbackScore") or 0)
                        >= ebay.SETTINGS["min_ratings"]):
                    yield {"id": shop(x["itemId"]), "cost": cost, "site": "eBay",
                           "url": x["itemWebUrl"].split("?")[0]}
            except (KeyError, TypeError, ValueError):
                continue

    def ebay_turns(self):
        pool = self.w.services
        return self.s["ebay_with_trawl" if pool and "trawl" in pool.keys else "ebay_per_scan"]

    def scan(self):
        w, s, live, now = self.w, self.s, {}, self.w.now()
        graded = [c for c in self.cards if re.fullmatch(r"[\d.]+", c["grade"])]
        for kind, count, look in (("fanatics", s["fanatics_per_scan"], self.fanatics),
                                  ("ebay", self.ebay_turns() if w.left("calls") else 0,
                                   self.ebay_sales)):
            cards, seen = self.turn(kind, count, graded)
            for card in cards:
                try:
                    live.setdefault(card["id"], []).extend(look(card) or [])
                    seen[card["id"]] = now
                except ApiError as e:
                    w.log(f"  watch list: {card['name']}: {e}")
                    break
        self.nearby(s["near_per_scan"])
        checked = failed = 0
        for card in graded if self.search else []:
            try:
                live.setdefault(card["id"], []).extend(self.ebay_live(card))
                checked += 1
            except ApiError as e:
                failed += 1
                if failed == 3:
                    w.log(f"  watch list: eBay search stopped: {e}")
                    break
        sent, deals, valued = w.state.setdefault("watch_sent", {}), [], 0
        for card in graded:
            value, n = typical(w.state["watch_sales"].get(card["id"], {}).values(), now,
                               s["sales_days"], s["min_sales"])
            valued += bool(value)
            for x in live.get(card["id"], []):
                if value and w.good(x["cost"], value) and x["id"] not in sent:
                    deals.append({**x, "card": card, "value": value, "n": n})
        deals.sort(key=lambda d: d["cost"] / d["value"])
        found = sum(map(len, live.values()))
        w.log(f"Watch list: {checked} cards searched on eBay, {found} matching copies for sale, "
              f"{valued} cards with enough sales to judge, {len(deals)} great buys")
        return deals[:10]

    def message(self, deals):
        return "\n\n".join(
            f"### Watch list: `{d['card']['name']} {d['card']['grader']} {d['card']['grade']}`\n"
            f"- **Set:** {d['card']['set']}{', ' + d['card']['version'] if d['card']['version'] else ''}\n"
            f"- **Price:** ${d['cost']:,.2f} on {d['site']}, when checked\n"
            f"- **Value:** about ${d['value']:,.0f} from {d['n']} sales in the past year\n"
            f"- **Discount:** {1 - d['cost'] / d['value']:.0%}\n"
            f"- [Open the listing]({d['url']})\n"
            f"- Check the photos, version and certification number before you buy."
            for d in deals)
