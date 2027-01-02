import os,json,ebay
from bot import Api
a=Api("https://api.ebay.com",.2); t=ebay.login(a.send,os.environ["EBAY_CLIENT_ID"].strip(),os.environ["EBAY_CLIENT_SECRET"].strip())
H={"Authorization":"Bearer "+t,"X-EBAY-C-MARKETPLACE-ID":"EBAY_US"}
def get(i):
    try: return a.send("https://api.ebay.com/buy/browse/v1/item/get_item_by_legacy_id?legacy_item_id="+i,"item",headers=H)
    except Exception as e: return {"ERR":type(e).__name__+" "+str(e)[:200]}
for i in ["307329232797","147689313758","820193261118","168911574528"]:
    d=get(i); print("OUT",i,d is None or json.dumps({k:d.get(k) for k in("ERR","title","price","itemEndDate","estimatedAvailabilities","buyingOptions","currentBidPrice","bidCount","topRatedBuyingExperience")}))
import collections; n=collections.Counter()
for i in ['198902603756', '198902616905', '198454178498', '198673853394', '198873483741', '198585571075', '198902614980', '198372908444', '198388005821', '198683784706', '198787930220', '198585564002', '198620529679', '198854230235', '198795178950', '198753016602', '198877355385', '198658066242', '198403027551', '198458620252', '198498089130', '198397105362', '198641976508', '198715940883', '198589986028', '198493598943', '198454158503', '198843304825', '198800554210', '198803611220', '198498081645', '198902610889', '198843310807', '198403034035', '198873481334', '198493508605', '198683776722', '198171497890', '198371351838', '198587220587', '198498085244', '198883930804', '198455751917', '198338606836', '198439311778', '198310488905', '198269181517', '198406660079', '198437206532', '198789788465', '198136257869', '198390834098', '198263619360', '198359884814', '198348338797', '198556668060', '198615636662', '198310490014', '198372920259', '198171502039', '198493322207', '198375375527', '198489589265', '198171533255', '198437215217', '198454183574', '198390839360', '197671546519', '198313270895', '198171509152', '197708001964', '198171514738', '197705046129', '198171522932', '198451204305', '198493623170', '198902612194', '198873485301', '198489598945', '198878131805', '197705547423', '198458393012']:
    d=get(i) or {"ERR":"none"}; av=(d.get("estimatedAvailabilities") or [{}])[0]; s=(d.get("ERR"),d.get("itemEndDate"),av.get("estimatedAvailabilityStatus"),av.get("estimatedSoldQuantity"),(d.get("seller") or {}).get("username")); n[s]+=1
    if s[0] or s[1] or s[2]!="IN_STOCK": print("OUT shop",i,s,d.get("title"),d.get("price"))
print("OUT",n)
