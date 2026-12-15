"""V0.8.1: sample market sentiment and limit-up cycle research.
Daily OHLC proxies only; no actual intraday seal/unseal counts or sector data.
All regime features available at signal close. No post-hoc threshold fitting.
2026 previously inspected; this is exploratory, not independent validation.
"""
import collections,csv,json,math,pathlib,statistics,sys
from v07_limit_up_study import read,load,continuous,bucket
from v072_limit_hold import simulate
P=pathlib.Path("stock-history")
O=pathlib.Path("stock-limit-cycle")
O.mkdir(exist_ok=True)
def pct(a,b):return a/b if b else None
def regime(m):
    if m["prior_eligible"]<5 or m["touch"]<5:return "INSUFFICIENT"
    if m["breadth"]>=.5 and m["prior_promotion"]>=.25 and m["failed_touch_fraction"]<=.35 and m["boards"]>=m["prev_boards"]:return "EXPANSION"
    if m["breadth"]<.4 and m["prior_promotion"]<.15:return "CONTRACTION"
    return "MIXED"
def summarize(rows,prices,cal):
    counts=collections.Counter();ret=[];known=prom=0
    for c,j in rows:
        p=prices[c];x=p.get(cal[j]);n=p.get(cal[j+1])
        if continuous(x,n):known+=1;prom+=int(n["board"])
        s,v,h=simulate(p,cal,j,"FIXED");counts[s]+=1
        if v is not None:ret.append(v)
    return dict(events=len(rows),known_next=known,next_board=prom,promotion_pct=100*prom/known if known else None,executions=dict(counts),mean_closed_pct=100*statistics.mean(ret) if ret else None,positive_closed_pct=100*sum(v>0 for v in ret)/len(ret) if ret else None,stress_opportunity_pct=100*(sum(ret)-counts["unresolved_exit"])/len(rows) if rows else None)
def main():
    cal=sorted({r["calendar_date"] for r in read(P/"calendar_raw.csv") if r["is_trading_day"]=="1" and r["calendar_date"]<="2026-12-14"})
    assert cal[-1]=="2026-12-14"
    codes=sorted({r["code"] for r in read(P/"sample.csv") if r["code"].startswith(("sh.60","sz.00"))})
    data={c:load(c,set(cal))[0] for c in codes}
    streak={};anchored=set();histlen=collections.Counter();previous={};market=[];groups=collections.defaultdict(list)
    for j,d in enumerate(cal):
        today={c:p[d] for c,p in data.items() if p.get(d) is not None}
        st={};eligible=[]
        for c,x in today.items():
            if not continuous(previous.get(c),x):
                streak[c]=0;anchored.discard(c);histlen[c]=0
            histlen[c]+=1
            if x["board"]:streak[c]+=1
            else:streak[c]=0;anchored.add(c)
            if c in anchored:st[c]=streak[c]
            if c in anchored and histlen[c]>=21 and streak[c]>0:eligible.append((c,streak[c]))
        for c in previous.keys()-today.keys():
            streak.pop(c,None);anchored.discard(c);histlen.pop(c,None)
        prior=[c for c,x in previous.items() if x["board"] and continuous(x,today.get(c))]
        boards=sum(x["board"] for x in today.values())
        touch=sum(x["touch"] for x in today.values())
        m=dict(date=d,valid=len(today),breadth=pct(sum(x["c"]>x["pc"] for x in today.values()),len(today)),
            boards=boards,touch=touch,failed_touch_fraction=pct(touch-boards,touch),
            prior_eligible=len(prior),prior_promotion=pct(sum(today[c]["board"] for c in prior),len(prior)),
            prev_boards=sum(x["board"] for x in previous.values()),
            highest_anchored_board=max(st.values(),default=0))
        previous=today
        if len(today)<100:continue
        m["regime"]=regime(m);market.append(m)
        if d<"2025-01-02" or j+1>=len(cal):continue
        for c,k in eligible:
            stage="FIRST" if k==1 else "SECOND" if k==2 else "THIRD_PLUS"
            ff={"all":"ALL","regime":m["regime"],
                "sample_breadth":bucket(m["breadth"],[.4,.6],["<40%","40~60%",">=60%"]),
                "highest_board":bucket(m["highest_anchored_board"],[3,5],["1~2","3~4",">=5"]),
                "board_count_change":"UP" if boards>m["prev_boards"] else "FLAT" if boards==m["prev_boards"] else "DOWN"}
            if m["prior_eligible"]>=5:ff["prior_promotion"]=bucket(m["prior_promotion"],[.15,.3,.5],["<15%","15~30%","30~50%",">=50%"])
            if touch>=5:ff["failed_touch_fraction"]=bucket(m["failed_touch_fraction"],[.25,.5],["<25%","25~50%",">=50%"])
            for f,g in ff.items():groups[d[:4],stage,f,g].append((c,j))
    rows=[]
    for (year,stage,f,g),events in sorted(groups.items()):
        r=summarize(events,data,cal);r.update(year=year,stage=stage,factor=f,group=g);rows.append(r)
        if f in ("all","regime") or len(events)>=50:print("CYCLE_RESULT",json.dumps(r),flush=True)
    meta={"sample":len(codes),"sessions":len(market),"regime_days":dict(collections.Counter((m["date"][:4]+":"+m["regime"]) for m in market if m["date"]>="2025-01-02")),"method":"sample only; close-at-limit and touch-without-close inferred from daily prices; failed-touch fraction is not actual intraday failed seal count; prior promotion known at signal close; hypothetical independent 3000 CNY T+1 trades; unresolved outcomes counted; not portfolio ROI; 2026 not blind"}
    for name,items in (("market_daily.csv",market),("cycle_groups.csv",rows)):
        if items:
            with (O/name).open("w",encoding="utf-8",newline="") as f:
                w=csv.DictWriter(f,fieldnames=list(items[0]));w.writeheader();w.writerows(items)
    (O/"summary.json").write_text(json.dumps({"meta":meta,"results":rows},indent=2))
    print("CYCLE_META",json.dumps(meta),flush=True)
def test():
    a=dict(prior_eligible=10,touch=10,breadth=.6,prior_promotion=.3,failed_touch_fraction=.2,boards=8,prev_boards=7)
    assert regime(a)=="EXPANSION"
    assert regime(dict(a,breadth=.3,prior_promotion=.1))=="CONTRACTION"
    assert regime(dict(a,prior_eligible=4,prior_promotion=None))=="INSUFFICIENT"
    assert regime(dict(a,boards=5))=="MIXED"
    print("4 sentiment cycle checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    else:main()
