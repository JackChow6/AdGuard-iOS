"""V0.8.4 early-bar research with no same-day OHLC alignment gate.
Daily OHLC audit is descriptive only. The next-day open is a hypothetical exit,
not a guaranteed fill. Sample disjoint from v0.8/v0.8.3 where feasible.
All signals selected on first-board close; early-bar entries at later bar open.
"""
import collections,json,pathlib,random,statistics,sys,time
from v08_intraday_pilot import read,load,candidates,minute_rows,TIMES,FIELDS
from v083_minute_audit import check
from v07_limit_up_study import continuous
from v071_limit_rank import fee
P=pathlib.Path("stock-history");O=pathlib.Path("stock-minute-entry-v084");O.mkdir(exist_ok=True)
RULES=("OPEN","GAP_0_TO_3","GAP_AND_10MIN_CONFIRM","GAP_AND_15MIN_VWAP")
def entry(rule,cur,nxt,b):
    if not continuous(cur,nxt):return "unknown_entry",None
    # Daily baseline is fixed before auction. Other rules use only minute bars
    # completed before the intended order and the daily opening reference.
    if rule=="OPEN":op=nxt["o"]
    else:
        first=b.get(TIMES[0])
        if not first or abs(first["o"]-nxt["o"])>=.011:return "unverified_open",None
        gap=first["o"]/cur["c"]-1
        if not 0<=gap<=.03:return "filtered_gap",None
        k={"GAP_0_TO_3":1,"GAP_AND_10MIN_CONFIRM":2,"GAP_AND_15MIN_VWAP":3}[rule]
        if any(t not in b for t in TIMES[:k+1]):return "missing_early_bar",None
        seen=[b[t] for t in TIMES[:k]]
        # Validate only already completed bars and the intended opening price.
        if any(r["h"]>nxt["up"]+.005 or r["l"]<nxt["dn"]-.005 or r["v"]<=0 for r in seen):return "invalid_early_bar",None
        if k>=2 and not (seen[-1]["c"]>=first["o"] and seen[-1]["c"]>cur["c"]):return "filtered_confirmation",None
        if k==3:
            v=sum(r["v"] for r in seen);a=sum(r["a"] for r in seen)
            vwap=a/v if v>0 else 0
            # Guard against units inconsistent with per-share turnover.
            if not min(r["l"] for r in seen)-.02<=vwap<=max(r["h"] for r in seen)+.02:return "unverified_vwap",None
            if seen[-1]["c"]<vwap:return "filtered_vwap",None
        op=b[TIMES[k]]["o"]
    if op>=nxt["up"]-.005 or op<=nxt["dn"]+.005:return "blocked_entry",None
    buy=min(nxt["up"],op*1.001)
    q=int(3000//(buy*100))*100
    while q>0 and q*buy+fee(q*buy)>3000:q-=100
    if q<=0:return "unaffordable",None
    return "entered",(q,q*buy+fee(q*buy))
def trade(rule,p,cal,j,b):
    cur=p.get(cal[j]);nxt=p.get(cal[j+1])
    status,e=entry(rule,cur,nxt,b)
    if e is None:return status,None,0
    q,cost=e;prev=nxt;delay=0
    for k in range(j+2,len(cal)):
        r=p.get(cal[k])
        if not continuous(prev,r):return "unresolved_exit",None,delay
        if r["o"]<=r["dn"]+.005:prev=r;delay+=1;continue
        sell=max(r["dn"],r["o"]*.999)
        return "closed",(q*sell-fee(q*sell,True))/cost-1,delay
    return "unresolved_exit",None,delay
def main():
    import baostock as bs
    cal=sorted({r["calendar_date"] for r in read(P/"calendar_raw.csv") if r["is_trading_day"]=="1" and r["calendar_date"]<="2026-12-14"})
    codes=sorted({r["code"] for r in read(P/"sample.csv") if r["code"].startswith(("sh.60","sz.00"))})
    data={c:load(c,set(cal))[0] for c in codes};by=candidates(data,cal)
    tasks=[]
    for y in ("2025","2026"):
        pool=sorted(by[y]);old=set(random.Random(8070+int(y)).sample(pool,80))|set(random.Random(8300+int(y)).sample(pool,30))
        fresh=[x for x in pool if x not in old]
        # Fixed disjoint 150 events per year, no future-winner selection.
        picks=random.Random(8400+int(y)).sample(fresh,min(150,len(fresh)))
        tasks.extend((y,c,j) for c,j in picks)
    a=[x for x in tasks if x[0]=="2025"];b=[x for x in tasks if x[0]=="2026"]
    tasks=[x for pair in zip(a,b) for x in pair]+a[len(b):]+b[len(a):]
    meta={"planned":len(tasks),"attempts":0,"fetched":0,"audit":{},"errors":{},"status":"running"}
    agg=collections.defaultdict(lambda:{"counts":collections.Counter(),"returns":[],"delay":0})
    def record(y,rule,s,v,d):
        z=agg[y,rule];z["counts"][s]+=1;z["delay"]+=d
        if v is not None:z["returns"].append(v)
    def save():
        result=[]
        for (y,r),z in sorted(agg.items()):
            n=sum(z["counts"].values());v=z["returns"];un=z["counts"]["unresolved_exit"]
            result.append(dict(year=y,rule=r,events=n,counts=dict(z["counts"]),closed_mean_pct=100*statistics.mean(v) if v else None,win_pct=100*sum(x>0 for x in v)/len(v) if v else None,delay_sessions=z["delay"],stress_opportunity_pct=100*(sum(v)-un)/n if n else None))
        out={"coverage":meta,"results":result,"method":"no same-day high/low/close eligibility gate; early completed bars only; next bar open hypothetical entry; daily T+1 open exit with down-limit delay; 3000 yuan lot and costs; disjoint event draw; not full portfolio or blind validation; exact fills not known"}
        (O/"summary.json").write_text(json.dumps(out,indent=2));return result
    login=bs.login()
    if login.error_code!="0":raise RuntimeError("login failure")
    consecutive=0
    try:
        for y,c,j in tasks:
            meta["attempts"]+=1;p=data[c];d=cal[j+1];bars={};fetched=False
            try:
                rs=bs.query_history_k_data_plus(c,FIELDS,start_date=d,end_date=d,frequency="5",adjustflag="3")
                if rs.error_code!="0":raise ValueError("provider_error")
                raw=[]
                while rs.next():raw.append(rs.get_row_data())
                if rs.error_code!="0":raise ValueError("provider_error")
                bars=minute_rows(raw,c,[d]).get(d,{})
                meta["fetched"]+=1;fetched=True;consecutive=0
                status=check(bars,p.get(d))["status"]
                meta["audit"][status]=meta["audit"].get(status,0)+1
            except Exception as e:
                key=type(e).__name__;meta["errors"][key]=meta["errors"].get(key,0)+1;consecutive+=1
            for rule in RULES:
                if rule!="OPEN" and not fetched:record(y,rule,"fetch_error",None,0)
                else:record(y,rule,*trade(rule,p,cal,j,bars))
            if meta["attempts"]%10==0:print("ENTRY_PROGRESS",json.dumps(meta),flush=True)
            save()
            if consecutive>=10:meta["status"]="stopped_on_errors";break
            time.sleep(.4)
    finally:bs.logout()
    if meta["status"]=="running":meta["status"]="finished"
    rows=save();print("ENTRY_COVERAGE",json.dumps(meta),flush=True)
    for r in rows:print("ENTRY_RESULT",json.dumps(r),flush=True)
def test():
    cur=dict(c=10);nxt=dict(pc=10,o=10.1,up=11,dn=9)
    bar=dict(o=10.1,h=10.2,l=10.1,c=10.2,v=100,a=1015)
    b={t:bar.copy() for t in TIMES[:4]}
    assert entry("OPEN",cur,nxt,{})[0]=="entered"
    assert entry("GAP_AND_10MIN_CONFIRM",cur,nxt,b)[0]=="entered"
    assert entry("GAP_AND_10MIN_CONFIRM",cur,nxt,{TIMES[0]:bar})[0]=="missing_early_bar"
    assert entry("GAP_AND_15MIN_VWAP",cur,nxt,b)[0]=="entered"
    assert entry("GAP_0_TO_3",cur,dict(nxt,o=10.4),{TIMES[0]:dict(bar,o=10.4)})[0]=="filtered_gap"
    print("5 early entry checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    else:main()
