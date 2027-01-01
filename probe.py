import os,re,json,ebay
from bot import Api
a=Api("https://api.ebay.com",.2); t=ebay.login(a.send,os.environ["EBAY_CLIENT_ID"].strip(),os.environ["EBAY_CLIENT_SECRET"].strip())
for i in ["198454178498", "198673853394", "198585571075", "198372908444", "198388005821", "198585564002", "198620529679", "198753016602", "198403027551", "198458620252", "198498089130", "198397105362", "198641976508", "198589986028", "198454158503", "198493508605", "198683776722", "198371351838", "198587220587", "198498085244", "198269181517", "198437206532", "198390834098", "198263619360", "198348338797", "198556668060", "198372920259", "198375375527", "198489589265", "198437215217", "198390839360", "198458393012"]:
    try: d=a.send("https://api.ebay.com/buy/browse/v1/item/get_item_by_legacy_id?legacy_item_id="+i,"item",headers={"Authorization":"Bearer "+t,"X-EBAY-C-MARKETPLACE-ID":"EBAY_US"}) or {}
    except Exception as e: print("OUT",i,type(e).__name__,e); continue
    print("OUT",i,[x["value"] for x in d.get("localizedAspects",[]) if x["name"] in("Language","Country/Region of Manufacture","Finish","Features")],d.get("title"),(d.get("price") or {}).get("value"),d.get("categoryId"))
