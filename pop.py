"""Keeps CGC population counts for the cards in pop_cards.json, saved in pop.json.

CompSniper's free plan allows 100 lookups a month. Each count is refreshed after 30
days, so a full round takes about 70. pop_cards.json says which CGC report entries
match each card. "sure": false means CGC's labels leave some doubt.
"""
import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

URL = "https://api.compsniper.com/v1/cgc/population"
MAX_AGE, KEEP = 30, 10  # days; lookups left alone for other uses


class Stop(Exception):
    """No more lookups should be tried in this run."""


def entry(x, day):
    return {"cat": x["category"], "set": x["setName"], "name": x["cardName"],
            "no": x.get("cardNumber") or "", "lang": x.get("language") or "",
            "ver": x.get("variant") or "", "total": int(x["total"]),
            "by": [[g["grade"], int(g["count"])] for g in x["byGrade"] if g["count"]],
            "auth": int(x.get("authentic") or 0), "day": day}


def plan(cards, pops, today):
    """[(query, ids it covers)], oldest first. One search can cover several entries."""
    age = lambda i: (today - datetime.date.fromisoformat(pops[i]["day"])).days if i in pops else 9999
    todo, by_search = {}, {}
    for c in cards.values():
        for i in c["ids"]:
            if age(i) >= MAX_AGE:
                todo[i] = age(i)
                if c.get("q"):
                    by_search.setdefault(c["q"], set()).add(i)
    jobs, done = [], set()
    for q, ids in sorted(by_search.items(), key=lambda kv: -len(kv[1])):
        ids -= done
        if len(ids) > 1:
            jobs.append(({"keyword": q, "count": 50}, ids))
            done |= ids
    jobs += [({"populationId": i}, {i}) for i in todo if i not in done]
    return sorted(jobs, key=lambda j: -max(todo[i] for i in j[1]))


def fetch(key, query):
    """(entries, lookups left this month)"""
    req = urllib.request.Request(URL + "?" + urllib.parse.urlencode(query), headers={
        "Authorization": "Bearer " + key, "User-Agent": "cardbot/1.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                left = r.headers.get("X-Usage-Remaining")
                return json.load(r).get("items") or [], int(left) if left else None
        except urllib.error.HTTPError as e:
            code = re.search(r'"code"\s*:\s*"(\w+)"', e.read(2000).decode("utf8", "replace"))
            code = code[1] if code else ""
            if code == "quota_exceeded":
                raise Stop("this month's free lookups are used up")
            if e.code in (401, 403):
                raise Stop("CompSniper did not accept the key")
            if e.code in (400, 404):
                return [], None
        except (OSError, ValueError):
            pass
        time.sleep(20 * (attempt + 1))
    raise Stop("CompSniper is not answering")


def refresh(cards, pops, get, today, log=print, wait=time.sleep):
    jobs, done = plan(cards, pops, today), 0
    for query, ids in jobs:
        try:
            items, left = get({**query, "category": pops.get(min(ids), {}).get("cat", "tcg")})
        except Stop as e:
            log(f"Stopped: {e}")
            break
        for x in items:
            if x.get("populationId") in ids:
                pops[x["populationId"]] = entry(x, today.isoformat())
        done += 1
        if left is not None and left <= KEEP:
            log(f"Stopped with {left} free lookups left this month")
            break
        wait(4.5)
    log(f"CGC population: {done} of {len(jobs)} due lookups done")
    return done


def save(pops):
    with open("pop.json", "w") as f:
        f.write("{\n" + ",\n".join(json.dumps(k) + ": " + json.dumps(
            v, ensure_ascii=False, separators=(",", ":")) for k, v in pops.items()) + "\n}\n")


if __name__ == "__main__":
    key = os.environ.get("COMPSNIPER_KEY", "").strip()
    if not key:
        sys.exit("Error: the CompSniper key is missing")
    with open("pop_cards.json") as a, open("pop.json") as b:
        cards, pops = json.load(a), json.load(b)
    if refresh(cards, pops, lambda q: fetch(key, q),
               datetime.datetime.now(datetime.timezone.utc).date()):
        save(pops)
