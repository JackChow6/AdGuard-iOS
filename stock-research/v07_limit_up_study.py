"""V0.7 limit-up continuation event study; sampled main-board non-ST stocks only.
Point-in-time features; no selection by future winners. Daily data cannot prove fills.
No exact historical limit metadata, industry membership, or seal-order snapshots.
"""
import csv,json,math,pathlib,statistics,collections
from decimal import Decimal,ROUND_HALF_UP
P=pathlib.Path("stock-history")
O=pathlib.Path("stock-limit-study")
O.mkdir(exist_ok=True)
def read(p):
    with p.open(encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))
def limit(pc,rate):
    return float((Decimal(pc)*Decimal(rate)).quantize(Decimal(".01"),rounding=ROUND_HALF_UP))
def finite(*a):return all(math.isfinite(v) for v in a)
def load(code,cal):
    out={};bad=collections.Counter()
    for r in read(P/(code+".csv")):
        d=r["date"]
        if d not in cal:continue
        if d in out:out[d]=None;bad["duplicate"]+=1;continue
        out[d]=None
        try:
            if r["code"]!=code or r["adjustflag"]!="3":raise ValueError("metadata")
            if r["tradestatus"]!="1" or r["isST"]!="0":raise ValueError("inactive_or_ST")
            o,h,l,c,pc,v,a,t=[float(r[k]) for k in ("open","high","low","close","preclose","volume","amount","turn")]
            if not finite(o,h,l,c,pc,v,a,t) or min(o,h,l,c,pc,v,a)<=0 or t<0 or h<max(o,c) or l>min(o,c):raise ValueError("invalid_values")
            up=limit(r["preclose"],"1.10");dn=limit(r["preclose"],".90")
            if h>up+.005 or l<dn-.005 or dn<=0:raise ValueError("inferred_limit_mismatch")
            out[d]=dict(o=o,h=h,l=l,c=c,pc=pc,v=v,a=a,t=t,up=up,dn=dn,board=abs(c-up)<.005,touch=abs(h-up)<.005)
        except (ValueError,KeyError,ArithmeticError) as e:bad[str(e)]+=1
    return out,bad
def continuous(a,b):
    return a is not None and b is not None and abs(a["c"]-b["pc"])<.011
def bucket(v,cuts,labels):
    return next((label for cut,label in zip(cuts,labels) if v<cut),labels[-1])
def features(hist,streak,breadth):
    x=hist[-1];past=hist[:-1]
    vr=x["v"]/statistics.mean(q["v"] for q in past[-5:])
    ret=x["c"]/hist[-21]["c"]-1
    prior_ret=past[-1]["c"]/hist[-21]["c"]-1
    return {"all":"all","volume_ratio":bucket(vr,[.8,1.2,2,4],["<0.8","0.8-1.2","1.2-2","2-4",">=4"]),
        "turnover_pct":bucket(x["t"],[3,8,15],["<3","3-8","8-15",">=15"]),
        "prior_19d_gain":bucket(prior_ret,[-.05,.05,.15,.3],["<-5%","-5%~5%","5%~15%","15%~30%",">=30%"]),
        "close_vs_prior_high": "breakout" if x["c"]>=max(q["h"] for q in past) else "below_high",
        "board_shape":("one_price" if abs(x["h"]-x["l"])<.005 else "open_at_limit" if x["o"]>=x["up"]-.005 else "intraday_limit") if streak else ("touched_failed" if x["touch"] else "not_touched"),
        "sample_breadth":bucket(breadth,[.4,.6],["<40%","40-60%",">=60%"])}
def blank():return dict(events=0,known_next=0,next_board=0,next_gap=[],entry_open_blocked=0,entry_eligible=0,known_t1_exit=0,t1_exit_blocked=0,t1_returns=[],unknown_next=0)
def add(s,cur,nxt,after):
    s["events"]+=1
    if not continuous(cur,nxt):
        s["unknown_next"]+=1;return
    s["known_next"]+=1;s["next_board"]+=int(nxt["board"])
    s["next_gap"].append(nxt["o"]/cur["c"]-1)
    if nxt["o"]>=nxt["up"]-.005 or nxt["o"]<=nxt["dn"]+.005:
        s["entry_open_blocked"]+=1;return
    s["entry_eligible"]+=1
    if not continuous(nxt,after):return
    s["known_t1_exit"]+=1
    if after["o"]<=after["dn"]+.005:
        s["t1_exit_blocked"]+=1;return
    # Hypothetical next-open buy, following-session open sell, T+1.
    # Fees/slippage illustrative; lot size, actual order execution not modeled.
    buy=nxt["o"]*1.001;sell=after["o"]*.999
    cost=buy*(1+.00031);net=sell*(1-.00081)
    s["t1_returns"].append(net/cost-1)
def pct(a,b):return round(100*a/b,4) if b else None
def mean(a):return round(100*statistics.mean(a),4) if a else None
def finish(key,s):
    year,stage,factor,group=key
    return dict(year=year,stage=stage,factor=factor,group=group,events=s["events"],known_next=s["known_next"],unknown_next=s["unknown_next"],next_board=s["next_board"],promotion_pct=pct(s["next_board"],s["known_next"]),mean_next_open_gap_pct=mean(s["next_gap"]),entry_open_blocked=s["entry_open_blocked"],entry_eligible=s["entry_eligible"],known_t1_exit=s["known_t1_exit"],t1_exit_blocked=s["t1_exit_blocked"],valid_t1_return=len(s["t1_returns"]),mean_hypothetical_t1_return_pct=mean(s["t1_returns"]),positive_t1_pct=pct(sum(x>0 for x in s["t1_returns"]),len(s["t1_returns"])))
def main():
    cal=sorted({r["calendar_date"] for r in read(P/"calendar_raw.csv") if r["is_trading_day"]=="1"})
    assert cal[-1]=="2026-12-14"
    codes=sorted({r["code"] for r in read(P/"sample.csv")})
    selected=[c for c in codes if c.startswith(("sh.60","sz.00"))]
    data={};bad=collections.Counter()
    for c in selected:
        rows,errors=load(c,set(cal));data[c]=rows;bad.update(errors)
    breadth={}
    for d in cal:
        rows=[p[d] for p in data.values() if p.get(d) is not None]
        if len(rows)>=100:breadth[d]=sum(r["c"]>r["pc"] for r in rows)/len(rows)
    agg=collections.defaultdict(blank)
    sequence=collections.Counter()
    for code,prices in data.items():
        hist=[];streak=0;anchored=False
        for j,d in enumerate(cal):
            x=prices.get(d)
            if x is None or (hist and not continuous(hist[-1],x)):
                hist=[];streak=0;anchored=False
            if x is None:continue
            hist.append(x)
            if x["board"]:streak+=1
            else:streak=0;anchored=True
            if len(hist)>21:hist=hist[-21:]
            if not anchored or len(hist)<21 or d<"2025-01-02" or d not in breadth:continue
            stage="PREBOARD" if streak==0 else "FIRST" if streak==1 else "SECOND" if streak==2 else "THIRD" if streak==3 else "FOURTH_PLUS"
            # Non-board days form the denominator for first-board probability.
            # Streak starts only after observed non-board; no unobserved initial chain.
            if j+1>=len(cal):continue
            nxt=prices.get(cal[j+1]);after=prices.get(cal[j+2]) if j+2<len(cal) else None
            sequence[(d[:4],stage)]+=1
            for factor,group in features(hist,streak,breadth[d]).items():
                add(agg[(d[:4],stage,factor,group)],x,nxt,after)
    rows=[finish(k,v) for k,v in sorted(agg.items())]
    report={"sample_requested":len(codes),"main_board_sample":len(selected),"sessions":len(cal),"valid_bars":sum(sum(v is not None for v in p.values()) for p in data.values()),"invalid_bars":dict(bad),"method":"inferred 10% daily limits; non-ST main board only; 21-session contiguous history; event study, not portfolio ROI; unknown outcomes and limit-blocked orders reported; no historical industry, seal time, or fund data"}
    (O/"coverage.json").write_text(json.dumps(report,indent=2))
    (O/"summary.json").write_text(json.dumps([r for r in rows if r["factor"]=="all"],indent=2))
    if rows:
        with (O/"feature_groups.csv").open("w",encoding="utf-8",newline="") as f:w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    print("LIMIT_COVERAGE",json.dumps(report),flush=True)
    for r in rows:
        if r["factor"]=="all":print("LIMIT_STAGE",json.dumps(r),flush=True)
        elif r["stage"] in ("FIRST","SECOND") and r["known_next"]>=30:print("LIMIT_FEATURE",json.dumps(r),flush=True)
def test():
    assert limit("10.05","1.10")==11.06
    a=dict(c=10);b=dict(pc=10,o=11,up=11,dn=9,c=11,board=True)
    s=blank();add(s,a,b,None)
    assert s["next_board"]==1 and s["entry_open_blocked"]==1 and not s["t1_returns"]
    s=blank();add(s,a,dict(b,o=10.5),dict(pc=11,o=10,dn=9.9))
    assert s["entry_eligible"]==1 and len(s["t1_returns"])==1 and s["t1_returns"][0]<0
    s=blank();add(s,a,None,None);assert s["unknown_next"]==1
    print("4 limit-up study checks passed")
if __name__=="__main__":
    import sys
    if "--selftest" in sys.argv:test()
    else:main()
