"""V0.9.2 fixed-rule broken-board rebound and second-wave event study.
All signals formed at close; next open entry. No future-selected winners.
Development and stock holdout are retrospective; not a new blind validation.
"""
import collections,json,pathlib,statistics,sys
import v07_limit_up_study as base
from v071_limit_rank import fee
from v091_acceptance import check
P=pathlib.Path("stock-history");H=pathlib.Path("stock-holdout")
O=pathlib.Path("stock-rebound-report");O.mkdir(exist_ok=True)
def signals(p,cal):
    prev=None;streak=0;anchor=False;peak=0;episode=None
    for j,d in enumerate(cal):
        r=p.get(d)
        if r is None or not base.continuous(prev,r):
            streak=0;anchor=False;peak=0;episode=None
        if r is None:prev=None;continue
        if r["board"]:
            if streak==0:peak=r["h"]
            else:peak=max(peak,r["h"])
            streak+=1
        else:
            if anchor and streak>=2:
                episode=dict(j=j,peak=peak,break_high=r["h"],low=r["l"],used=set())
                yield j,"BREAK_ALL"
                if r["c"]<r["pc"] and r["c"]>r["dn"]+.005:
                    yield j,"BREAK_PULLBACK"
            streak=0;anchor=True
        if episode is not None:
            age=j-episode["j"]
            if age>15:episode=None
            elif age>0:
                e=episode
                # Compare today's close only against levels known earlier.
                if age<=5 and r["c"]>e["break_high"] and r["c"]>r["pc"] and "RECLAIM" not in e["used"]:
                    e["used"].add("RECLAIM");yield j,"RECLAIM"
                if 3<=age<=15 and e["low"]<=e["peak"]*.95 and prev is not None and prev["c"]<=e["peak"] and r["c"]>e["peak"] and "SECOND_WAVE" not in e["used"]:
                    e["used"].add("SECOND_WAVE");yield j,"SECOND_WAVE"
                e["low"]=min(e["low"],r["l"])
        prev=r
def trade(p,cal,j,hold):
    if j+1>=len(cal):return "unknown_entry",None,0
    x=p.get(cal[j]);n=p.get(cal[j+1])
    if not base.continuous(x,n):return "unknown_entry",None,0
    if n["o"]>=n["up"]-.005 or n["o"]<=n["dn"]+.005:return "blocked_entry",None,0
    buy=min(n["up"],n["o"]*1.001);q=int(3000//(100*buy))*100
    while q>0 and q*buy+fee(q*buy)>3000:q-=100
    if not q:return "unaffordable",None,0
    cost=q*buy+fee(q*buy);prev=n;delay=0
    for k in range(j+2,len(cal)):
        r=p.get(cal[k])
        if not base.continuous(prev,r):return "unresolved_exit",None,delay
        if k>=j+1+hold:
            if r["o"]>r["dn"]+.005:
                sell=max(r["dn"],r["o"]*.999)
                return "closed",(q*sell-fee(q*sell,True))/cost-1,delay
            delay+=1
        prev=r
    return "unresolved_exit",None,delay
def study(name,data,cal,years):
    groups=collections.defaultdict(list)
    for c,p in data.items():
        for j,rule in signals(p,cal):
            y=cal[j][:4]
            if y in years and cal[j]>="2025-01-02":
                groups[y,rule].append((c,j))
    results=[]
    for (y,rule),events in sorted(groups.items()):
        # Restrict exits to the same evaluation year; unresolved still counted.
        yc=[d for d in cal if d[:4]<=y]
        for h in (1,3,5):
            counts=collections.Counter();v=[];delay=0
            for c,j in events:
                s,r,d=trade(data[c],yc,j,h);counts[s]+=1;delay+=d
                if r is not None:v.append(r)
            out=dict(sample=name,year=y,rule=rule,hold=h,events=len(events),days=len({j for c,j in events}),executions=dict(counts),delayed_sessions=delay,
                mean_closed_pct=100*statistics.mean(v) if v else None,win_pct=100*sum(x>0 for x in v)/len(v) if v else None,
                stress_opportunity_pct=100*(sum(v)-counts["unresolved_exit"])/len(events))
            results.append(out);print("REBOUND_RESULT",json.dumps(out),flush=True)
    return results
def main():
    cal=sorted({r["calendar_date"] for r in base.read(P/"calendar_raw.csv") if r["is_trading_day"]=="1" and r["calendar_date"]<="2026-12-14"})
    old=[r["code"] for r in base.read(P/"sample.csv") if r["code"].startswith(("sh.60","sz.00"))]
    new=json.loads((H/"sample.json").read_text());assert not set(old)&set(new)
    base.P=P;dev={c:base.load(c,set(cal))[0] for c in old}
    base.P=H;val={c:base.load(c,set(cal))[0] for c in new if (H/(c+".csv")).exists()}
    assert len(dev)==389 and len(val)==198
    results=study("development",dev,cal,{"2025","2026"})+study("disjoint_stocks",val,cal,{"2026"})
    # Require every cohort to have 30 closed trades and positive net/stress.
    # Exploratory screen only; all results remain visible, no blind claim.
    candidates=[]
    for rule in ("BREAK_ALL","BREAK_PULLBACK","RECLAIM","SECOND_WAVE"):
        for h in (1,3,5):
            a=[x for x in results if x["rule"]==rule and x["hold"]==h]
            if len(a)==3 and all(x["executions"].get("closed",0)>=30 and x["mean_closed_pct"]>0 and x["stress_opportunity_pct"]>0 for x in a):candidates.append(dict(rule=rule,hold=h))
    report=dict(results=results,exploratory_candidates=candidates,live_approved=False,method="close signal; next open, 3000 CNY lot and fees; 1/3/5 session hold; delayed down-limit exits; unresolved exits stress -100%; independent trades, overlapping signals not portfolio ROI; inferred limits; same past time periods; no exact fills or corporate action settlement")
    (O/"summary.json").write_text(json.dumps(report,indent=2));print("REBOUND_CANDIDATES",json.dumps(candidates),flush=True)
    gate=check(json.loads(pathlib.Path("stock-holdout-report/summary.json").read_text()))
    (O/"prior_model_acceptance.json").write_text(json.dumps(gate,indent=2));print("PRIOR_GATE",json.dumps({"eligible":gate["eligible_for_next_research"],"passed":sum(x["passed"] for x in gate["results"]),"total":len(gate["results"])}),flush=True)
def test():
    ds=list("abcdefg")
    p={}
    prev=10
    for d,c,board in zip(ds,[10,11,12.1,11.5,11.6,12.2,12.4],[False,True,True,False,False,False,False]):
        p[d]=dict(pc=prev,o=c,h=c,l=c,c=c,board=board,up=prev*1.1,dn=prev*.9);prev=c
    a=list(signals(p,ds));assert (3,"BREAK_ALL") in a and (3,"BREAK_PULLBACK") in a
    assert (4,"RECLAIM") in a and (6,"SECOND_WAVE") not in a
    # No signal on the initial board chain without observed non-board anchor.
    assert not list(signals({d:p[d] for d in ds[1:4]},ds[1:4]))
    s,v,_=trade(p,ds,3,1);assert s=="closed" and v>0
    print("4 rebound checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    else:main()
