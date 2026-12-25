#!/usr/bin/env python3
"""Paper-trading bot for the Collector Crypt marketplace.

It reads live listings, and real sales from the public Solana ledger, then
records what it WOULD buy and sell.
It has no wallet, no keys and no code that can place an order.

  python3 bot.py check     test the connection
  python3 bot.py once      run one scan
  python3 bot.py run       scan repeatedly until you press Ctrl+C
  python3 bot.py report    show results
  python3 bot.py export    write site/data.json for the dashboard

Change settings in config.json, not here.

Needs Python 3.9 or later, nothing else.
API reference: https://docs.collectorcrypt.com/marketplace/api
"""
import argparse
import json
import os
import re
import sqlite3
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# ------------------------------------------------------------------ settings
CONFIG = {
    "bankroll": 500.0,          # pretend starting money, in USDC
    "max_per_card": 50.0,       # most to pay for one card
    "max_spend_per_day": 150.0,
    "max_loss": 100.0,          # stop buying once down this much
    "min_price": 10.0,          # ignore cheaper listings
    "scan_max_price": 300.0,    # ignore dearer listings
    "seller_fee": 0.02,         # confirm the current fee before trusting results
    "min_margin": 0.12,         # required profit after fees, as share of cost
    "undercut": 0.03,           # price this far below estimated value
    "ask_haircut": 0.10,        # asking prices run high, so discount them
    "min_sales": 3,             # sales needed to value a card from sales
    "min_asks": 3,              # other listings needed to value it from asks
    "sales_window_days": 60,
    "drop_every_days": 7,       # cut an unsold card's price this often
    "drop_pct": 0.05,
    "price_floor": 0.80,        # never ask less than this share of cost
    "sales_per_run": 400,       # ledger entries to read per scan
    "scan_minutes": 30,
    "request_gap": 1.0,         # seconds between requests
}
BASE = "https://api.collectorcrypt.com"
DAY = 86400

# Every Collector Crypt sale pays its fee into this public USDC account, so the
# account's history is a list of sales (plus a few withdrawals, which we skip).
LEDGER = "https://api.mainnet-beta.solana.com"
FEE_ACCOUNT = "8YgmKPVmnnf4emLHVTbbyJKDXBLHWnf6NoajF6ELQRZK"
PROGRAM = "CcmRKTuZCGJBWQwMHvDYApBRvSZNHqGJXkznqpDTSQUr"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

SCHEMA = """
DROP TABLE IF EXISTS listings;
DROP TABLE IF EXISTS sales;
CREATE TABLE IF NOT EXISTS cards(mint TEXT PRIMARY KEY, key TEXT);
CREATE TABLE IF NOT EXISTS ledger(sig TEXT PRIMARY KEY, ts REAL, done INTEGER);
CREATE TABLE IF NOT EXISTS trades(
  sig TEXT PRIMARY KEY, mint TEXT, key TEXT, price REAL, ts REAL,
  used INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS trades_key ON trades(key, ts);
CREATE TABLE IF NOT EXISTS positions(
  id INTEGER PRIMARY KEY, mint TEXT, key TEXT, name TEXT, basis TEXT,
  cost REAL, bought REAL, ask REAL, ask_ts REAL, sold REAL, proceeds REAL);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
"""


class ApiError(Exception):
    pass


def load_config(path):
    cfg = dict(CONFIG)
    if os.path.exists(path):
        try:
            with open(path) as f:
                changes = json.load(f)
        except ValueError as e:
            raise ApiError(f"config.json is not valid: {e}")
        for k, v in changes.items():
            if k not in cfg:
                raise ApiError(f"Unknown setting in config.json: {k}")
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
                raise ApiError(f"Setting {k} must be a number, 0 or more")
            cfg[k] = v
    return cfg


class Api:
    def __init__(self, base, gap, ledger=LEDGER):
        self.base, self.gap, self.last = base.rstrip("/"), gap, 0.0
        self.ledger = ledger

    def get(self, path, params=None):
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        return self.send(url, path)

    def rpc(self, method, params):
        """One call to the public Solana ledger."""
        body = json.dumps({"jsonrpc": "2.0", "id": 1,
                           "method": method, "params": params}).encode()
        out = self.send(self.ledger, method, body)
        if not isinstance(out, dict) or "result" not in out:
            raise ApiError(f"{method}: {str((out or {}).get('error'))[:200]}")
        return out["result"]

    def send(self, url, path, body=None):
        req = urllib.request.Request(url, data=body, headers={
            "User-Agent": "cc-paper-bot/1.0", "Accept": "application/json",
            "Content-Type": "application/json"})
        for attempt in range(5):
            time.sleep(max(0.0, self.last + self.gap - time.time()))
            self.last = time.time()
            wait = min(60, 2 ** attempt)
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "replace")
                if e.code == 404:
                    return None
                if e.code != 429 and e.code < 500:
                    raise ApiError(f"HTTP {e.code} from {path}: {body[:200]}")
                if e.code == 429:
                    try:
                        wait = min(300, float(json.loads(body)["retryAfter"]))
                    except (ValueError, KeyError, TypeError):
                        wait = 5 * (attempt + 1)
                error = f"HTTP {e.code}"
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
                error = str(e)
            if attempt < 4:
                time.sleep(wait)
        raise ApiError(f"{path} kept failing: {error}")

    def listings(self, cfg):
        """Every listing in the price range. Raises if the walk is incomplete."""
        params = {"step": 200, "orderBy": "listedDateDesc",
                  "listPriceMin": cfg["min_price"],
                  "listPriceMax": cfg["scan_max_price"]}
        rows, seen = [], set()
        while True:
            page = self.get("/marketplace", params)
            if not isinstance(page, dict) or "filterNFtCard" not in page:
                raise ApiError("Unexpected response: the API may have changed")
            rows += page["filterNFtCard"]
            cursor = page.get("nextCursor")
            if not cursor:
                return rows
            if cursor in seen:
                raise ApiError("Pagination is looping")
            seen.add(cursor)
            params["cursor"] = cursor

    def card(self, mint):
        return self.get(f"/cards/publicNft/{urllib.parse.quote(mint)}")

    def market(self, mint):
        return self.get(f"/cards/publicNft/{urllib.parse.quote(mint)}/market")


def usdc_price(listing):
    """Price of an active USDC listing, else None."""
    if not isinstance(listing, dict):
        return None
    if str(listing.get("currency") or "").upper() != "USDC":
        return None
    try:
        price = float(listing["price"])
    except (KeyError, TypeError, ValueError):
        return None
    return price if price > 0 else None


def read_sale(tx):
    """(price, possible card addresses) for one marketplace sale, else None."""
    meta = tx.get("meta") or {}
    names = [l.split("Instruction: ")[1] for l in meta.get("logMessages") or []
             if "Instruction: " in l]
    sales = [n for n in names
             if re.match(r"(Buy|AcceptOfferFor)[A-Z]", n) and "Swap" not in n]
    calls = list(tx["transaction"]["message"]["instructions"])
    for inner in meta.get("innerInstructions") or []:
        calls += inner["instructions"]
    calls = [c for c in calls if c.get("programId") == PROGRAM]
    if len(sales) != 1 or len(calls) != 1:
        return None  # not a sale, or several at once and the prices are mixed
    change, tokens = {}, []
    for sign, side in ((-1, "preTokenBalances"), (1, "postTokenBalances")):
        for b in meta.get(side) or []:
            if b["mint"] == USDC:
                owner = b.get("owner")
                change[owner] = (change.get(owner, 0)
                                 + sign * int(b["uiTokenAmount"]["amount"]))
            elif b["mint"] not in tokens:
                tokens.append(b["mint"])
    paid = -min(change.values(), default=0) / 1e6
    if paid <= 0:
        return None
    # The card is a token, or one of the first accounts the sale refers to.
    return paid, tokens + [a for a in calls[0].get("accounts", [])[5:8]
                           if a not in tokens and a != USDC]


def card_key(row):
    """Same name, year, grader and grade. Ungraded cards are skipped,
    because condition varies too much to compare them."""
    name = re.sub(r"[^a-z0-9#/]+", " ", str(row.get("itemName") or "").lower()).strip()
    grade = str(row.get("grade") or "").lower().strip()
    grader = str(row.get("gradingCompany") or "").lower().strip()
    if not (name and grade and grader):
        return None
    return "|".join([name, str(row.get("year") or ""), grader, grade])


class Bot:
    def __init__(self, db, api, cfg, clock=time.time, log=print):
        self.db, self.api, self.cfg, self.now, self.log = db, api, cfg, clock, log
        db.executescript(SCHEMA)

    def q(self, sql, *args):
        return self.db.execute(sql, args).fetchall()

    def totals(self):
        fee = self.cfg["seller_fee"]
        spent = self.q("SELECT COALESCE(SUM(cost),0) FROM positions")[0][0]
        got = self.q("SELECT COALESCE(SUM(proceeds),0) FROM positions")[0][0]
        held_cost, held_ask = self.q(
            "SELECT COALESCE(SUM(cost),0), COALESCE(SUM(ask),0) "
            "FROM positions WHERE sold IS NULL")[0]
        return {"cash": self.cfg["bankroll"] - spent + got,
                "realized": got - (spent - held_cost),
                "paper": held_ask * (1 - fee) - held_cost}

    # ------------------------------------------------------------- one cycle
    def cycle(self):
        rows = self.api.listings(self.cfg)
        live = {}
        for row in rows:
            mint, key = row.get("nftAddress"), card_key(row)
            price = usdc_price(row.get("listing"))
            if not (mint and key and price):
                continue
            live[mint] = (key, row["itemName"], price)
            self.db.execute("INSERT OR REPLACE INTO cards VALUES(?,?)", (mint, key))
        self.db.commit()
        sales = 0
        try:
            self.find_sales()
            sales = self.load_sales()
        except ApiError as e:
            self.log(f"  sales lookup stopped early, will resume next scan: {e}")
        sold = self.paper_sell()
        self.reprice()
        bought = self.paper_buy(live)
        for k, v in (("last_scan", self.now()), ("listings", len(live))):
            self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, str(v)))
        self.db.commit()
        t = self.totals()
        self.log(f"{time.strftime('%Y-%m-%d %H:%M')}  {len(live)} graded listings, "
                 f"{sales} real sales loaded, bought {bought}, sold {sold}, "
                 f"cash ${t['cash']:.2f}, realized ${t['realized']:+.2f}")

    def find_sales(self):
        """Queue every new entry in the fee account's history."""
        oldest = self.now() - self.cfg["sales_window_days"] * DAY
        found, before = [], None
        while True:
            opts = {"limit": 1000}
            if before:
                opts["before"] = before
            page = self.api.rpc("getSignaturesForAddress", [FEE_ACCOUNT, opts])
            known = False
            for e in page:
                if ((e.get("blockTime") or 0) < oldest or
                        self.q("SELECT 1 FROM ledger WHERE sig=?", e["signature"])):
                    known = True
                    break
                found.append((e["signature"], e["blockTime"], 1 if e.get("err") else 0))
            if known or len(page) < 1000:
                break
            before = page[-1]["signature"]
        # Saved only once the walk is complete, so a failure leaves no gap.
        self.db.executemany("INSERT OR IGNORE INTO ledger VALUES(?,?,?)", found)
        self.db.commit()

    def load_sales(self):
        """Read queued entries, newest first. Returns how many were sales."""
        count = 0
        for sig, ts in self.q("SELECT sig,ts FROM ledger WHERE done=0 "
                              "ORDER BY ts DESC LIMIT ?", int(self.cfg["sales_per_run"])):
            tx = self.api.rpc("getTransaction", [sig, {
                "encoding": "jsonParsed", "commitment": "confirmed",
                "maxSupportedTransactionVersion": 1}])
            sale = read_sale(tx) if tx else None
            if sale:
                mint, key = self.identify(sale[1])
                if key:
                    self.db.execute(
                        "INSERT OR IGNORE INTO trades(sig,mint,key,price,ts) "
                        "VALUES(?,?,?,?,?)", (sig, mint, key, sale[0], ts))
                    count += 1
            self.db.execute("UPDATE ledger SET done=1 WHERE sig=?", (sig,))
            self.db.commit()
        return count

    def identify(self, mints):
        for mint in mints:
            hit = self.q("SELECT key FROM cards WHERE mint=?", mint)
            if hit:
                return mint, hit[0][0]
        for mint in mints:
            row = self.api.card(mint)
            if row and row.get("itemName"):
                key = card_key(row)
                self.db.execute("INSERT OR REPLACE INTO cards VALUES(?,?)", (mint, key))
                return mint, key
        return None, None

    def paper_sell(self):
        """We only count a sale when a matching card really sold, after we
        'bought', at our asking price or more. Each real sale is used once."""
        count = 0
        for pid, key, mint, ask, since in self.q(
                "SELECT id,key,mint,ask,ask_ts FROM positions "
                "WHERE sold IS NULL ORDER BY ask"):
            hit = self.q("SELECT sig FROM trades WHERE key=? AND mint<>? AND used=0 "
                         "AND price>=? AND ts>? ORDER BY ts LIMIT 1",
                         key, mint, ask, since)
            if hit:
                self.db.execute("UPDATE trades SET used=1 WHERE sig=?", hit[0])
                self.db.execute("UPDATE positions SET sold=?,proceeds=? WHERE id=?",
                                (self.now(), ask * (1 - self.cfg["seller_fee"]), pid))
                count += 1
        return count

    def reprice(self):
        c = self.cfg
        for pid, cost, ask in self.q(
                "SELECT id,cost,ask FROM positions WHERE sold IS NULL AND ask_ts<=?",
                self.now() - c["drop_every_days"] * DAY):
            new = min(ask, max(ask * (1 - c["drop_pct"]), cost * c["price_floor"]))
            self.db.execute("UPDATE positions SET ask=?,ask_ts=? WHERE id=?",
                            (round(new, 2), self.now(), pid))

    def value(self, key, mint, asks):
        """Estimated value and what it rests on, or (None, None)."""
        c = self.cfg
        others = sorted(p for m, p in asks.get(key, []) if m != mint)
        sales = [r[0] for r in self.q(
            "SELECT price FROM trades WHERE key=? AND mint<>? AND ts>?",
            key, mint, self.now() - c["sales_window_days"] * DAY)]
        if len(sales) >= c["min_sales"]:
            value = statistics.median(sales)
            return (min([value] + others[:1]), "sales")
        if len(others) >= c["min_asks"]:
            value = others[0] * (1 - c["ask_haircut"])
            return (min([value] + sales), "asks")  # never above a real sale
        return (None, None)

    def paper_buy(self, live):
        c = self.cfg
        asks = {}
        for mint, (key, _, price) in live.items():
            asks.setdefault(key, []).append((mint, price))
        t = self.totals()
        if t["realized"] + min(0.0, t["paper"]) <= -c["max_loss"]:
            self.log("  loss limit reached: not buying")
            return 0
        cash = t["cash"]
        today = self.q("SELECT COALESCE(SUM(cost),0) FROM positions WHERE bought>?",
                       self.now() - DAY)[0][0]
        owned = {r[0] for r in self.q("SELECT mint FROM positions")}
        held = {r[0] for r in self.q("SELECT key FROM positions WHERE sold IS NULL")}
        deals = []
        for mint, (key, name, price) in live.items():
            if mint in owned or key in held or price > c["max_per_card"]:
                continue
            value, basis = self.value(key, mint, asks)
            if value is None:
                continue
            ask = round(value * (1 - c["undercut"]), 2)
            margin = (ask * (1 - c["seller_fee"]) - price) / price
            if margin >= c["min_margin"]:
                deals.append((margin, mint, key, name, price, ask, basis))
        count = 0
        for margin, mint, key, name, price, ask, basis in sorted(deals, reverse=True):
            if key in held or price > cash or today + price > c["max_spend_per_day"]:
                continue
            try:
                m = self.api.market(mint)  # is it still there at that price?
            except ApiError as e:
                self.log(f"  could not confirm a listing: {e}")
                break
            if not m or usdc_price(m.get("listing")) != price:
                continue
            self.db.execute(
                "INSERT INTO positions(mint,key,name,basis,cost,bought,ask,ask_ts) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (mint, key, name, basis, price, self.now(), ask, self.now()))
            self.db.commit()
            held.add(key)
            cash, today, count = cash - price, today + price, count + 1
            self.log(f"  PAPER BUY ${price:.2f}, relist ${ask:.2f} "
                     f"({margin:.0%} margin, from {basis}): {name}")
        return count

    def export(self, path):
        meta = dict(self.q("SELECT k,v FROM meta"))
        cards = [dict(zip(("name", "basis", "cost", "bought", "ask", "sold",
                           "proceeds"), row)) for row in self.q(
            "SELECT name,basis,cost,bought,ask,sold,proceeds FROM positions "
            "ORDER BY COALESCE(sold,bought) DESC")]
        data = {"last_scan": float(meta.get("last_scan", 0)),
                "listings": int(meta.get("listings", 0)),
                "sales_seen": self.q("SELECT COUNT(*) FROM trades")[0][0],
                "sales_left": self.q("SELECT COUNT(*) FROM ledger WHERE done=0")[0][0],
                "bankroll": self.cfg["bankroll"], "cards": cards, **self.totals()}
        with open(path, "w") as f:
            json.dump(data, f)

    # ---------------------------------------------------------------- report
    def report(self):
        t = self.totals()
        print(f"Cash              ${t['cash']:.2f} of ${self.cfg['bankroll']:.2f}")
        print(f"Profit on sales   ${t['realized']:+.2f}")
        print(f"Unsold, if sold at the asking price  ${t['paper']:+.2f}")
        print(f"Real sales seen   {self.q('SELECT COUNT(*) FROM trades')[0][0]}")
        for basis in ("sales", "asks"):
            n, sold, profit, days = self.q(
                "SELECT COUNT(*), COUNT(sold), COALESCE(SUM(proceeds-cost),0),"
                "AVG(sold-bought) FROM positions WHERE basis=?", basis)[0]
            print(f"\nValued from {basis}: bought {n}, sold {sold}, profit ${profit:+.2f}"
                  + (f", average {days / DAY:.1f} days to sell" if sold else ""))
        held = self.q("SELECT name,cost,ask,bought FROM positions "
                      "WHERE sold IS NULL ORDER BY bought")
        if held:
            print("\nUnsold cards")
        for name, cost, ask, bought in held:
            print(f"  cost ${cost:.2f}  ask ${ask:.2f}  "
                  f"{(self.now() - bought) / DAY:.0f} days  {name}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["check", "once", "run", "report", "export"])
    ap.add_argument("--db", default="cc_paper.db", help="results file")
    args = ap.parse_args()
    cfg = load_config("config.json")
    api = Api(BASE, cfg["request_gap"])
    if args.command == "check":
        page = api.get("/marketplace", {"step": 5})
        rows = (page or {}).get("filterNFtCard")
        if rows is None:
            raise ApiError("Unexpected response: the API may have changed")
        for r in rows:
            print(f"{usdc_price(r.get('listing'))}  {r.get('gradingCompany')} "
                  f"{r.get('grade')}  {r.get('itemName')}")
        print("Connection works." if rows else "Connected, but no listings came back.")
        return
    bot = Bot(sqlite3.connect(args.db), api, cfg)
    if args.command == "report":
        return bot.report()
    if args.command == "export":
        return bot.export("site/data.json")
    while True:
        try:
            bot.cycle()
        except ApiError as e:
            print(f"Scan failed: {e}")
            if args.command == "once":
                sys.exit(1)
        if args.command == "once":
            return
        time.sleep(cfg["scan_minutes"] * 60)


if __name__ == "__main__":
    try:
        main()
    except ApiError as e:
        sys.exit(f"Error: {e}")
    except KeyboardInterrupt:
        print("\nStopped. Your results are saved.")
