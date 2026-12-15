"""V0.8.5: three-board precursors and prospective candidate ranking.
Training labels end in 2025. 2026 retrospective, already inspected in prior studies.
Do not confuse descriptive winner cohorts with a tradable selection universe.
Main-board non-ST sampled daily bars, inferred limits, no historical themes.
"""
import collections,json,math,pathlib,statistics,sys
from v071_limit_rank import read,load,continuous,make_features,Rank
from v072_limit_hold import simulate
P=pathlib.Path("stock-history");O=pathlib.Path("stock-chain-precursors");O.mkdir(exist_ok=True)
CUT="2025-12-31";END="2026-12-14"
def chain(p,cal,j,h):
    """Consecutive close-at-limit starting on following session.
    Unknown when interrupted by missing/discontinuous data, not assumed failure.
    """
    prev=p.get(cal[j])
    for k in range(j+1,j+h+1):
        if k>=len(cal):return None
        row=p.get(cal[k])
        if not continuous(prev,row):return None
        if not row["board"]:return 0
        prev=row
    return 1
def avg(a):return statistics.mean(a) if a else None
def metrics(rows,data,cal):
    out={"signals":len(rows),"days":len({r["date"] for r in rows})}
    for h in (1,2,3,4,5):
        known=[r["labels"][h] for r in rows if r["labels"][h] is not None]
        out[str(h)+"_known"]=len(known);out[str(h)+"_hits"]=sum(known)
        out[str(h)+"_pct"]=100*sum(known)/len(known) if known else None
    for mode in ("FIXED","HOLD_BOARD"):
        counts=collections.Counter();ret=[]
        for r in rows:
            s,v,_=simulate(data[r["code"]],cal,r["j"],mode)
            counts[s]+=1
            if v is not None:ret.append(v)
        out[mode]={"executions":dict(counts),"closed_mean_pct":100*avg(ret) if ret else None,
                   "win_pct":100*sum(v>0 for v in ret)/len(ret) if ret else None,
                   "stress_opportunity_pct":100*(sum(ret)-counts["unresolved_exit"])/len(rows) if rows else None}
    return out
def main():
    cal=sorted({r["calendar_date"] for r in read(P/"calendar_raw.csv") if r["is_trading_day"]=="1" and r["calendar_date"]<=END})
    assert cal[-1]==END
    codes=sorted({r["code"] for r in read(P/"sample.csv") if r["code"].startswith(("sh.60","sz.00"))})
    data={c:load(c,set(cal))[0] for c in codes}
    market={}
    for d in cal:
        a=[p[d] for p in data.values() if p.get(d) is not None]
        if len(a)>=100:market[d]=(sum(r["c"]>r["pc"] for r in a)/len(a),sum(r["board"] for r in a)/len(a))
    train=[];test=[];cohorts=collections.defaultdict(list)
    for c,p in data.items():
        hist=[];anchor=False;streak=0
        for j,d in enumerate(cal):
            x=p.get(d)
            if x is None or (hist and not continuous(hist[-1],x)):hist=[];anchor=False;streak=0
            if x is None:continue
            hist.append(x);hist=hist[-21:]
            if x["board"]:streak+=1
            else:streak=0;anchor=True
            if len(hist)<21 or not anchor or streak!=0 or d not in market or d<"2025-01-02":continue
            if j+5>=len(cal) or cal[j+5][:4]!=d[:4]:continue
            f=make_features(hist,0,*market[d])
            labels={h:chain(p,cal,j,h) for h in range(1,6)}
            r=dict(code=c,date=d,j=j,f=f,labels=labels,y=labels[3])
            if d<=CUT and labels[3] is not None:train.append(r)
            elif d>CUT:test.append(r)
            # Descriptive conditional study only: first board occurred next day.
            if labels[1]==1 and labels[3] is not None:cohorts[d[:4]].append(r)
    model=Rank(train)
    by=collections.defaultdict(list)
    for r in test:
        r["score"]=model.score(r["f"]);by[r["date"]].append(r)
    top1=[];top3=[]
    for d,a in sorted(by.items()):
        a.sort(key=lambda r:(-r["score"],r["code"]))
        top1.extend(a[:1]);top3.extend(a[:3])
    summary=[]
    for name,rows in (("ALL",test),("TOP3",top3),("TOP1",top1)):
        m=metrics(rows,data,cal);m["group"]=name;summary.append(m)
        print("CHAIN_RANK",json.dumps(m),flush=True)
    comparisons=[]
    for year,rows in sorted(cohorts.items()):
        wins=sum(r["y"] for r in rows);groups=collections.defaultdict(lambda:[0,0])
        for r in rows:
            for k,v in r["f"].items():
                a=groups[k,v];a[0]+=1;a[1]+=r["y"]
        base=wins/len(rows) if rows else None
        print("CHAIN_COHORT",json.dumps(dict(year=year,first_board_events=len(rows),three_board_events=wins,conditional_pct=100*base if base is not None else None)),flush=True)
        for (f,g),(n,p) in sorted(groups.items()):
            if n<30:continue
            q=dict(year=year,factor=f,group=g,n=n,three_board=p,conditional_pct=100*p/n,lift=(p/n)/base if base else None)
            comparisons.append(q)
    # Show largest 2025 cohort associations with 2026 counterparts, not tuned rules.
    a=[q for q in comparisons if q["year"]=="2025" and q["three_board"]>=5]
    a.sort(key=lambda q:(-q["lift"],q["factor"],q["group"]))
    lookup={(q["year"],q["factor"],q["group"]):q for q in comparisons}
    for q in a[:12]:
        print("CHAIN_FEATURE",json.dumps({"2025":q,"2026":lookup.get(("2026",q["factor"],q["group"]))}),flush=True)
    meta={"sample":len(codes),"training_rows":model.n,"training_positive":model.pos,"target":"future three consecutive closes at inferred daily limit","cohort":"conditioned on actual first-board next day; descriptive only, not a live candidate filter","evaluation":"all eligible pre-board stocks, not just eventual winners; 2026 retrospective; last five sessions excluded within each year","execution":"hypothetical independent 3000 CNY trades; T+1, minimum commission, unfilled and unresolved counted, no portfolio ROI"}
    (O/"summary.json").write_text(json.dumps({"meta":meta,"results":summary,"conditional_features":comparisons},indent=2))
    print("CHAIN_META",json.dumps(meta),flush=True)
def test_logic():
    cal=["a","b","c","d"]
    p={"a":{"c":10},"b":{"pc":10,"c":11,"board":True},"c":{"pc":11,"c":12.1,"board":True},"d":{"pc":12.1,"c":13.31,"board":True}}
    assert chain(p,cal,0,3)==1
    p["d"]["board"]=False;assert chain(p,cal,0,3)==0
    p.pop("c");assert chain(p,cal,0,3) is None
    p["b"]["board"]=False;assert chain(p,cal,0,3)==0
    print("4 chain precursor checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test_logic()
    else:main()
