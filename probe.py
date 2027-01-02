import os,json,urllib.request,urllib.parse
for q in ("one piece luffy op05-119","one piece luffy 119 premium","one piece luffy 119"):
    u="https://api.compsapi.com/v1/comps?"+urllib.parse.urlencode(dict(q=q,grader="PSA",grade="10",days=90))
    for h in ({"x-api-key":os.environ["K"]},):
        try: d=json.load(urllib.request.urlopen(urllib.request.Request(u,headers={**h,"User-Agent":"cardbot"}),timeout=40))
        except Exception as e: print("OUT ERR",q,e); continue
        r=d.get("items") or []; print("OUT ##",q,len(r))
        for i in r:
            if "119" in str(i.get("title")): print("OUT",i.get("price"),str(i.get("last_sold"))[:10],i.get("item_id"),i.get("title"))
