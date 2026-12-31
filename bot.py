#!/usr/bin/env python3
"""Paper-trading bot for the Collector Crypt marketplace.

It reads live listings, and real sales from the public Solana ledger, then
records what it WOULD buy and sell.
It has no wallet, no keys and no code that can place an order.

  python3 bot.py check     test the connection
  python3 bot.py once      run one scan
  python3 bot.py run       scan repeatedly until you press Ctrl+C
  python3 bot.py report    show results
  python3 bot.py alerts    post new buys and sales to GitHub, which emails them
  python3 bot.py export    write site/data.json for the dashboard

Change settings in config.json, not here.

Needs Python 3.9 or later, nothing else.
API reference: https://docs.collectorcrypt.com/marketplace/api
"""
import argparse
import csv
import datetime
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
import zoneinfo

# ------------------------------------------------------------------ settings
CONFIG = {
    "min_price": 10.0,          # ignore cheaper listings
    "scan_max_price": 300.0,    # ignore dearer listings
    "seller_fee": 0.02,         # taken by the marketplace from each sale
    "sales_window_days": 30,    # how far back to count sales
    "sales_per_run": 600,       # ledger entries to read per scan
    "ebay_days": 30,            # eBay sales must be this recent
    "min_ebay_sales": 3,        # matching eBay sales needed before any buy
    "ebay_cache_hours": 48,     # reuse an eBay lookup for this long
    "ebay_per_month": 95,       # the free CompsAPI plan allows 100
    "sales_minutes": 15,        # stop reading then, and carry on next scan
    "scan_minutes": 60,
    "request_gap": 0.4,         # seconds between requests to one site
}
# Two separate tests, each with its own pretend money. Both buy only liquid
# cards: enough recent sales of the exact card and grade, of several copies.
STRATEGIES = {
    "low": {
        "bankroll": 500.0,
        "max_per_card": 50.0,       # most to pay for one card
        "max_spend_per_day": 100.0,
        "max_loss": 50.0,           # stop buying once down this much
        "min_sales": 6,             # sales needed inside the window
        "min_copies": 3,            # different copies among those sales
        "max_days_since_sale": 7,
        "min_spread": 0.0,          # how much sale prices vary (middle half,
        "max_spread": 0.20,         #   as a share of the median)
        "target_pct": 50,           # aim for this percentile of sale prices
        "min_margin": 0.08,         # required profit after fees, share of cost
        "undercut": 0.03,           # price this far below the target
        "drop_every_days": 5,       # cut an unsold card's price this often
        "drop_pct": 0.05,
        "price_floor": 0.85,        # never ask less than this share of cost
    },
    "high": {
        "bankroll": 500.0,
        "max_per_card": 150.0,
        "max_spend_per_day": 300.0,
        "max_loss": 200.0,
        "min_sales": 5,
        "min_copies": 3,
        "max_days_since_sale": 7,
        "min_spread": 0.20,
        "max_spread": 1.5,
        "target_pct": 75,
        "min_margin": 0.20,
        "undercut": 0.0,
        "drop_every_days": 10,
        "drop_pct": 0.08,
        "price_floor": 0.50,
    },
}
BASE = "https://api.collectorcrypt.com"
DAY = 86400
TAX_ZONE = zoneinfo.ZoneInfo("America/New_York")

# Every Collector Crypt sale pays its fee into this public USDC account, so the
# account's history is a list of sales (plus a few withdrawals, which we skip).
LEDGER = "https://api.mainnet-beta.solana.com"
FEE_ACCOUNT = "8YgmKPVmnnf4emLHVTbbyJKDXBLHWnf6NoajF6ELQRZK"
EBAY = "https://api.compsapi.com/v1/comps"  # sold eBay listings; needs a free key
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
CREATE TABLE IF NOT EXISTS lots(
  id INTEGER PRIMARY KEY, strategy TEXT, mint TEXT, key TEXT, name TEXT,
  cost REAL, bought REAL, ask REAL, ask_ts REAL,
  sold REAL, gross REAL, fee REAL, matched_sale TEXT);
DROP TABLE IF EXISTS positions;
CREATE TABLE IF NOT EXISTS variants(mint TEXT PRIMARY KEY, variant TEXT);
CREATE TABLE IF NOT EXISTS ebay(
  id TEXT PRIMARY KEY, ts REAL, n INTEGER, median REAL, targets TEXT);
CREATE TABLE IF NOT EXISTS ebay_calls(ts REAL);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
"""


class ApiError(Exception):
    pass


class QuotaError(ApiError):
    """A monthly allowance is spent, so trying again now is pointless."""


def load_config(path):
    cfg = {**CONFIG, "strategies": {k: dict(v) for k, v in STRATEGIES.items()}}
    if not os.path.exists(path):
        return cfg
    try:
        with open(path) as f:
            changes = json.load(f)
    except ValueError as e:
        raise ApiError(f"config.json is not valid: {e}")

    def apply(target, values, where):
        for k, v in values.items():
            if k not in target or k == "strategies":
                raise ApiError(f"Unknown setting in config.json: {where}{k}")
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
                raise ApiError(f"Setting {where}{k} must be a number, 0 or more")
            target[k] = v

    for name in STRATEGIES:
        apply(cfg["strategies"][name], changes.pop(name, {}), name + ".")
    apply(cfg, changes, "")
    return cfg


class Api:
    def __init__(self, base, gap, ledger=LEDGER):
        self.base, self.gap, self.last = base.rstrip("/"), gap, {}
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

    def ebay_sales(self, query, grader, grade, days, key):
        url = EBAY + "?" + urllib.parse.urlencode({
            "q": query, "grader": grader, "grade": grade, "days": days,
            "match": "strict"})
        out = self.send(url, "eBay lookup", headers={"X-API-Key": key})
        if not isinstance(out, dict) or not isinstance(out.get("items"), list):
            raise ApiError("eBay lookup: unexpected response")
        return out["items"]

    def send(self, url, path, body=None, headers=None, quota=False):
        req = urllib.request.Request(url, data=body, headers={
            "User-Agent": "cc-paper-bot/1.0", "Accept": "application/json",
            "Content-Type": "application/json", **(headers or {})})
        for attempt in range(5):
            site = url.split("/")[2]
            time.sleep(max(0.0, self.last.get(site, 0) + self.gap - time.time()))
            self.last[site] = time.time()
            wait = min(60, 2 ** attempt)
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "replace")
                if e.code == 404:
                    return None
                if quota and (e.code == 402 or e.code == 429
                              and not e.headers.get("Retry-After")):
                    raise QuotaError(f"HTTP {e.code} from {path}: {body[:200]}")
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


def percentile(cuts, pct):
    return cuts[int(min(99, max(1, pct))) - 1]


def words(text):
    return set(re.findall(r"[a-z0-9]+", str(text or "").lower().replace("é", "e")))


PLAIN = {"pokemon", "en", "the", "of", "and", "card", "cards", "game", "holo",
         "english", "mint", "gem", "nm", "pristine", "edition"}
SPECIAL = {"center", "stamp", "stamped", "staff", "prerelease", "error", "jumbo",
           "signed", "auto", "autograph", "lot", "japanese", "japan", "korean",
           "chinese", "reverse", "shadowless", "1st"}


def ebay_query(name):
    """(search text, grader, grade) from a name like
    '2023 #044 Charmander PSA 9 Svp Black Star Promo', else None."""
    m = re.match(r"\s*\d{4}\S*\s+#(\S+)\s+(.+?)\s+(PSA|CGC|BGS|SGC|TAG)\s+"
                 r"(\d+(?:\.\d)?)\b", name, re.I)
    if not m:
        return None
    return f"{m[2]} {m[1]}", m[3].upper(), m[4]


def same_card(title, name, variant, other_variants):
    """Does an eBay title fit this exact version of the card?"""
    t, n, v = words(title), words(name), words(variant)
    ours = n | v
    allowed = ours | ({"stamp", "stamped"} if "center" in ours else set())
    if (SPECIAL & t) - allowed:
        return False  # the title names a special version that ours is not
    japanese = {"japanese", "japan", "jp", "jpn"}
    if japanese & ours and not japanese & t:
        return False
    if ("pristine" in n) != ("pristine" in t):
        return False
    for other in other_variants:
        only_theirs, only_ours = words(other) - ours, v - words(other) - n
        if only_theirs and only_theirs <= t:
            return False
        if only_ours and not only_ours & t:
            return False  # cannot tell it apart from the other version
    query = ebay_query(name)
    front = words(query[0]) | words(query[1]) if query else set()
    set_words = {w for w in ours - front - PLAIN if not w.isdigit()}
    return not set_words or bool(set_words & t)


def read_population(row):
    """The grading company's own counts for this exact card, or None."""
    p = row.get("population") or {}
    if not p.get("totalPopulation"):
        return None
    return {"grader": str(p.get("gradingCompany") or row.get("gradingCompany") or "").upper(),
            "grade": str(p.get("grade") or "").lstrip("g").replace("_", "."),
            "at": p.get("gradePopulation"), "higher": p.get("populationHigher"),
            "total": p["totalPopulation"], "gems": p.get("gemTotal"),
            "date": str(p.get("lastUpdated") or "")[:10]}


def pop_text(p):
    if p["grade"]:
        return (f"{p['grader']} pop: {p['at'] or 0:,} at grade {p['grade']}, "
                f"{p['higher'] or 0:,} higher.")
    return f"{p['grader']} pop: {p['total']:,} graded, {p['gems'] or 0:,} gem mint."


def same_version(a, b):
    """Are these two Collector Crypt cards the same version, ignoring grader?"""
    def parts(row):
        version = words(row.get("parallel")) - PLAIN - {"stamp", "stamped", "winner"}
        return version, (version | words(row.get("itemName"))) & SPECIAL - {"stamp", "stamped"}
    (va, sa), (vb, sb) = parts(a), parts(b)
    if sa != sb or bool(va) != bool(vb):
        return False
    return not va or len(va & vb) * 2 >= min(len(va), len(vb))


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
    pool = None  # several eBay price services, set in main()

    def __init__(self, db, api, cfg, clock=time.time, log=print):
        self.db, self.api, self.cfg, self.now, self.log = db, api, cfg, clock, log
        db.executescript(SCHEMA)
        have = {row[1] for row in db.execute("PRAGMA table_info(lots)")}
        for col in ("ebay_median REAL", "ebay_sales INTEGER", "pop TEXT"):
            if col.split()[0] not in have:
                db.execute(f"ALTER TABLE lots ADD COLUMN {col}")
        if "buy_alert" not in have:
            db.execute("ALTER TABLE lots ADD COLUMN buy_alert INTEGER DEFAULT 0")
            db.execute("ALTER TABLE lots ADD COLUMN sell_alert INTEGER DEFAULT 0")
            db.execute("UPDATE lots SET buy_alert=1, sell_alert=(sold IS NOT NULL)")
            db.commit()
        self.ebay_key = os.environ.get("COMPSAPI_KEY", "").strip()

    def q(self, sql, *args):
        return self.db.execute(sql, args).fetchall()

    def totals(self, name):
        rows = self.q("SELECT cost,ask,sold,gross,fee FROM lots WHERE strategy=?", name)
        net = sum(g - f for _, _, sold, g, f in rows if sold)
        held = [(c, a) for c, a, sold, _, _ in rows if not sold]
        keep = 1 - self.cfg["seller_fee"]
        return {"cash": self.cfg["strategies"][name]["bankroll"]
                - sum(x[0] for x in rows) + net,
                "realized": net - sum(x[0] for x in rows if x[2]),
                "paper": sum(a * keep - c for c, a in held)}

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
        for k, v in (("last_scan", self.now()), ("listings", len(live))):
            self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, str(v)))
        self.db.commit()
        self.log(f"{time.strftime('%Y-%m-%d %H:%M')}  {len(live)} graded listings, "
                 f"{sales} real sales loaded")
        if not self.ebay_key:
            self.log("  no COMPSAPI_KEY or TRAWL_KEY secret, so eBay cannot be checked: not buying")
        for name, c in self.cfg["strategies"].items():
            sold = bought = 0
            try:
                sold = self.paper_sell(name)
                self.reprice(name, c)
                if self.ebay_key:
                    bought = self.paper_buy(name, c, live)
                self.fill_population(name)
            except ApiError as e:
                self.log(f"  {name}: stopped early, will resume next scan: {e}")
            self.db.commit()
            t = self.totals(name)
            self.log(f"  {name}: bought {bought}, sold {sold}, cash ${t['cash']:.2f}, "
                     f"realized ${t['realized']:+.2f}")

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
        self.db.execute("DELETE FROM ledger WHERE done=0 AND ts<?", (oldest,))
        self.db.commit()

    def load_sales(self):
        """Read queued entries, newest first. Returns how many were sales."""
        count = 0
        stop = time.monotonic() + self.cfg["sales_minutes"] * 60
        for sig, ts in self.q("SELECT sig,ts FROM ledger WHERE done=0 "
                              "ORDER BY ts DESC LIMIT ?", int(self.cfg["sales_per_run"])):
            if time.monotonic() > stop:
                self.log("  sales lookup is slow today, will carry on next scan")
                break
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

    def variant(self, mint):
        """Which version of the card this copy is. Names alone can be shared:
        a Pokemon Center stamped promo has the same name as the plain one."""
        hit = self.q("SELECT variant FROM variants WHERE mint=?", mint)
        if hit:
            return hit[0][0]
        row = self.api.card(mint)
        if not row:
            return None
        value = " ".join(str(row.get("parallel") or "").lower().split())
        self.db.execute("INSERT OR REPLACE INTO variants VALUES(?,?)", (mint, value))
        return value

    def matching_sales(self, key, mint, since):
        """(price, mint, time) for sales of the same card, grade and version."""
        mine = self.variant(mint)
        if mine is None:
            return []
        return [r for r in self.q("SELECT price,mint,ts FROM trades WHERE key=? "
                                  "AND ts>? ORDER BY ts", key, since)
                if self.variant(r[1]) == mine]

    def population(self, mint, key):
        """PSA and CGC population for a card. The other grader's figures come from
        another copy of the same version, so they are not always available."""
        row = self.api.card(mint)
        if not row:
            return None
        found = [p for p in [read_population(row)] if p]
        front = re.match(r"(\d{4}\S* #\S+ .+?) (psa|cgc|bgs|beckett|sgc|tag) ", key)
        mine = str(row.get("gradingCompany") or "").lower()
        for other in ("psa", "cgc"):
            if other == mine or not front:
                continue
            for (copy,) in self.q("SELECT mint FROM cards WHERE key LIKE ? LIMIT 4",
                                  f"{front[1]} {other} %"):
                twin = self.api.card(copy)
                pop = read_population(twin) if twin and same_version(row, twin) else None
                if pop:
                    found.append({**pop, "grade": None, "at": None, "higher": None})
                    break
        return found

    def fill_population(self, name):
        for lot, mint, key in self.q("SELECT id,mint,key FROM lots WHERE strategy=? "
                                     "AND sold IS NULL AND pop IS NULL", name):
            pop = self.population(mint, key)
            if pop is not None:
                self.db.execute("UPDATE lots SET pop=? WHERE id=?", (json.dumps(pop), lot))
                self.db.commit()

    def ebay_value(self, key, mint, title):
        """{"n", "median", "targets"} from recent eBay sales, or None if they
        could not be checked. Only these summary figures are kept."""
        mine, query = self.variant(mint), ebay_query(title)
        if mine is None or not query:
            return None
        card = f"{key}|{mine}"
        hit = self.q("SELECT n,median,targets FROM ebay WHERE id=? AND ts>?", card,
                     self.now() - self.cfg["ebay_cache_hours"] * 3600)
        if hit:
            return {"n": hit[0][0], "median": hit[0][1], "targets": json.loads(hit[0][2])}
        month = datetime.datetime.fromtimestamp(self.now(), datetime.timezone.utc).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        if not self.pool and self.q("SELECT COUNT(*) FROM ebay_calls WHERE ts>=?",
                                    month)[0][0] >= self.cfg["ebay_per_month"]:
            self.log("  eBay lookups for this month are used up")
            return None
        self.db.execute("INSERT INTO ebay_calls VALUES(?)", (self.now(),))
        self.db.commit()
        if self.pool:
            try:
                items = self.pool.search(*query, int(self.cfg["ebay_days"]))
            except ApiError as e:
                self.log(f"  {e}")
                return None
            finally:
                self.db.execute("INSERT OR REPLACE INTO meta VALUES('sales_pool',?)",
                                (json.dumps(self.pool.state),))
                self.db.commit()
        else:
            items = self.api.ebay_sales(*query, int(self.cfg["ebay_days"]), self.ebay_key)
        others = {r[0] for r in self.q(
            "SELECT DISTINCT v.variant FROM variants v JOIN cards c ON c.mint=v.mint "
            "WHERE c.key=?", key)} - {mine}
        prices = []
        for item in items:
            try:
                price = float(item["price"])
            except (KeyError, TypeError, ValueError):
                continue
            if price > 0 and same_card(item.get("title"), title, mine, others):
                prices.append(price)
        out = {"n": len(prices), "median": None, "targets": {}}
        if prices:
            cuts = (statistics.quantiles(prices, n=100, method="inclusive")
                    if len(prices) > 1 else prices * 99)
            out["median"] = round(cuts[49], 2)
            out["targets"] = {s: round(percentile(cuts, c["target_pct"]), 2)
                              for s, c in self.cfg["strategies"].items()}
        self.db.execute("INSERT OR REPLACE INTO ebay VALUES(?,?,?,?,?)", (
            card, self.now(), out["n"], out["median"], json.dumps(out["targets"])))
        self.db.commit()
        return out

    def paper_sell(self, name):
        """We only count a sale when a matching card really sold, after we
        'bought', at our asking price or more. Each test uses a real sale once."""
        count = 0
        for lot, key, mint, ask, since in self.q(
                "SELECT id,key,mint,ask,ask_ts FROM lots "
                "WHERE strategy=? AND sold IS NULL ORDER BY ask", name):
            hit = [r for r in self.q(
                "SELECT sig,ts,mint FROM trades WHERE key=? AND mint<>? AND price>=? "
                "AND ts>? AND sig NOT IN (SELECT matched_sale FROM lots WHERE "
                "strategy=? AND matched_sale IS NOT NULL) ORDER BY ts",
                key, mint, ask, since, name) if self.variant(r[2]) == self.variant(mint)]
            if hit:
                self.db.execute(
                    "UPDATE lots SET sold=?,gross=?,fee=?,matched_sale=? WHERE id=?",
                    (hit[0][1], ask, round(ask * self.cfg["seller_fee"], 6),
                     hit[0][0], lot))
                count += 1
        return count

    def reprice(self, name, c):
        # If matching cards now sell for less than we ask, come down to that.
        window = self.now() - self.cfg["sales_window_days"] * DAY
        for lot, key, mint, cost, ask in self.q(
                "SELECT id,key,mint,cost,ask FROM lots WHERE strategy=? "
                "AND sold IS NULL", name):
            prices = [x[0] for x in self.matching_sales(key, mint, window)]
            if len(prices) >= 3:
                cuts = statistics.quantiles(prices, n=100, method="inclusive")
                top = round(max(percentile(cuts, c["target_pct"]),
                                cost * c["price_floor"]), 2)
                if top < ask * 0.99:
                    self.db.execute("UPDATE lots SET ask=?,ask_ts=? WHERE id=?",
                                    (top, self.now(), lot))
        for lot, cost, ask in self.q(
                "SELECT id,cost,ask FROM lots WHERE strategy=? AND sold IS NULL "
                "AND ask_ts<=?", name, self.now() - c["drop_every_days"] * DAY):
            new = min(ask, max(ask * (1 - c["drop_pct"]), cost * c["price_floor"]))
            self.db.execute("UPDATE lots SET ask=?,ask_ts=? WHERE id=?",
                            (round(new, 2), self.now(), lot))

    def value(self, key, mint, c):
        """Target price for a liquid card, or None if it is not liquid enough."""
        since = self.now() - self.cfg["sales_window_days"] * DAY
        if self.q("SELECT COUNT(*) FROM trades WHERE key=? AND ts>?",
                  key, since)[0][0] < c["min_sales"]:
            return None  # skip the version lookups below
        rows = self.matching_sales(key, mint, since)
        if (len(rows) < c["min_sales"] or
                len({r[1] for r in rows}) < c["min_copies"] or
                max(r[2] for r in rows) < self.now() - c["max_days_since_sale"] * DAY):
            return None
        prices = [r[0] for r in rows]
        cuts = statistics.quantiles(prices, n=100, method="inclusive")
        spread = (cuts[74] - cuts[24]) / cuts[49]
        if not c["min_spread"] <= spread <= c["max_spread"]:
            return None
        return percentile(cuts, c["target_pct"])

    def paper_buy(self, name, c, live):
        t = self.totals(name)
        if t["realized"] + min(0.0, t["paper"]) <= -c["max_loss"]:
            self.log(f"  {name}: loss limit reached, not buying")
            return 0
        cash = t["cash"]
        today = self.q("SELECT COALESCE(SUM(cost),0) FROM lots WHERE strategy=? "
                       "AND bought>?", name, self.now() - DAY)[0][0]
        owned = {r[0] for r in self.q("SELECT mint FROM lots WHERE strategy=?", name)}
        held = {r[0] for r in self.q("SELECT key FROM lots WHERE strategy=? "
                                     "AND sold IS NULL", name)}
        asks = {}
        for mint, (key, _, price) in live.items():
            asks.setdefault(key, []).append((price, mint))
        deals = []
        for mint, (key, title, price) in live.items():
            if mint in owned or key in held or price > c["max_per_card"]:
                continue
            target = self.value(key, mint, c)
            if target is None:
                continue
            others = [p for p, m in asks[key] if m != mint]
            # A cheaper copy for sale would sell before ours.
            ask = round(min([target] + others) * (1 - c["undercut"]), 2)
            margin = (ask * (1 - self.cfg["seller_fee"]) - price) / price
            if margin >= c["min_margin"]:
                deals.append((margin, mint, key, title, price, ask))
        count = 0
        for margin, mint, key, title, price, ask in sorted(deals, reverse=True):
            if key in held or price > cash or today + price > c["max_spend_per_day"]:
                continue
            ebay = self.ebay_value(key, mint, title)
            if not ebay or ebay["n"] < max(1, self.cfg["min_ebay_sales"]):
                self.log(f"  {name}: skipped, too few matching eBay sales "
                         f"({ebay['n'] if ebay else 'not checked'}): {title}")
                continue
            # Use whichever is lower: Collector Crypt's prices or eBay's.
            ask = min(ask, round(ebay["targets"][name] * (1 - c["undercut"]), 2))
            margin = (ask * (1 - self.cfg["seller_fee"]) - price) / price
            if margin < c["min_margin"]:
                self.log(f"  {name}: skipped at ${price:.2f}, eBay median "
                         f"${ebay['median']:.2f}: {title}")
                continue
            try:
                m = self.api.market(mint)  # is it still there at that price?
            except ApiError as e:
                self.log(f"  could not confirm a listing: {e}")
                break
            if not m or usdc_price(m.get("listing")) != price:
                continue
            self.db.execute(
                "INSERT INTO lots(strategy,mint,key,name,cost,bought,ask,ask_ts,"
                "ebay_median,ebay_sales) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (name, mint, key, title, price, self.now(), ask, self.now(),
                 ebay["median"], ebay["n"]))
            self.db.commit()
            held.add(key)
            cash, today, count = cash - price, today + price, count + 1
            self.log(f"  {name}: PAPER BUY ${price:.2f}, relist ${ask:.2f} "
                     f"({margin:.0%} margin): {title}")
        return count

    # ---------------------------------------------------------------- alerts
    def alerts(self, post, user):
        """Tell the owner about new buys and sales. `post(path, body)` calls the
        GitHub API. Trades are marked only after GitHub accepts the message."""
        lines, bought, sold = [], [], []
        for (lot, test, title, cost, ask, sold_at, net, med, pop, told_buy,
             told_sell) in self.q(
                "SELECT id,strategy,name,cost,ask,sold,gross-fee,ebay_median,pop,"
                "buy_alert,sell_alert FROM lots WHERE buy_alert=0 OR "
                "(sold IS NOT NULL AND sell_alert=0) ORDER BY id"):
            card = "`" + title.replace("`", "'") + "`"  # stops #44 becoming a link
            if not told_buy:
                ebay = f", eBay median ${med:.2f}" if med else ""
                lines.append(f"- **Pretend buy** ({test} risk): {card} for ${cost:.2f}. "
                             f"Asking ${ask:.2f}{ebay}."
                             + "".join(" " + pop_text(p) for p in json.loads(pop or "[]")))
                bought.append(lot)
            if sold_at and not told_sell:
                gain = net - cost
                lines.append(f"- **Pretend sale** ({test} risk): {card}, "
                             f"{'profit' if gain >= 0 else 'loss'} of ${abs(gain):.2f} "
                             f"after fees (cost ${cost:.2f}).")
                sold.append(lot)
        thread = self.q("SELECT v FROM meta WHERE k='alert_issue'")
        body = f"@{user}\n\n" + "\n".join(lines)
        done = bool(thread and lines
                    and post(f"/issues/{thread[0][0]}/comments", {"body": body}))
        if not thread or (lines and not done):  # first use, or the thread was deleted
            intro = ("Alerts are on. Each pretend buy or sale will be posted here, "
                     "and GitHub will notify you.")
            made = post("/issues", {"title": "Card bot alerts", "body":
                                    f"@{user}\n\n" + "\n".join([intro, ""] + lines)})
            if not made:
                raise ApiError("GitHub would not create the alerts thread")
            self.db.execute("INSERT OR REPLACE INTO meta VALUES('alert_issue',?)",
                            (str(made["number"]),))
        for col, lots in (("buy_alert", bought), ("sell_alert", sold)):
            self.db.executemany(f"UPDATE lots SET {col}=1 WHERE id=?",
                                [(x,) for x in lots])
        self.db.commit()
        return len(lines)

    # ----------------------------------------------------------- tax records
    def tax_files(self, folder):
        """One file of sales per tax year, plus every unsold card."""
        def day(ts):
            return datetime.datetime.fromtimestamp(ts, TAX_ZONE).date()

        def long_term(a, b):  # held MORE than one year
            try:
                return b > a.replace(year=a.year + 1)
            except ValueError:  # bought on 29 February
                return b > datetime.date(a.year + 1, 2, 28)

        head = ["status", "test", "description", "token_address", "units",
                "date_acquired", "date_sold", "gross_proceeds_usd",
                "marketplace_fee_usd", "network_fee_usd", "net_proceeds_usd",
                "cost_basis_usd", "gain_or_loss_usd", "holding_period",
                "currency", "usd_per_unit", "acquired_utc", "sold_utc",
                "buy_transaction", "sell_transaction"]
        years = {day(self.now()).year: []}
        unsold = []
        for (test, mint, title, cost, bought, sold, gross, fee) in self.q(
                "SELECT strategy,mint,name,cost,bought,sold,gross,fee "
                "FROM lots ORDER BY COALESCE(sold,bought)"):
            iso = [datetime.datetime.fromtimestamp(x, datetime.timezone.utc)
                   .strftime("%Y-%m-%dT%H:%M:%SZ") if x else "" for x in (bought, sold)]
            a, b = day(bought), day(sold) if sold else None
            net = gross - fee if sold else None
            row = ["PAPER TEST - NOT A REAL SALE", test, title, mint, 1, a, b or "",
                   f"{gross:.2f}" if sold else "", f"{fee:.2f}" if sold else "",
                   "0.00", f"{net:.2f}" if sold else "", f"{cost:.2f}",
                   f"{net - cost:.2f}" if sold else "",
                   ("long" if long_term(a, b) else "short") if sold else "",
                   "USDC", "1.00", *iso, "", ""]
            (years.setdefault(b.year, []) if sold else unsold).append(row)
        names = []
        for name, rows in [(f"tax-{y}.csv", r) for y, r in sorted(years.items())] + [
                ("unsold-cards.csv", unsold)]:
            with open(os.path.join(folder, name), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(head)
                w.writerows(rows)
            names.append(name)
        return names

    # ---------------------------------------------------------------- report
    def export(self, path):
        meta = dict(self.q("SELECT k,v FROM meta"))
        tests = {}
        for name, c in self.cfg["strategies"].items():
            cards = [dict(zip(("name", "cost", "bought", "ask", "sold", "net",
                               "ebay", "ebay_sales", "pop"), r))
                     for r in self.q(
                "SELECT name,cost,bought,ask,sold,gross-fee,ebay_median,ebay_sales,pop FROM lots "
                "WHERE strategy=? ORDER BY COALESCE(sold,bought) DESC", name)]
            for card in cards:
                card["pop"] = json.loads(card["pop"] or "[]")
            tests[name] = {"bankroll": c["bankroll"], "cards": cards, **self.totals(name)}
        data = {"last_scan": float(meta.get("last_scan", 0)),
                "listings": int(meta.get("listings", 0)),
                "sales_seen": self.q("SELECT COUNT(*) FROM trades")[0][0],
                "sales_left": self.q("SELECT COUNT(*) FROM ledger WHERE done=0")[0][0],
                "ebay_on": bool(self.ebay_key),
                "files": self.tax_files(os.path.dirname(path)), "tests": tests}
        with open(path, "w") as f:
            json.dump(data, f)

    def report(self):
        print(f"Real sales on file {self.q('SELECT COUNT(*) FROM trades')[0][0]}")
        for name, c in self.cfg["strategies"].items():
            t = self.totals(name)
            print(f"\n{name} risk: cash ${t['cash']:.2f} of ${c['bankroll']:.2f}, "
                  f"profit on sales ${t['realized']:+.2f}, "
                  f"unsold at asking price ${t['paper']:+.2f}")
            for title, cost, ask, sold in self.q(
                    "SELECT name,cost,ask,sold FROM lots WHERE strategy=?", name):
                print(f"  {'sold' if sold else 'held'}  cost ${cost:.2f}  "
                      f"ask ${ask:.2f}  {title}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["check", "once", "run", "report", "alerts", "export"])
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
    keys = {"compsapi": bot.ebay_key, "trawl": os.environ.get("TRAWL_KEY", "").strip()}
    if any(keys.values()):
        from sales_pool import SalesPool
        saved = bot.q("SELECT v FROM meta WHERE k='sales_pool'")
        bot.pool = SalesPool(json.loads(saved[0][0]) if saved else {}, keys,
                             {"compsapi": cfg["ebay_per_month"], "trawl": 25},
                             lambda url, path, head: Api(url, 6.5).send(
                                 url, path, headers=head, quota=True), time.time)
        bot.ebay_key = "set"
        if args.command in ("once", "run"):
            bot.pool.sync()
    if args.command == "report":
        return bot.report()
    if args.command == "alerts":
        repo, token = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
        sent = bot.alerts(lambda path, body: api.send(
            f"https://api.github.com/repos/{repo}{path}", "GitHub alert",
            json.dumps(body).encode(), {"Authorization": f"Bearer {token}"}),
            repo.split("/")[0])
        return print(f"{sent} alerts sent")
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
