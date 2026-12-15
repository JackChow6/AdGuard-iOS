"""V0.8.2b quarterly historical industry peer strength, using lagged dated snapshots.
Industry is not theme/concept. Provider date semantics must still be verified.
No current classification backfill; no future-dated records accepted.
Exploratory 2025/2026 sample, not independent validation or portfolio ROI.
"""
import collections,csv,datetime as dt,hashlib,json,math,pathlib,statistics,sys,time
from v07_limit_up_study import read,load,continuous,bucket
from v072_limit_hold import simulate
P=pathlib.Path("stock-history");O=pathlib.Path("stock-industry-quarterly");O.mkdir(exist_ok=True)
def valid_date(s):
    try:return dt.date.fromisoformat(s).isoformat()==s
    except (ValueError,TypeError):return False
def parse(rows,asof,codes):
    mapping={};reject=collections.Counter();seen=set()
    for r in rows:
        c=r.get("code")
        if c not in codes:continue
        if c in seen:
            mapping.pop(c,None);reject["duplicate"]+=1;continue
        seen.add(c)
        d=r.get("updateDate","");industry=r.get("industry","").strip();standard=r.get("industryClassification","").strip()
        if not valid_date(d) or d>asof:reject["invalid_or_future_update"]+=1;continue
        if not industry or not standard:reject["missing_classification"]+=1;continue
        mapping[c]=(standard,industry,d)
    return mapping,reject
def fingerprint(m):
    return hashlib.sha256(json.dumps(sorted(m.items()),ensure_ascii=False).encode()).hexdigest()
def groups_for(code,peers):
    # Exclude target; use minimum five other eligible sample stocks.
    a=[r for c,r in peers if c!=code]
    if len(a)<5:return {}
    frac=sum(r["c"]>r["pc"] for r in a)/len(a)
    boards=sum(r["board"] for r in a)
    avg=statistics.mean(r["c"]/r["pc"]-1 for r in a)
    return {"peer_limit_count":bucket(boards,[1,2],["0","1",">=2"]),
        "peer_breadth":bucket(frac,[.4,.6],["<40%","40~60%",">=60%"]),
        "peer_mean_return":bucket(avg,[0,.01,.03],["negative","0~1%","1~3%",">=3%"])}
def summarize(events,data,cal):
    known=hit=0;counts=collections.Counter();returns=[]
    for c,j in events:
        p=data[c];x=p.get(cal[j]);n=p.get(cal[j+1])
        if continuous(x,n):known+=1;hit+=int(n["board"])
        status,v,h=simulate(p,cal,j,"FIXED");counts[status]+=1
        if v is not None:returns.append(v)
    return dict(events=len(events),known_next=known,next_board=hit,promotion_pct=100*hit/known if known else None,executions=dict(counts),mean_closed_pct=100*statistics.mean(returns) if returns else None,stress_opportunity_pct=100*(sum(returns)-counts["unresolved_exit"])/len(events) if events else None)
def quarter(d):
    return d[:4]+"-Q"+str((int(d[5:7])-1)//3+1)
def main():
    import baostock as bs
    cal=sorted({r["calendar_date"] for r in read(P/"calendar_raw.csv") if r["is_trading_day"]=="1" and r["calendar_date"]<="2026-12-14"})
    codes=sorted({r["code"] for r in read(P/"sample.csv") if r["code"].startswith(("sh.60","sz.00"))})
    code_set=set(codes);data={c:load(c,set(cal))[0] for c in codes}
    first={}
    for j,d in enumerate(cal):
        if d>="2025-01-01" and j>0:first.setdefault(quarter(d),cal[j-1])
    snapshots={};diagnostics=[]
    login=bs.login()
    if login.error_code!="0":raise RuntimeError("login failed")
    try:
        for month,asof in sorted(first.items()):
            rs=bs.query_stock_industry(date=asof)
            if rs.error_code!="0":
                diagnostics.append(dict(month=month,asof=asof,error="provider_error"));continue
            raw=[]
            while rs.next():raw.append(dict(zip(rs.fields,rs.get_row_data())))
            if rs.error_code!="0":
                diagnostics.append(dict(month=month,asof=asof,error="provider_error"));continue
            m,bad=parse(raw,asof,code_set)
            info=dict(month=month,asof=asof,raw_rows=len(raw),mapped=len(m),rejected=dict(bad),
                standards=dict(collections.Counter(v[0] for v in m.values())),fingerprint=fingerprint(m),
                min_update=min((v[2] for v in m.values()),default=None),max_update=max((v[2] for v in m.values()),default=None))
            diagnostics.append(info);print("INDUSTRY_SNAPSHOT",json.dumps(info,ensure_ascii=False),flush=True)
            # Never use weak-coverage snapshots. 70% threshold fixed in advance.
            if len(m)>=.7*len(codes):snapshots[month]=m
            (O/"snapshots.json").write_text(json.dumps(diagnostics,ensure_ascii=False,indent=2))
            time.sleep(.5)
    finally:bs.logout()
    # If all accepted snapshots are identical, dated query semantics remain
    # unverified. Even differences are only evidence, not archival certification.
    distinct=len({fingerprint(m) for m in snapshots.values()})
    meta=dict(sample=len(codes),requested_quarters=len(first),accepted_quarters=len(snapshots),distinct_accepted_snapshots=distinct,
        status="exploratory" if distinct>=2 else "blocked_unverified_history",
        method="prior-quarter-end dated industry snapshot; stale intraquarter assignments possible; reject updateDate after requested date; keep classifications separate; target excluded from peer groups; minimum 5 peers; sampled industry peers only; snapshots not independently certified; 2026 already examined")
    rows=[]
    if distinct>=2:
        histlen=collections.Counter();streak=collections.Counter();anchor=set();prev={}
        agg=collections.defaultdict(list)
        for j,d in enumerate(cal):
            today={c:p[d] for c,p in data.items() if p.get(d) is not None}
            for c in prev.keys()-today.keys():histlen[c]=0;streak[c]=0;anchor.discard(c)
            elig=[]
            for c,x in today.items():
                if not continuous(prev.get(c),x):histlen[c]=0;streak[c]=0;anchor.discard(c)
                histlen[c]+=1
                if x["board"]:streak[c]+=1
                else:streak[c]=0;anchor.add(c)
                if c in anchor and histlen[c]>=21 and streak[c] in (1,2):elig.append(c)
            prev=today
            m=snapshots.get(quarter(d))
            if not m or j+1>=len(cal):continue
            peer=collections.defaultdict(list)
            for c,x in today.items():
                if c in m:peer[m[c][:2]].append((c,x))
            for c in elig:
                if c not in m:continue
                features=groups_for(c,peer[m[c][:2]])
                if not features:continue
                features["all"]="ALL"
                for f,g in features.items():agg[d[:4],str(streak[c]),f,g].append((c,j))
        for (year,stage,f,g),events in sorted(agg.items()):
            r=summarize(events,data,cal);r.update(year=year,stage=stage,factor=f,group=g);rows.append(r)
            if f=="all" or len(events)>=30:print("INDUSTRY_RESULT",json.dumps(r),flush=True)
    (O/"summary.json").write_text(json.dumps({"meta":meta,"results":rows},ensure_ascii=False,indent=2))
    print("INDUSTRY_META",json.dumps(meta),flush=True)
def test():
    a={"code":"sh.600000","updateDate":"2025-01-01","industry":"银行","industryClassification":"申万一级行业"}
    assert len(parse([a],"2025-01-02",{"sh.600000"})[0])==1
    assert not parse([a],"2024-12-31",{"sh.600000"})[0]
    assert not parse([a,a],"2025-01-02",{"sh.600000"})[0]
    q=dict(c=11,pc=10,board=True)
    assert not groups_for("x",[("x",q)]+[(str(i),q) for i in range(4)])
    assert groups_for("x",[("x",q)]+[(str(i),q) for i in range(5)])["peer_limit_count"]==">=2"
    assert quarter("2026-12-14")=="2026-Q4"
    print("6 quarterly industry study checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    else:main()
