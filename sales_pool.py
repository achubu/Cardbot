"""eBay sold prices from more than one free service, with automatic switching.

Each service is used until its free monthly allowance is spent. Then the next one
takes over, and the first is tried again once its allowance resets: at midnight
UTC on the 1st, which is the evening before in the US.
"""
import datetime
import urllib.parse

from bot import ApiError, QuotaError

COMPS = "https://api.compsapi.com/v1/"
TRAWL = "https://api.trawl.dev/ebay/v1/sold"


def month_edges(now):
    """(start of this month, start of next month) as UTC timestamps."""
    first = datetime.datetime.fromtimestamp(now, datetime.timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0)
    return first.timestamp(), (first + datetime.timedelta(days=32)).replace(day=1).timestamp()


class SalesPool:
    """state is a dict the caller saves. limits is this bot's share per month."""

    def __init__(self, state, keys, limits, send, clock, log=print):
        self.state, self.send, self.now, self.log = state, send, clock, log
        self.limits = limits
        self.keys = {n: keys[n] for n in limits if keys.get(n)}
        for n in self.keys:
            state.setdefault(n, {"used": 0, "month": 0, "out": False})

    def status(self, name):
        s, start = self.state[name], month_edges(self.now())[0]
        if s["month"] != start:  # a new month: the allowance is full again
            if s["month"]:
                self.log(f"  {name}: free lookups have reset for the new month")
            s.update(used=0, month=start, out=False)
        return s

    def left_for(self, name):
        s = self.status(name)
        return 0 if s["out"] else max(0, self.limits[name] - s["used"])

    def left(self):
        return sum(self.left_for(n) for n in self.keys)

    def spent(self, name, why):
        s = self.status(name)
        if not s["out"]:
            s["out"] = True
            back = datetime.datetime.fromtimestamp(month_edges(self.now())[1],
                                                   datetime.timezone.utc)
            others = [n for n in self.keys if self.left_for(n)]
            self.log(f"  {name}: {why}. Resets {back:%d %b %H:%M} UTC. "
                     + (f"Switching to {others[0]}." if others else "No other service is left."))

    def sync(self):
        """Ask CompsAPI how much is really left. This check is free."""
        if "compsapi" in self.keys and not self.status("compsapi")["out"]:
            try:
                u = self.send(COMPS + "usage", "usage", {"X-API-Key": self.keys["compsapi"]})
                if u and u.get("monthly_used", 0) >= (u.get("monthly_quota") or 1e9):
                    self.spent("compsapi", "this month's free lookups are used up")
            except ApiError as e:
                self.log(f"  compsapi: could not check usage: {e}")

    def search(self, q, grader, grade, days=90):
        """Sold items as {item_id, title, price, last_sold}. A blank grader and grade
        means any."""
        problem = "no eBay price service has free lookups left this month"
        for name in self.keys:
            if not self.left_for(name):
                self.spent(name, "this bot's share is used up")
                continue
            s = self.status(name)
            try:
                items, cost = getattr(self, name)(q, grader, grade, days)
            except QuotaError:
                self.spent(name, "this month's free lookups are used up")
                continue
            except ApiError as e:
                s["used"] += 1
                problem = f"{name}: {e}"
                continue  # it may be down, so try the next one
            s["used"] += cost
            return items
        raise ApiError(problem)

    def compsapi(self, q, grader, grade, days):
        out = self.send(COMPS + "comps?" + urllib.parse.urlencode(
            {"q": q, **({"grader": grader, "grade": grade} if grade else {}), "days": days}),
            "eBay sales", {"X-API-Key": self.keys["compsapi"]})
        if not isinstance((out or {}).get("items"), list):
            raise ApiError("unexpected response")
        return out["items"], 1

    def trawl(self, q, grader, grade, days):
        """Trawl wants every word to match, so if nothing comes back, try again
        without the card number. Empty searches are free, and the bots check each
        title themselves."""
        since = datetime.datetime.fromtimestamp(self.now() - days * 86400, datetime.timezone.utc)
        plain = " ".join(w for w in q.split() if not any(c.isdigit() for c in w))
        cost = 0
        for words in [q] + ([plain] if plain != q and len(plain.split()) >= 2 else []):
            out = self.send(TRAWL + "?" + urllib.parse.urlencode(
                {"query": words, **({"grader": grader, "grade": grade} if grade else {}),
                 "site": "EBAY_US",
                 "date_from": f"{since:%Y-%m-%d}", "max_pages": 1}),
                "eBay sales", {"x-api-key": self.keys["trawl"]})
            if out is None:
                continue  # nothing found
            if not isinstance(out.get("results"), list):
                raise ApiError("unexpected response")
            cost += int(out.get("credits_charged") or 0)
            if out["results"]:
                return [{"item_id": x.get("item_id"), "title": x.get("title"),
                         "price": x.get("sale_price"), "last_sold": x.get("date_sold")}
                        for x in out["results"]], cost
        return [], cost
