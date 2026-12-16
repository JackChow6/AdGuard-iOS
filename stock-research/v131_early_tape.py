"""V1.3.1: compare 5/10/15/30-minute signals on V1.3's fixed draw.
Retrospective repeated sample; not a new independent validation.
Use only trades strictly before each cutoff, plus a boundary timestamp.
Five-minute simulated order delay after each signal. No raw trades exported.
"""
import collections,datetime as dt,json,math,os,pathlib,random,statistics,sys,time
from urllib.error import HTTPError
import v07_limit_up_study as base
from v08_intraday_pilot import candidates,minute_rows,TIMES,FIELDS
from v104_auction_confirm import execute,summarize
from v12_depth_audit import get,data,validtime
from v10_microstructure_audit import date,numeric
from v061_flow_coverage import save
O=pathlib.Path("stock-early-tape-study");O.mkdir(exist_ok=True)
P=pathlib.Path("stock-history");H=pathlib.Path("stock-holdout")
PAGE=500;MAX_PAGES=8
START=dt.time(9,30);END=dt.time(10);EARLIEST=dt.time(9,15)
WINDOWS={5:dt.time(9,35),10:dt.time(9,40),15:dt.time(9,45),30:dt.time(10)}
ENTRY={5:"0945",10:"0950",15:"0955",30:"1010"}
RULES=("BASE","PRICE_SUPPORT","BUY_55","SUPPORT_AND_BUY","LOW_GAP_SUPPORT_AND_BUY")
def parse(p,c,d,end):
    a=data(p);sym=("sh" if c.startswith("60") else "sz")+c
    if a.get("symbol")!=sym or date(a.get("date"))!=d:raise ValueError("identity")
    rows=a.get("items")
    if not isinstance(rows,list) or len(rows)>PAGE or a.get("count")!=len(rows):raise ValueError("count")
    out=[];last=None;reached=False
    for r in rows:
        if not isinstance(r,dict) or not validtime(r.get("time")):raise ValueError("row_time")
        t=dt.time.fromisoformat(r["time"])
        if t.tzinfo is not None or last is not None and t<last:raise ValueError("order")
        last=t
        if t>=end:
            reached=True;break
        if t<EARLIEST or not all(numeric(r.get(k)) for k in ("price","volume","status")):raise ValueError("row")
        price,v,s=r["price"],r["volume"],r["status"]
        if price<=0 or v<=0 or int(s)!=s:raise ValueError("row")
        out.append((t,price,v,int(s)))
    return out,reached,len(rows),last
def prefix(fetch,c,d,end):
    out=[];previous=None
    for k in range(MAX_PAGES):
        rows,reached,n,last=parse(fetch(k*PAGE),c,d,end)
        if not n:raise ValueError("cutoff_not_reached")
        if previous is not None:
            if rows and (rows==previous or rows[0][0]<out[-1][0]):raise ValueError("page_order_or_repeat")
            if not rows and last<out[-1][0]:raise ValueError("page_order_or_repeat")
        out.extend(rows);previous=rows
        if reached:return out
        if n!=PAGE:raise ValueError("short_page_before_cutoff")
    raise ValueError("page_cap")
def features(rows,bars,cur,k):
    early=[bars[t] for t in TIMES[:k//5] if t in bars]
    if len(early)!=k//5:raise ValueError("early_bars_missing")
    if any(b["v"]<=0 or b["a"]<=0 for b in early):raise ValueError("early_bars_empty")
    reg=[r for r in rows if START<=r[0]<WINDOWS[k]]
    if len(reg)<10 or not rows:raise ValueError("few_trades")
    lo=min(b["l"] for b in early);hi=max(b["h"] for b in early)
    if abs(rows[0][1]-early[0]["o"])>=.011 or any(not lo-.011<=r[1]<=hi+.011 for r in rows):raise ValueError("price_crosscheck")
    shares=sum(r[2] for r in rows)*100;amount=sum(r[1]*r[2] for r in rows)*100
    vr=shares/sum(b["v"] for b in early);ar=amount/sum(b["a"] for b in early)
    if not .95<=vr<=1.05 or not .95<=ar<=1.05:raise ValueError("unit_or_coverage_mismatch")
    buy=sum(r[1]*r[2] for r in reg if r[3]==1);sell=sum(r[1]*r[2] for r in reg if r[3]==0)
    total=sum(r[1]*r[2] for r in reg)
    if total<=0 or (buy+sell)/total<.8:raise ValueError("direction_coverage")
    return dict(share=buy/(buy+sell),gap=early[0]["o"]/cur["c"]-1,support=early[-1]["c"]>=early[0]["o"] and early[-1]["c"]>cur["c"])
def selected(rule,f):
    return {"BASE":True,"PRICE_SUPPORT":f["support"],"BUY_55":f["share"]>=.55,"SUPPORT_AND_BUY":f["support"] and f["share"]>=.55,"LOW_GAP_SUPPORT_AND_BUY":0<=f["gap"]<=.03 and f["support"] and f["share"]>=.55}[rule]
def outcome(p,cal,j,bars,k):
    n=p.get(cal[j+1]);cur=p[cal[j]]
    if not base.continuous(cur,n) or ENTRY[k] not in bars:return "unknown_entry",None
    op=bars[ENTRY[k]]["o"]
    if op>=n["up"]-.005 or op<=n["dn"]+.005:return "blocked_entry",None
    return execute(p,cal,j,op)
def main():
    import baostock as bs
    key=os.environ.get("KLINE_API_KEY")
    if not key:raise SystemExit("Missing KLINE_API_KEY")
    cal=sorted({r["calendar_date"] for r in base.read(P/"calendar_raw.csv") if r["is_trading_day"]=="1" and r["calendar_date"]<="2026-12-14"})
    old=sorted({r["code"] for r in base.read(P/"sample.csv") if r["code"].startswith(("sh.60","sz.00"))})
    new=sorted(c for c in json.loads((H/"sample.json").read_text()) if (H/(c+".csv")).exists())
    assert not set(old)&set(new)
    base.P=P;old_data={c:base.load(c,set(cal))[0] for c in old}
    base.P=H;new_data={c:base.load(c,set(cal))[0] for c in new};assert len(old_data)+len(new_data)==587
    tasks=[];meta={"status":"running","attempts":0,"populations":{},"coverage":{},"method":"same V1.3 retrospective 60 events/year, 2025 original and 2026 disjoint stocks; fixed 5/10/15/30 minute cutoffs, 5-minute execution delay; early tick vs minute price/volume/amount; per-window coverage and common verified subset; T+1 and costs; no actual fills or portfolio; no raw trades"}
    per=[]
    for y,dat in (("2025",old_data),("2026",new_data)):
        pop=candidates(dat,cal)[y];meta["populations"][y]=len(pop)
        per.append([(y,c,j) for c,j in random.Random(1300+int(y)).sample(sorted(pop),min(60,len(pop)))])
    a,b=per;tasks=[x for pair in zip(a,b) for x in pair]+a[len(b):]+b[len(a):]
    meta["planned"]=len(tasks);all_data=dict(old_data,**new_data);cov=collections.defaultdict(collections.Counter);agg=collections.defaultdict(list)
    def persist():
        meta["coverage"]={k:dict(v) for k,v in cov.items()};save(O/"coverage.json",meta)
    def report():
        out=[]
        for (y,k,r,scope),v in sorted(agg.items()):
            x=summarize(v,all_data,cal)
            chosen=[a for a in v if a[2]!="filtered"]
            subset=summarize(chosen,all_data,cal)
            x.update(year=y,minutes=k,rule=r,scope=scope,selected=len(chosen),selected_days=subset["days"],selected_promotion_pct=subset["promotion_pct"],selected_known_next=subset["known_next"],selected_closed_rate=100*subset["executions"].get("closed",0)/len(chosen) if chosen else None)
            out.append(x)
        save(O/"summary.json",out);return out
    login=bs.login()
    if login.error_code!="0":raise RuntimeError("minute login")
    try:
        for y,c,j in tasks:
            meta["attempts"]+=1;d=cal[j+1];p=all_data[c];cur=p[cal[j]];coverage=cov[y]
            try:
                rs=bs.query_history_k_data_plus(c,FIELDS,start_date=d,end_date=d,frequency="5",adjustflag="3")
                if rs.error_code!="0":raise ValueError("minute_provider")
                raw=[]
                while rs.next():raw.append(rs.get_row_data())
                if rs.error_code!="0":raise ValueError("minute_provider")
                bars=minute_rows(raw,c,[d]).get(d,{})
                cache={};verified={}
                def fetch(start):
                    if start not in cache:
                        coverage["page_requests"]+=1
                        try:cache[start]=get("trade",{"code":c.split(".")[1],"date":d.replace("-",""),"start":start,"count":PAGE},key)
                        finally:time.sleep(1.1)
                    return cache[start]
                for k,cut in WINDOWS.items():
                    try:
                        rows=prefix(fetch,c.split(".")[1],d.replace("-",""),cut)
                        f=features(rows,bars,cur,k);coverage[str(k)+"m_verified"]+=1
                        s,v=outcome(p,cal,j,bars,k);verified[k]=(f,s,v)
                        for rule in RULES:
                            ok=selected(rule,f);agg[y,k,rule,"all_verified"].append((c,j,s if ok else "filtered",v if ok else None))
                    except HTTPError:raise
                    except ValueError as e:
                        coverage[str(k)+"m_"+str(e) if str(e) in ("identity","count","row","row_time","order","cutoff_not_reached","page_order_or_repeat","short_page_before_cutoff","page_cap","early_bars_missing","early_bars_empty","few_trades","price_crosscheck","unit_or_coverage_mismatch","direction_coverage","provider_shape") else str(k)+"m_value_error"]+=1
                if len(verified)==len(WINDOWS):
                    coverage["common_verified"]+=1
                    for k,(f,s,v) in verified.items():
                        for rule in RULES:
                            ok=selected(rule,f);agg[y,k,rule,"common_verified"].append((c,j,s if ok else "filtered",v if ok else None))
            except HTTPError as e:
                coverage["http_"+str(e.code)]+=1
                if e.code in (401,403,429) or 300<=e.code<400:meta["status"]="stopped_http";break
            except ValueError as e:coverage[str(e) if str(e) in ("identity","count","row","order","cutoff_not_reached","page_order_or_repeat","short_page_before_cutoff","page_cap","early_bars_missing","early_bars_empty","few_trades","price_crosscheck","unit_or_coverage_mismatch","direction_coverage","half_window_empty","minute_provider","minute_metadata","minute_time","minute_values","provider_shape") else "value_error"]+=1
            except Exception as e:coverage[type(e).__name__]+=1
            persist();report()
            if meta["attempts"]%10==0:print("EARLY_TAPE_PROGRESS",json.dumps(meta),flush=True)
    finally:bs.logout()
    if meta["status"]=="running":meta["status"]="finished"
    persist()
    for r in report():print("EARLY_TAPE_RESULT",json.dumps(r),flush=True)
    print("EARLY_TAPE_META",json.dumps(meta),flush=True)
def test():
    def page(times):
        return {"code":0,"data":{"symbol":"sz000001","date":"20261214","count":len(times),"items":[{"time":s,"price":10,"volume":1,"status":1} for s in times]}}
    p=page(["09:25:00","09:30:00","09:34:59","09:35:00","10:00:00"])
    p["data"]["items"][-1]["price"]=None
    rows=prefix(lambda start:p,"000001","20261214",WINDOWS[5])
    assert len(rows)==3
    try:prefix(lambda start:page(["09:25:00"]),"000001","20261214",WINDOWS[5])
    except ValueError as e:assert str(e)=="short_page_before_cutoff"
    else:raise AssertionError("short accepted")
    try:parse(page(["09:31:00","09:30:00"]),"000001","20261214",WINDOWS[5])
    except ValueError as e:assert str(e)=="order"
    else:raise AssertionError("time reversal accepted")
    f=dict(share=.6,support=True,gap=.02)
    assert selected("LOW_GAP_SUPPORT_AND_BUY",f)
    assert not selected("BUY_55",dict(f,share=.54))
    assert ENTRY=={5:"0945",10:"0950",15:"0955",30:"1010"}
    assert all(t in TIMES for t in ENTRY.values())
    print("7 early tape checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    else:main()
