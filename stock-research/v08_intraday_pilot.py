"""V0.8 pilot: opening confirmation on historical first-board candidates.
Predeclared random 80 signals/year; no sampling by later outcome.
5-min OHLC cannot establish actual queue fills, order-book flow or seal strength.
Only aggregate findings exported; no portfolio ROI. 2026 previously examined.
"""
import collections,csv,datetime as dt,json,math,pathlib,random,statistics,sys,time
from v07_limit_up_study import read,load,continuous
from v071_limit_rank import fee
P=pathlib.Path("stock-history"); O=pathlib.Path("stock-intraday-pilot");O.mkdir(exist_ok=True)
FIELDS="date,time,code,open,high,low,close,volume,amount,adjustflag"
TIMES=[f"{h:02d}{m:02d}" for h,lo,hi in [(9,35,60),(10,0,60),(11,0,35),(13,5,60),(14,0,60),(15,0,5)] for m in range(lo,hi,5)]
assert len(TIMES)==48
RULES=("OPEN","GAP_0_TO_3","GAP_AND_10MIN_CONFIRM")
def minute_rows(rs,code,days):
    out=collections.defaultdict(dict)
    for row in rs:
        d,t,c,o,h,l,cl,v,a,adj=row
        if d not in days or c!=code or adj!="3" or len(t)!=17 or t[:8]!=d.replace("-","") or t[12:]!="00000":raise ValueError("minute_metadata")
        hhmm=t[8:12]
        if hhmm not in TIMES or hhmm in out[d]:raise ValueError("minute_time")
        o,h,l,cl,v,a=map(float,(o,h,l,cl,v,a))
        if not all(math.isfinite(x) for x in (o,h,l,cl,v,a)) or min(o,h,l,cl)<=0 or min(v,a)<0 or h<max(o,cl) or l>min(o,cl):raise ValueError("minute_values")
        out[d][hhmm]={"o":o,"h":h,"l":l,"c":cl,"v":v,"a":a}
    return out
def aligned(bars,daily):
    if daily is None or set(bars)!=set(TIMES):return False
    rows=[bars[t] for t in TIMES]
    return all(abs(a-b)<.011 for a,b in [(rows[0]["o"],daily["o"]),(rows[-1]["c"],daily["c"]),(max(r["h"] for r in rows),daily["h"]),(min(r["l"] for r in rows),daily["l"])])
def simulate(rule,cur,nxt,after,b1,b2):
    if not continuous(cur,nxt):return "unknown_entry",None
    if not aligned(b1,nxt):return "unverified_minutes",None
    rows=[b1[t] for t in TIMES];gap=rows[0]["o"]/cur["c"]-1
    if rule!="OPEN" and not 0<=gap<=.03:return "filtered_gap",None
    if rule=="GAP_AND_10MIN_CONFIRM" and not (rows[1]["c"]>=rows[0]["o"] and rows[1]["c"]>cur["c"]):return "filtered_confirmation",None
    # Opening gap filter enters only at 09:35 after first completed bar;
    # 09:40 confirmation enters at third bar open. Never assume a known gap
    # can be used to obtain the opening-auction price.
    entry=rows[2] if rule=="GAP_AND_10MIN_CONFIRM" else rows[1] if rule=="GAP_0_TO_3" else rows[0]
    op=entry["o"]
    if entry["v"]<=0 or op>=nxt["up"]-.005 or op<=nxt["dn"]+.005:return "blocked_entry",None
    buy=min(nxt["up"],op*1.001)
    q=int(3000//(buy*100))*100
    while q>0 and q*buy+fee(q*buy)>3000:q-=100
    if q<=0:return "unaffordable",None
    cost=q*buy+fee(q*buy)
    if not continuous(nxt,after) or not aligned(b2,after):return "unresolved_exit",None
    sellbar=b2[TIMES[0]]
    if sellbar["v"]<=0 or sellbar["o"]<=after["dn"]+.005:return "unresolved_exit",None
    sell=max(after["dn"],sellbar["o"]*.999)
    return "closed",(q*sell-fee(q*sell,True))/cost-1
def candidates(data,cal):
    by=collections.defaultdict(list)
    for c,p in data.items():
        hist=[];streak=0;anchor=False
        for j,d in enumerate(cal):
            x=p.get(d)
            if x is None or (hist and not continuous(hist[-1],x)):hist=[];streak=0;anchor=False
            if x is None:continue
            hist.append(x);hist=hist[-21:]
            if x["board"]:streak+=1
            else:streak=0;anchor=True
            if d<"2025-01-02" or j+2>=len(cal) or cal[j+2][:4]!=d[:4]:continue
            if len(hist)==21 and anchor and streak==1:by[d[:4]].append((c,j))
    return by
def write_report(meta,agg):
    result=[]
    for (year,rule),a in sorted(agg.items()):
        counts=dict(a["counts"]);v=a["rets"];n=sum(counts.values())
        result.append(dict(year=year,rule=rule,events=n,counts=counts,closed_mean_pct=100*statistics.mean(v) if v else None,win_pct=100*sum(x>0 for x in v)/len(v) if v else None,opportunity_stress_pct=100*(sum(v)-counts.get("unresolved_exit",0))/n if n else None))
    (O/"summary.json").write_text(json.dumps({"coverage":meta,"results":result},indent=2))
    return result
def main():
    import baostock as bs
    cal=sorted({r["calendar_date"] for r in read(P/"calendar_raw.csv") if r["is_trading_day"]=="1" and r["calendar_date"]<="2026-12-14"})
    sample=sorted({r["code"] for r in read(P/"sample.csv") if r["code"].startswith(("sh.60","sz.00"))})
    data={c:load(c,set(cal))[0] for c in sample}
    by=candidates(data,cal)
    tasks=[]
    for year in ("2025","2026"):
        chosen=random.Random(8070+int(year)).sample(sorted(by[year]),min(80,len(by[year])))
        tasks.extend((year,c,j) for c,j in sorted(chosen,key=lambda x:(x[1],x[0])))
    # Interleave years so partial run is not confined to one period.
    a=[x for x in tasks if x[0]=="2025"];b=[x for x in tasks if x[0]=="2026"]
    tasks=[x for pair in zip(a,b) for x in pair]+a[len(b):]+b[len(a):]
    meta={"planned":len(tasks),"attempts":0,"fetched":0,"entry_day_aligned":0,"both_days_aligned":0,"errors":{},"candidate_population":{y:len(x) for y,x in by.items()},"status":"running"}
    agg=collections.defaultdict(lambda:{"counts":collections.Counter(),"rets":[]})
    login=bs.login()
    if login.error_code!="0":raise RuntimeError("BaoStock login failure")
    consecutive=0
    try:
        for year,c,j in tasks:
            days=cal[j+1:j+3];p=data[c];cur=p[cal[j]];nxt=p.get(days[0]);after=p.get(days[1])
            meta["attempts"]+=1
            try:
                rs=bs.query_history_k_data_plus(c,FIELDS,start_date=days[0],end_date=days[1],frequency="5",adjustflag="3")
                if rs.error_code!="0":raise ValueError("provider_error")
                raw=[]
                while rs.next():raw.append(rs.get_row_data())
                if rs.error_code!="0":raise ValueError("provider_error")
                bars=minute_rows(raw,c,days)
                b1=bars.get(days[0],{});b2=bars.get(days[1],{})
                meta["fetched"]+=1
                meta["entry_day_aligned"]+=int(aligned(b1,nxt))
                meta["both_days_aligned"]+=int(aligned(b1,nxt) and aligned(b2,after))
                consecutive=0
                for rule in RULES:
                    s,v=simulate(rule,cur,nxt,after,b1,b2)
                    q=agg[year,rule];q["counts"][s]+=1
                    if v is not None:q["rets"].append(v)
            except Exception as e:
                reason=str(e) if isinstance(e,ValueError) and str(e) in ("provider_error","minute_metadata","minute_time","minute_values") else type(e).__name__
                meta["errors"][reason]=meta["errors"].get(reason,0)+1;consecutive+=1
                for rule in RULES:agg[year,rule]["counts"]["fetch_error"]+=1
            write_report(meta,agg)
            if meta["attempts"]%10==0:print("MINUTE_PROGRESS",json.dumps(meta),flush=True)
            if consecutive>=10:meta["status"]="stopped_on_errors";break
            time.sleep(.4)
    finally:bs.logout()
    if meta["status"]=="running":meta["status"]="finished"
    result=write_report(meta,agg);print("MINUTE_COVERAGE",json.dumps(meta),flush=True)
    for r in result:print("MINUTE_RESULT",json.dumps(r),flush=True)
def test():
    assert TIMES[0]=="0935" and TIMES[2]=="0945" and TIMES[-1]=="1500"
    row=["2026-01-05","20260105093500000","sh.600000","10","10","10","10","100","1000","3"]
    b=minute_rows([row],"sh.600000",["2026-01-05"]);assert "0935" in b["2026-01-05"]
    assert not aligned(b["2026-01-05"],{"o":10,"h":10,"l":10,"c":10})
    try:minute_rows([row,row],"sh.600000",["2026-01-05"])
    except ValueError:pass
    else:raise AssertionError("duplicate accepted")
    print("4 minute pilot checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    else:main()
