"""V0.6 research-only capital-flow ranking. No broker orders.
All rows are finalized daily observations, usable only next trading session.
Flow ratios are percentage points, not fractions. Never substitute OHLCV for flow.
"""
import argparse, datetime as dt, json, math, os, re, statistics, sys
from urllib.request import Request, urlopen
from urllib.parse import urlencode

def number(x):
    if isinstance(x,bool): raise ValueError("boolean")
    v=float(x)
    if not math.isfinite(v): raise ValueError("non-finite")
    return v

def clip(x,low=0,high=1): return max(low,min(high,x))

def parse_flow(payload,code,date):
    if payload.get("code")!=0: raise ValueError("API rejected request")
    data=payload.get("data") or {}
    if str(data.get("code","")).zfill(6)!=code: raise ValueError("code mismatch")
    rows=[r for r in data.get("items",[]) if r.get("日期")==date]
    if len(rows)!=1: raise ValueError("missing/duplicate requested date")
    r=rows[0]
    ratio=number(r["主力净流入-净占比"])
    amount=number(r["主力净流入-净额"])
    if abs(ratio)>100 or ratio*amount<0: raise ValueError("invalid flow")
    return {"date":date,"code":code,"flow_pct":ratio,"flow_amount":amount}

def market_gate(m):
    # Breadth is a fraction. Return fields are percentage points.
    b=[number(v) for v in m["breadth3"]]
    if len(b)!=3 or any(not 0<=v<=1 for v in b): raise ValueError("breadth")
    return b[-1]>=.50 and statistics.mean(b)>=.48 and number(m["index_ret5"])>0

def rank(snapshot):
    # Inputs must be a point-in-time universe, market data and effective-dated sector membership.
    # Data pipeline must verify publication timestamps and source provenance.
    day=snapshot["as_of"]; dates=snapshot["last5"]
    if len(dates)!=5 or dates!=sorted(set(dates)) or dates[-1]!=day: raise ValueError("session dates")
    for d in dates: dt.date.fromisoformat(d)
    if snapshot.get("finalized") is not True: raise ValueError("unfinalized snapshot")
    if snapshot["market"]["date"]!=day: raise ValueError("stale market")
    if not market_gate(snapshot["market"]): return {"status":"market_blocked","candidates":[]}
    result=[]; rejected=[]
    for s in snapshot["stocks"]:
        code=s["code"]
        try:
            if not re.fullmatch(r"\d{6}",code): raise ValueError("stock code")
            if s["date"]!=day or s.get("tradable") is not True or s.get("st") is not False: raise ValueError("status")
            sector=s["sector"]
            if sector["date"]!=day or sector.get("membership_point_in_time") is not True: raise ValueError("sector history")
            rows=s["flow"]
            if [r["date"] for r in rows]!=dates or any(r["code"]!=code for r in rows): raise ValueError("flow dates/code")
            f=[number(r["flow_pct"]) for r in rows]
            if any(abs(x)>100 for x in f): raise ValueError("flow ratio")
            recent=statistics.mean(f[-3:]); accel=recent-statistics.mean(f[:2])
            price_ret=number(s["ret1"]);ret5=number(s["ret5"]);sec=number(sector["ret5"])
            market=number(snapshot["market"]["index_ret5"]);amt=number(s["amount"]);px=number(s["close"])
            if px<=0 or amt<50_000_000: raise ValueError("liquidity")
            if f[-1]<=0 or recent<=0 or sum(v>0 for v in f)<3: raise ValueError("no persistent flow")
            if sec<=market or ret5<=sec: raise ValueError("relative weakness")
            if not -2<=price_ret<=5: raise ValueError("price extension")
            if ret5>15: raise ValueError("five-day extension")
            parts={"flow":30*clip(recent/8),"persistence":25*(.6*sum(v>0 for v in f)/5+.4*clip(accel/5)),
                   "sector":20*clip((sec-market)/6),"relative":15*clip((ret5-sec)/6),
                   "price_flow":10*clip(1-abs(price_ret-1)/4)}
            score=sum(parts.values())
            if score>=60: result.append({"code":code,"score":round(score,2),"parts":parts,"signal":"RESEARCH_NEXT_SESSION"})
        except (ValueError,TypeError,KeyError,OverflowError) as e: rejected.append({"code":code,"reason":str(e)})
    result.sort(key=lambda r:(-r["score"],r["code"]))
    return {"status":"research_only","as_of":day,"candidates":result[:3],"eligible":len(result),"rejected":rejected}

def probe(code,date):
    if not re.fullmatch(r"\d{6}",code): raise ValueError("invalid code")
    dt.date.fromisoformat(date)
    key=os.environ.get("KLINE_API_KEY")
    if not key: raise ValueError("KLINE_API_KEY not configured")
    req=Request("https://klineapi.com/v1/finance/stock_fund_flow?"+urlencode({"code":code,"date":date}),headers={"X-API-Key":key,"Accept":"application/json"})
    try:
        with urlopen(req,timeout=20) as r: payload=json.load(r)
    except Exception as e: raise ValueError("request failed: "+type(e).__name__) from None
    return parse_flow(payload,code,date)

def selftest():
    import copy
    dates=["2025-01-02","2025-01-03","2025-01-06","2025-01-07","2025-01-08"];d=dates[-1]
    s={"as_of":d,"last5":dates,"finalized":True,"market":{"date":d,"breadth3":[.55,.58,.6],"index_ret5":1},
       "stocks":[{"code":"600000","date":d,"tradable":True,"st":False,"ret1":1,"ret5":11,"amount":100000000,"close":10,
          "sector":{"date":d,"membership_point_in_time":True,"ret5":6},
          "flow":[{"code":"600000","date":x,"flow_pct":v} for x,v in zip(dates,[1,2,8,9,10])]}]}
    assert len(rank(s)["candidates"])==1
    a=copy.deepcopy(s);a["market"]["breadth3"]=[.2,.3,.4];assert rank(a)["status"]=="market_blocked"
    a=copy.deepcopy(s);a["stocks"][0]["flow"].pop();assert not rank(a)["candidates"]
    a=copy.deepcopy(s);a["stocks"][0]["sector"]["membership_point_in_time"]=False;assert not rank(a)["candidates"]
    a=copy.deepcopy(s);a["stocks"][0]["ret1"]=9;assert not rank(a)["candidates"]
    a=copy.deepcopy(s);a["stocks"][0]["st"]=True;assert not rank(a)["candidates"]
    a=copy.deepcopy(s);a["stocks"][0]["flow"][-1]["flow_pct"]=float("nan");assert not rank(a)["candidates"]
    a=copy.deepcopy(s);a["stocks"][0]["flow"][-1]["date"]="2025-01-09";assert not rank(a)["candidates"]
    p={"code":0,"data":{"code":"600000","items":[{"日期":d,"主力净流入-净占比":3.2,"主力净流入-净额":10000}]}}
    assert parse_flow(p,"600000",d)["flow_pct"]==3.2
    try: parse_flow(p,"600000","2025-01-09")
    except ValueError: pass
    else: raise AssertionError("date mismatch accepted")
    print("10 capital-flow research checks passed")

if __name__=="__main__":
    ap=argparse.ArgumentParser();sub=ap.add_subparsers(dest="cmd",required=True)
    sub.add_parser("selftest");p=sub.add_parser("rank");p.add_argument("snapshot");p=sub.add_parser("probe");p.add_argument("code");p.add_argument("date")
    a=ap.parse_args()
    try:
        if a.cmd=="selftest":selftest()
        elif a.cmd=="rank":
            with open(a.snapshot,encoding="utf-8") as f: print(json.dumps(rank(json.load(f)),ensure_ascii=False,indent=2))
        else:print(json.dumps(probe(a.code,a.date),ensure_ascii=False))
    except (ValueError,KeyError,TypeError) as e:sys.exit(str(e))
