"""V0.7.2: separate board prediction from tradable net return.
Train through 2025; retrospective 2026 evaluation (already examined, not blind).
No full portfolio accounting, exact limits, order queue, or sector history.
"""
import collections,json,math,statistics,sys,pathlib
from v071_limit_rank import read,load,continuous,make_features,outcome,Rank,fee,report as old_report
P=pathlib.Path("stock-history"); O=pathlib.Path("stock-limit-hold");O.mkdir(exist_ok=True)
CUT="2025-12-31"; END="2026-12-14"
def simulate(p,cal,j,mode):
    if j+1>=len(cal):return "unknown_entry",None,0
    x=p.get(cal[j]);n=p.get(cal[j+1])
    if not continuous(x,n):return "unknown_entry",None,0
    if n["o"]>=n["up"]-.005 or n["o"]<=n["dn"]+.005:return "blocked_entry",None,0
    buy=min(n["up"],n["o"]*1.001)
    q=int(3000//(100*buy))*100
    while q>0 and q*buy+fee(q*buy)>3000:q-=100
    if q<=0:return "unaffordable",None,0
    cost=q*buy+fee(q*buy);prev=n;days=1
    # Decision from previous close only. T+1 exit from next session.
    exit_pending=mode=="FIXED" or not n["board"]
    for k in range(j+2,len(cal)):
        r=p.get(cal[k])
        if not continuous(prev,r):return "unresolved_exit",None,days
        if exit_pending and r["o"]>r["dn"]+.005:
            sell=max(r["dn"],r["o"]*.999)
            return "closed",(q*sell-fee(q*sell,True))/cost-1,days
        days+=1
        # Once exit is triggered, do not reset it on subsequent board.
        if not r["board"] or days>=5:exit_pending=True
        prev=r
    return "unresolved_exit",None,days

class NetRank:
    def __init__(self,rows):
        self.n=len(rows);self.base=statistics.mean(r["net"] for r in rows) if rows else 0
        self.groups=collections.defaultdict(lambda:[0,0.0])
        for r in rows:
            for k,v in r["f"].items():
                a=self.groups[k,v];a[0]+=1;a[1]+=r["net"]
    def score(self,f):
        # Regularized single-factor conditional means; not calibrated forecasts.
        a=[]
        for k,v in f.items():
            n,s=self.groups[k,v]
            if n>=30:a.append((s+100*self.base)/(n+100))
        return statistics.mean(a) if a else self.base

def summarize(rows,data,cal,mode,days):
    counts=collections.Counter();v=[];holds=[];pnl=0
    for r in rows:
        s,ret,h=simulate(data[r["code"]],cal,r["j"],mode);counts[s]+=1
        if ret is not None:v.append(ret);holds.append(h)
    known=[r for r in rows if r["y"] is not None]
    # All non-executed entries are zero opportunity return. Unresolved exits
    # cannot be assigned a realized return; expose count and a -100% stress bound.
    unresolved=counts["unresolved_exit"]
    return dict(signals=len(rows),active_days=len({r["date"] for r in rows}),available_days=days,
        known_next=len(known),next_board=sum(r["y"] for r in known),
        next_board_pct=100*sum(r["y"] for r in known)/len(known) if known else None,
        executions=dict(counts),mean_closed_pct=100*statistics.mean(v) if v else None,
        win_pct=100*sum(x>0 for x in v)/len(v) if v else None,mean_hold_sessions=statistics.mean(holds) if holds else None,
        opportunity_pct_ex_unresolved=100*sum(v)/(len(rows)-unresolved) if len(rows)>unresolved else None,
        opportunity_stress_pct=100*(sum(v)-unresolved)/len(rows) if rows else None)

def main():
    cal=sorted({r["calendar_date"] for r in read(P/"calendar_raw.csv") if r["is_trading_day"]=="1" and r["calendar_date"]<=END})
    assert cal[-1]==END
    tcal=[d for d in cal if d<=CUT]
    sample=sorted({r["code"] for r in read(P/"sample.csv") if r["code"].startswith(("sh.60","sz.00"))})
    data={c:load(c,set(cal))[0] for c in sample}
    market={}
    for d in cal:
        a=[p[d] for p in data.values() if p.get(d) is not None]
        if len(a)>=100:market[d]=(sum(r["c"]>r["pc"] for r in a)/len(a),sum(r["board"] for r in a)/len(a))
    train=collections.defaultdict(list);tests=collections.defaultdict(list)
    for c,p in data.items():
        hist=[];streak=0;anchor=False
        for j,d in enumerate(cal):
            x=p.get(d)
            if x is None or (hist and not continuous(hist[-1],x)):hist=[];streak=0;anchor=False
            if x is None:continue
            hist.append(x);hist=hist[-21:]
            if x["board"]:streak+=1
            else:streak=0;anchor=True
            if len(hist)<21 or not anchor or streak not in (0,1) or d not in market or d<"2025-01-02" or j+1>=len(cal):continue
            stage="PREBOARD" if streak==0 else "FIRST"
            f=make_features(hist,streak,*market[d]);y,chain=outcome(p,cal,j,stage)
            r=dict(code=c,date=d,j=j,f=f,y=y,chain=chain)
            if d<=CUT:
                if j+1<len(tcal) and y is not None:train[stage].append(r)
            else:tests[stage].append(r)
    results=[]
    for stage in ("PREBOARD","FIRST"):
        bm=Rank(train[stage]);by=collections.defaultdict(list)
        for r in tests[stage]:by[r["date"]].append(r)
        probtop=[max(a,key=lambda r:(bm.score(r["f"]),r["code"])) for d,a in sorted(by.items())]
        for mode in ("FIXED","HOLD_BOARD"):
            netrows=[];tc=collections.Counter()
            for r in train[stage]:
                s,v,h=simulate(data[r["code"]],tcal,r["j"],mode);tc[s]+=1
                if s in ("unknown_entry","unresolved_exit"):continue
                netrows.append(dict(r,net=v if v is not None else 0.0))
            nm=NetRank(netrows)
            # Only net-positive regularized scores are eligible, at most one/day.
            # Threshold fixed at zero before running. No 2026 tuning.
            nettop=[]
            for d,a in sorted(by.items()):
                best=max(a,key=lambda r:(nm.score(r["f"]),r["code"]))
                if nm.score(best["f"])>0:nettop.append(best)
            for name,rows in (("ALL",tests[stage]),("BOARD_SCORE_TOP1",probtop),("NET_SCORE_POSITIVE_TOP1",nettop)):
                v=summarize(rows,data,cal,mode,len(by));v.update(stage=stage,mode=mode,group=name,training_rows=len(netrows),training_mean_opportunity_pct=100*nm.base,training_executions=dict(tc))
                results.append(v);print("HOLD_RESULT",json.dumps(v),flush=True)
    (O/"summary.json").write_text(json.dumps(results,indent=2))
    (O/"method.json").write_text(json.dumps({"cutoff":CUT,"end":END,"sample":len(sample),"exit":"fixed next-session open or hold until non-board close or fifth holding day, then next executable open; T+1; no reset after blocked exit","entry":"signal close; next open plus slippage; 3000 CNY; minimum 5 CNY fee","training":"2025 only; unresolved outcomes omitted and counted; zero returns for blocked or unaffordable entry","limitations":"retrospective 2026, not blind; independent hypothetical trades, not portfolio ROI; exact fills and limits unverified; stress assigns -100% to unresolved positions"},indent=2))
def test():
    ds=["2026-01-05","2026-01-06","2026-01-07","2026-01-08"]
    def q(pc,o,c,dn,up,b=False):return dict(pc=pc,o=o,c=c,dn=dn,up=up,board=b)
    p=dict(zip(ds,[q(10,10,10,9,11),q(10,10.1,11,9,11,True),q(11,11.3,11.4,9.9,12.1),q(11.4,11.5,11.5,10.26,12.54)]))
    a=simulate(p,ds,0,"FIXED");b=simulate(p,ds,0,"HOLD_BOARD")
    assert a[0]==b[0]=="closed" and b[1]>a[1] and b[2]==2
    p[ds[1]]["o"]=11;assert simulate(p,ds,0,"HOLD_BOARD")[0]=="blocked_entry"
    m=NetRank([{"net":.02,"f":{"a":"x"}} for _ in range(100)]+[{"net":-.02,"f":{"a":"y"}} for _ in range(100)])
    assert m.score({"a":"x"})>0>m.score({"a":"y"})
    print("3 hold study checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    else:main()
