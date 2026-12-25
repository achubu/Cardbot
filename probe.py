import json,time,urllib.request,urllib.error,collections,re
P="CcmRKTuZCGJBWQwMHvDYApBRvSZNHqGJXkznqpDTSQUr"; T="8YgmKPVmnnf4emLHVTbbyJKDXBLHWnf6NoajF6ELQRZK"; U="EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
def req(u,d=None):
    r=urllib.request.Request(u,data=json.dumps(d).encode() if d else None,headers={"User-Agent":"cc-paper-bot/1.0","Content-Type":"application/json"})
    for k in range(6):
        try:
            with urllib.request.urlopen(r,timeout=30) as x: return json.load(x)
        except urllib.error.HTTPError as e:
            out={"ERR":e.code,"b":e.read()[:200].decode("utf8","replace"),"ra":e.headers.get("Retry-After")}
            if e.code!=429: return out
            N[0]+=1; time.sleep(3*(k+1))
        except Exception as e: out={"ERR":str(e)}; time.sleep(2)
    return out
N=[0]
for sym in ("collector_crypt",):
    a=req(f"https://api-mainnet.magiceden.dev/v2/collections/{sym}/activities?limit=500")
    if isinstance(a,list) and a:
        print("ME",len(a),collections.Counter(x.get("type") for x in a),(a[0]["blockTime"]-a[-1]["blockTime"])/3600,"h",time.time()-a[0]["blockTime"],"s old")
        print("ME sale",json.dumps(next((x for x in a if x.get("type")=="buyNow"),None))[:600])
    else: print("ME",str(a)[:300])
R="https://api.mainnet-beta.solana.com"
def rpc(m,p): time.sleep(.5); return req(R,{"jsonrpc":"2.0","id":1,"method":m,"params":p})
def sigs(a,pages):
    out=[];b=None
    for _ in range(pages):
        o={"limit":1000}; 
        if b:o["before"]=b
        r=rpc("getSignaturesForAddress",[a,o]).get("result")
        if not r: print("sig stop",a[:4],len(out)); break
        out+=r;b=r[-1]["signature"]
    return out
p=sigs(P,12); t=sigs(T,6)
for n,x in (("prog",p),("treas",t)): print("SIG",n,len(x),"hours",(x[0]["blockTime"]-x[-1]["blockTime"])/3600 if x else 0)
ps={x["signature"] for x in p}; both=[x for x in t if x["signature"] in ps and not x["err"]]
print("BOTH",len(both),"over hours",(both[0]["blockTime"]-both[-1]["blockTime"])/3600 if both else 0,"429s",N)
c=collections.Counter(); seen=set(); t0=time.time()
for x in both[:60]:
    d=rpc("getTransaction",[x["signature"],{"encoding":"jsonParsed","maxSupportedTransactionVersion":1,"commitment":"confirmed"}]).get("result")
    if not d: c["fail"]+=1; continue
    m=d["meta"]; I=[l.split("Instruction: ")[1] for l in m["logMessages"] if "Instruction: " in l]; k=next((i for i in I if re.match("Buy|Accept",i)),str(I[:2])); c[k]+=1
    if k not in seen:
        seen.add(k)
        bal=collections.defaultdict(float)
        for s,l in ((-1,m["preTokenBalances"]),(1,m["postTokenBalances"])):
            for b in l: bal[(b["mint"][:6],(b.get("owner") or "")[:6])]+=s*(b["uiTokenAmount"]["uiAmount"] or 0)
        ix=[i for i in d["transaction"]["message"]["instructions"] if i["programId"]==P] or [i for z in m["innerInstructions"] for i in z["instructions"] if i["programId"]==P]
        acc=ix[0]["accounts"] if ix else []
        print("TX",k,{a:round(v,3) for a,v in bal.items() if v},"n_ix",len(ix))
        for i,a in enumerate(acc[:14]):
            q=req(f"https://api.collectorcrypt.com/cards/publicNft/{a}")
            if q and "itemName" in q: print("   card at",i,json.dumps({z:q.get(z) for z in("itemName","grade","gradingCompany","year","nftAddress")}))
print("COUNTS",c,"429s",N,"secs",time.time()-t0)
