import json,time,urllib.request,urllib.error,collections,re
P="CcmRKTuZCGJBWQwMHvDYApBRvSZNHqGJXkznqpDTSQUr"
def req(u,d=None):
    r=urllib.request.Request(u,data=json.dumps(d).encode() if d else None,headers={"User-Agent":"cc-paper-bot/1.0","Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(r,timeout=30) as x: return json.load(x)
    except urllib.error.HTTPError as e: return {"ERR":e.code,"b":e.read()[:200].decode("utf8","replace")}
    except Exception as e: return {"ERR":str(e)}
a=req("https://api-mainnet.magiceden.dev/v2/collections/collector_crypt/activities?limit=1000")
if isinstance(a,list) and a:
    print("ME",len(a),collections.Counter(x.get("type") for x in a)); print("ME span",a[0].get("blockTime"),a[-1].get("blockTime"))
    print("ME sale",json.dumps(next((x for x in a if x.get("type")=="buyNow"),None))[:700])
else: print("ME",a)
R="https://api.mainnet-beta.solana.com"
s=req(R,{"jsonrpc":"2.0","id":1,"method":"getSignaturesForAddress","params":[P,{"limit":1000}]})
r=s.get("result"); print("RPC", len(r) if r else s)
bal=lambda m,k:json.dumps([[b["mint"],b.get("owner"),b["uiTokenAmount"]["uiAmount"],b["accountIndex"]] for b in m[k]])
if r:
    print("hours covered",(r[0]["blockTime"]-r[-1]["blockTime"])/3600,"failed",sum(1 for x in r if x["err"]))
    c=collections.Counter(); shown=0; errs=0; t0=time.time(); n=0
    for x in [x for x in r if not x["err"]][:250]:
        t=req(R,{"jsonrpc":"2.0","id":1,"method":"getTransaction","params":[x["signature"],{"encoding":"jsonParsed","maxSupportedTransactionVersion":0,"commitment":"confirmed"}]}); n+=1
        if not t.get("result"):
            errs+=1
            if errs<4: print("err",str(t)[:200])
            time.sleep(2); continue
        m=t["result"]["meta"]; I=[l.split("Instruction: ")[1] for l in m["logMessages"] if "Instruction: " in l]
        k=[i for i in I if re.match("Buy|AcceptOffer|List|Cancel|Make|Deposit|Withdraw|Update",i)]; c[tuple(k[:3])]+=1
        if k and re.match("Buy|Accept",k[0]) and shown<4:
            shown+=1; print("SALE",k,bal(m,"preTokenBalances"),"=>",bal(m,"postTokenBalances"))
            print(" ix",[(i.get("data","")[:30],i.get("accounts")) for i in t["result"]["transaction"]["message"]["instructions"] if i["programId"]==P])
        time.sleep(.27)
    print("COUNTS",c.most_common(20),"errs",errs,"of",n,"secs",time.time()-t0)
