"""Lists the graded cards in the owner's own public eBay shop, with their cert numbers.

The inventory page uses the result (site/shop.json) to tell whether a scanned slab is
already listed. Sellers do not always type the cert number, so it is also read from the
listing's photos: first the QR code or barcode, then the printed number. Each listing's
photos are only read once. It uses eBay's official Browse API and never changes a listing.

It also remembers every listing in the shop (site/listings.json). When one is gone, it asks
eBay whether it sold, so the inventory page can mark the card as sold.
"""
import datetime
import importlib
import io
import json
import os
import re
import site
import subprocess
import sys
import urllib.parse
import urllib.request
import zoneinfo

import ebay
from bot import Api, ApiError

SHOP = "achu-bay"
CATEGORIES = ("2536", "212", "183050", "1")   # card games, sports cards, other cards, collectibles
ITEM_URL = "https://api.ebay.com/buy/browse/v1/item/"
LIVE = "https://achubu.github.io/Cardbot/shop.json"
LEGACY = ITEM_URL + "get_item_by_legacy_id?legacy_item_id="
EASTERN = zoneinfo.ZoneInfo("America/New_York")
SIZES = {"PSA": (7, 8, 9), "CGC": (10, 13), "BGS": (8, 9, 10), "SGC": (7, 8)}
READER = 2   # raise this to read every photo again after changing how they are read


def listings(get, graded=True):
    """Every active listing in the shop by eBay item number, or only the graded ones."""
    out = {}
    for category in CATEGORIES:
        offset = 0
        while True:
            d = get(ebay.SEARCH_URL + "?" + urllib.parse.urlencode({
                "category_ids": category, "limit": 200, "offset": offset,
                "filter": f"sellers:{{{SHOP}}},buyingOptions:{{FIXED_PRICE|AUCTION|BEST_OFFER}}"}))
            if not isinstance(d, dict) or "total" not in d:
                raise ApiError("unexpected answer from eBay")
            rows = d.get("itemSummaries") or []
            for x in rows:
                if (x.get("conditionId") == ebay.GRADED or not graded) and x["seller"]["username"] == SHOP:
                    out[x["itemId"].split("|")[1]] = x
            offset += 200
            if offset >= d["total"] or not rows:
                break
    return out


def numbers(text, grader):
    return {n for n in re.findall(r"(?<![\d/.])\d{7,13}(?![\d/.])", text)
            if len(n) in SIZES.get(grader, range(7, 14))}


def in_code(text, grader):
    """A label's code is its cert number, or a link to the cert's page."""
    if re.match(r"https?://", text, re.I):
        found = re.findall(r"\d+", text)
    else:
        found = [text.strip()]
    return {n for n in found if n.isdigit() and len(n) in SIZES.get(grader, range(7, 14))}


def read_photo(data, grader):
    """(numbers from codes, numbers from print). Codes check themselves, print does not."""
    import pytesseract
    import zxingcpp
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    codes = set()
    for x in zxingcpp.read_barcodes(im):
        codes |= in_code(x.text, grader)
    if codes:
        return codes, set()
    printed = set()
    for box, zoom in (((0, 0, im.width, im.height), 1), ((0, 0, im.width, int(im.height * .42)), 1.6)):
        part = im.crop(box).convert("L")
        part = part.resize((int(part.width * zoom), int(part.height * zoom)), Image.LANCZOS)
        try:
            printed |= numbers(pytesseract.image_to_string(
                ImageOps.autocontrast(part), config="--psm 11", timeout=25), grader)
        except RuntimeError:
            pass
        if printed:
            break
    return codes, printed


def photo(url):
    with urllib.request.urlopen(re.sub(r"s-l\d+", "s-l1600", url), timeout=40) as r:
        return r.read(20_000_000)


def certs(item, load=photo, read=read_photo):
    """What one listing says about its slab."""
    facts = {x.get("name"): (x.get("values") or [{}])[0].get("content")
             for x in item.get("conditionDescriptors") or []}
    m = re.search(r"\((\w+)\)", facts.get("Professional Grader") or "")
    grader = m[1] if m else ""
    typed = re.sub(r"\D", "", facts.get("Certification Number") or "")
    codes, printed = set(), set()
    if not typed:
        for x in [item.get("image") or {}, *(item.get("additionalImages") or [])][:4]:
            if x.get("imageUrl"):
                a, b = read(load(x["imageUrl"]), grader)
                codes, printed = codes | a, printed | b
    return {"v": READER, "g": grader, "r": facts.get("Grade") or "",
            "sure": sorted(codes | ({typed} if typed else set())), "read": sorted(printed - codes)}


def follow(get, active, past, now, log=print):
    """Update the memory {"active": {id: [title, price]}, "out": [listings that left]}.
    Only eBay's own answer that a copy sold counts as sold."""
    memory, out = dict(past.get("active") or {}), list(past.get("out") or [])
    day = now.astimezone(EASTERN).date().isoformat()
    for number in [n for n in memory if n not in active]:
        try:
            d = get(LEGACY + number)
        except ApiError as e:
            log(f"  {number}: will ask again, {type(e).__name__}")
            continue
        stock = ((d or {}).get("estimatedAvailabilities") or [{}])[0]
        if not d or (d.get("seller") or {}).get("username") != SHOP:
            continue    # no answer yet: ask again next time
        sold, end = int(stock.get("estimatedSoldQuantity") or 0), d.get("itemEndDate")
        over = end and datetime.datetime.fromisoformat(end.replace("Z", "+00:00")) <= now
        if stock.get("estimatedAvailabilityStatus") != "OUT_OF_STOCK" and not over:
            continue    # still for sale, the search just missed it
        when = datetime.datetime.fromisoformat(end.replace("Z", "+00:00")).astimezone(
            EASTERN).date().isoformat() if over else day
        price = d.get("price") or d.get("currentBidPrice") or {}
        out.append({"id": number, "s": "sold" if sold else "ended", "d": when,
                    "p": float(price.get("value") or memory[number][1])})
        del memory[number]
    for number, x in active.items():
        price = x.get("price") or x.get("currentBidPrice") or {}
        memory[number] = [x.get("title") or "", float(price.get("value") or 0)]
    oldest = (now - datetime.timedelta(days=500)).date().isoformat()
    log(f"eBay shop: {len(active)} listings, {len(out) - len(past.get('out') or [])} newly sold or ended")
    return {"active": memory, "out": [x for x in out if x["d"] > oldest]}


def build(get, before, look=certs, ready=lambda: None, log=print):
    known, rows, new = {x["id"]: x for x in before}, [], 0
    for number, x in listings(get).items():
        row = known.get(number)
        if not row or row.get("v") != READER:
            if not new:
                ready()
            new += 1
            try:
                row = look(get(ITEM_URL + urllib.parse.quote(x["itemId"])))
            except (ApiError, OSError, KeyError, ValueError) as e:
                log(f"  {number}: will retry, {type(e).__name__}")
                continue
        price = x.get("price") or x.get("currentBidPrice") or {}
        rows.append({**row, "id": number, "t": x.get("title") or "",
                     "p": float(price.get("value") or 0)})
    log(f"eBay shop: {len(rows)} graded listings, {new} new, "
        f"{sum(bool(r['sure'] or r['read']) for r in rows)} with a cert number")
    return rows


def install():
    os.environ["OMP_THREAD_LIMIT"] = "1"
    subprocess.run("sudo apt-get update -qq; sudo apt-get install -yqq tesseract-ocr > /dev/null && "
                   f"{sys.executable} -m pip install -q --break-system-packages zxing-cpp pillow numpy pytesseract",
                   shell=True, check=True)
    # Python only looks for a new personal package folder when it starts.
    site.addsitedir(site.getusersitepackages())
    importlib.invalidate_caches()


def main(path, memory=None):
    try:
        with urllib.request.urlopen(LIVE, timeout=30) as r:
            before = json.load(r)
    except (OSError, ValueError):
        before = []
    rows = before   # if anything fails, the page keeps the last good list
    try:
        api, app = Api("https://api.ebay.com", .2), [
            os.environ.get(k, "").strip() for k in ("EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET")]
        if not all(app):
            raise ApiError("the eBay keys are missing")
        head = {"Authorization": "Bearer " + ebay.login(api.send, *app),
                "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"}
        get = lambda url: api.send(url, "eBay shop", headers=head)
        if memory:
            with open(memory) as f:
                past = json.load(f)
            past = follow(get, listings(get, False), past, datetime.datetime.now(datetime.timezone.utc))
            with open(memory, "w") as f:
                json.dump(past, f, ensure_ascii=False, separators=(",", ":"))
        rows = build(get, before, ready=install)
    except Exception as e:   # the inventory page must still go out
        print(f"eBay shop: kept the last list, {type(e).__name__}: {e}")
    if rows:
        with open(path, "w") as f:
            json.dump(rows, f, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main(*sys.argv[1:])
