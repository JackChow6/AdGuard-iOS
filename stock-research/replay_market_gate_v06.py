"""Preliminary daily replay of V0.5 START/PULLBACK rules, no actual trading.
Raw BaoStock data; inferred price limits, corporate-action-free subset selected ex post.
Not a validated investment strategy or an unbiased final backtest.
"""
import csv, json, math, pathlib, collections, statistics
from decimal import Decimal, ROUND_HALF_UP
P=pathlib.Path("stock-history")
O=pathlib.Path("stock-regime-results")
O.mkdir(exist_ok=True)
def read(p):
    with p.open(encoding="utf-8-sig",newline="") as f: return list(csv.DictReader(f))
def price(x): return float(x.quantize(Decimal("0.01"),rounding=ROUND_HALF_UP))
cal=sorted(r["calendar_date"] for r in read(P/"calendar_raw.csv") if r["is_trading_day"]=="1")
assert len(cal)==len(set(cal)) and cal[-1]=="2026-12-14"
sample=[r["code"] for r in read(P/"sample.csv")]
assert len(sample)==len(set(sample))==550
data=collections.defaultdict(dict)
excluded=collections.Counter()
included=[]
for code in sample:
    try:
        raw=read(P/(code+".csv"))
        rows=[]; prev=None; dates=set()
        for r in raw:
            d=r["date"]
            if d not in cal or d in dates or r["code"]!=code or r["adjustflag"]!="3": raise ValueError("invalid date/code/adjustment")
            dates.add(d)
            if r["tradestatus"]=="0": continue
            if r["tradestatus"]!="1" or r["isST"] not in ("0","1"): raise ValueError("unknown status")
            op,hi,lo,cl,vol,amt,pc=[float(r[k]) for k in ("open","high","low","close","volume","amount","preclose")]
            if not all(math.isfinite(v) and v>0 for v in (op,hi,lo,cl,vol,amt,pc)) or hi<max(op,cl) or lo>min(op,cl): raise ValueError("invalid OHLCV")
            if prev is not None and abs(pc-prev)>.011: raise ValueError("possible corporate action or missing trade")
            prev=cl
            rate=Decimal(".20") if code.startswith("sz.30") else Decimal(".05") if r["isST"]=="1" else Decimal(".10")
            pre=Decimal(r["preclose"]);up=price(pre*(1+rate));down=price(pre*(1-rate))
            if hi>up+.011 or lo<down-.011 or down<=0: raise ValueError("inferred limits incompatible")
            # ST bars may be included in lookback but not eligible for entries.
            rows.append((d,dict(o=op,h=hi,l=lo,c=cl,v=vol,a=amt,up=up,down=down,ok=r["isST"]=="0")))
        if len(rows)<100 or rows[0][0]>"2024-11-15" or rows[-1][0]<"2026-12-01": raise ValueError("insufficient span")
        if [d for d,_ in rows]!=sorted(d for d,_ in rows): raise ValueError("out of order")
        included.append(code)
        for d,r in rows: data[d][code]=r
    except (OSError,KeyError,ValueError,ArithmeticError) as e: excluded[str(e)]+=1
coverage=dict(requested=len(sample),included=len(included),excluded=dict(excluded),sessions=len(cal),bars=sum(map(len,data.values())),method="ex-post exclusion of possible corporate actions or irregular data; inferred limits; not point-in-time unbiased")
(O/"coverage.json").write_text(json.dumps(coverage,indent=2))
print("COVERAGE",json.dumps(coverage),flush=True)
if not included: raise RuntimeError("No eligible datasets")
# Breadth and equal-weight sample return use all observed valid rows, not
# the ex-post filtered execution universe. This is a sample proxy, not an index.
market_rows=collections.defaultdict(list)
for code in sample:
    seen=set()
    for row in read(P/(code+".csv")):
        try:
            d=row["date"]
            if d not in cal or d in seen or row["code"]!=code: continue
            seen.add(d)
            if row["tradestatus"]!="1" or row["isST"]!="0": continue
            ret=float(row["pctChg"])/100
            if not math.isfinite(ret) or abs(ret)>.30: continue
            market_rows[d].append(ret)
        except (ValueError,KeyError,TypeError): continue
gates={}
market_log=[]
for j,d in enumerate(cal):
    rr=market_rows[d]
    n=len(rr)
    b=sum(x>0 for x in rr)/n if n>=400 else None
    ret=statistics.mean(rr) if n>=400 else None
    market_log.append(dict(date=d,n=n,breadth=b,ret=ret))
    window=market_log[-5:]
    valid=len(window)==5 and all(x["ret"] is not None for x in window)
    gates[d]=bool(valid and b>=.50 and statistics.mean(x["breadth"] for x in window[-3:])>=.48 and math.prod(1+x["ret"] for x in window)>1)
with (O/"market_proxy.csv").open("w",newline="") as f:
    w=csv.DictWriter(f,fieldnames=["date","n","breadth","ret","gate"]);w.writeheader()
    w.writerows(dict(x,gate=gates[x["date"]]) for x in market_log)
print("GATE_COVERAGE",json.dumps({"sessions":len(cal),"allowed":sum(gates.values()),"min_valid_rows":400,"proxy":"equal weight observed sample return; not actual index"}),flush=True)
def avg(b,k): return sum(b[i][k] for i in range(len(b)))/len(b)
def signals(b):
    if len(b)<26: return {}
    x,p=b[-1],b[-2]; a=sum(max(b[i]["h"]-b[i]["l"],abs(b[i]["h"]-b[i-1]["c"]),abs(b[i]["l"]-b[i-1]["c"])) for i in range(len(b)-14,len(b)))/14
    v=x["v"]/avg(b[-11:-1],"v"); m10=avg(b[-10:],"c");m20=avg(b[-20:],"c")
    ceiling=max(q["h"] for q in b[-11:-1]);rg=ceiling/min(q["l"] for q in b[-11:-1])-1
    r20=x["c"]/b[-21]["c"]-1;chg=x["c"]/p["c"]-1
    if not(a>0 and a/x["c"]<=.08 and x["a"]>=30_000_000 and chg>0 and x["c"]>=x["o"] and x["c"]<=m20+3*a): return {}
    hits={}
    if rg<=.12 and r20<=.18 and ceiling<x["c"]<=ceiling+a*.8 and 1.2<=v<=4:
        hits["START"]=(60+min(15,(.12-rg)*100)+min(15,v*5)+max(0,10-(x["c"]-ceiling)/a*10),a)
    past=max(q["h"] for q in b[-11:-3]);dip=min(q["l"] for q in b[-4:-1])
    if r20>=.05 and m10>m20 and p["c"]<past and m20-a<=dip<=m10+a*.5 and avg(b[-4:-1],"v")<avg(b[-11:-4],"v") and x["c"]>p["h"] and v>=1:
        hits["PULLBACK"]=(65+min(15,r20*100)+min(10,v*4)+max(0,10-abs(x["c"]-m10)/a*3),a)
    return hits
def fee(v,sell=False):return max(5,v*.0003)+v*.00001+(v*.0005 if sell else 0)
def run(start,end,kind,cap=10000,use_gate=False):
    cash=eq=peak=cap;dd=0;pos={};hist=collections.defaultdict(list);pending=[];trades=[];curve=[];profits=[]
    buys=blocked=stale=n_signals=0
    for j,d in enumerate(cal):
        if d>end: break
        today=data.get(d,{}); active=d>=start
        if active:
            sold=set()
            for c,p in sorted(list(pos.items())):
                if not p["exit"] or j<=p["j"]: continue
                r=today.get(c)
                if not r or r["o"]<=r["down"]+.005:blocked+=1;continue
                px=max(r["down"],r["o"]*.999);net=p["q"]*px-fee(p["q"]*px,True)
                profit=net-p["cost"];cash+=net;profits.append(profit);del pos[c];sold.add(c)
                trades.append((d,c,"SELL",p["q"],px,profit))
            for score,c,a in pending:
                if len(pos)>=2 or c in pos or c in sold: continue
                r=today.get(c)
                if not r or not r["ok"] or r["o"]>=r["up"]-.005:blocked+=1;continue
                px=min(r["up"],r["o"]*1.001);budget=min(cash,cap*.3)
                q=int(budget//(px*100))*100
                while q>0 and q*px+fee(q*px)>budget:q-=100
                if q<=0:blocked+=1;continue
                cost=q*px+fee(q*px);cash-=cost;buys+=1
                pos[c]=dict(q=q,j=j,entry=px,cost=cost,risk=max(px*.02,min(px*.05,a*1.5)),mark=px,exit=False)
                trades.append((d,c,"BUY",q,px,0))
            pending=[];eq=cash;missing=False
            for c,p in pos.items():
                r=today.get(c)
                if r:
                    p["mark"]=r["c"]
                    if p["mark"]<=p["entry"]-p["risk"] or p["mark"]>=p["entry"]+2*p["risk"] or j-p["j"]>=4:p["exit"]=True
                else:missing=True
                val=p["q"]*p["mark"];eq+=val-fee(val,True)
            stale+=int(missing);peak=max(peak,eq);dd=max(dd,1-eq/peak);curve.append((d,eq,missing))
        for c,r in sorted(today.items()):
            b=hist[c];b.append(r)
            if len(b)>26:del b[0]
            if not active or not r["ok"] or c in pos or (use_gate and not gates[d]):continue
            h=signals(b);choices=[v for k,v in h.items() if kind=="COMBINED" or kind==k]
            if choices:
                s,a=max(choices);pending.append((s,c,a));n_signals+=1
        pending.sort(key=lambda x:(-x[0],x[1]))
    wins=[p for p in profits if p>0];loss=[-p for p in profits if p<=0]
    elapsed=len(curve)
    metrics=dict(strategy=kind,market_gate=use_gate,start=start,end=end,signals=n_signals,buys=buys,closed=len(profits),wins=len(wins),win_rate_pct=100*len(wins)/len(profits) if profits else None,return_pct=100*(eq/cap-1),annualized_pct=100*((eq/cap)**(252/elapsed)-1) if elapsed and eq>0 else None,max_drawdown_pct=100*dd,profit_factor=sum(wins)/sum(loss) if sum(loss)>0 else None,avg_win_loss=statistics.mean(wins)/statistics.mean(loss) if wins and loss and sum(loss)>0 else None,open=len(pos),blocked=blocked,stale_days=stale,end_equity=eq)
    prefix=start+"-"+kind+("-GATED" if use_gate else "-BASE")
    for suffix,header,rows in [("equity",["date","equity","stale"],curve),("trades",["date","code","side","qty","price","profit"],trades)]:
        with (O/(prefix+"-"+suffix+".csv")).open("w",newline="") as f:w=csv.writer(f);w.writerow(header);w.writerows(rows)
    return metrics
results=[]
for start,end in [("2025-01-02","2025-12-31"),("2026-01-01","2026-12-14")]:
    for kind in ("START","PULLBACK","COMBINED"):
        for use_gate in (False,True):
            m=run(start,end,kind,use_gate=use_gate);results.append(m);print("RESULT",json.dumps(m),flush=True)
(O/"summary.json").write_text(json.dumps(results,indent=2))
with (O/"summary.csv").open("w",newline="") as f:
    w=csv.DictWriter(f,fieldnames=list(results[0]));w.writeheader();w.writerows(results)
