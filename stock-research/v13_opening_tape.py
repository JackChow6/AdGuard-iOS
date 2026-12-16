"""V1.3: predeclared opening tape study, disjoint stocks and years.
2025 original sample vs 2026 holdout. No tuning, no raw vendor rows exported.
Trades before 10:00 only; 10:05 bar open is a hypothetical fill.
"""
import collections,datetime as dt,json,math,os,pathlib,random,statistics,sys,time
from urllib.error import HTTPError
import v07_limit_up_study as base
from v08_intraday_pilot import candidates,minute_rows,TIMES,FIELDS
from v104_auction_confirm import execute,summarize
from v12_depth_audit import get,data,validtime
from v10_microstructure_audit import date,numeric
from v061_flow_coverage import save
O=pathlib.Path("stock-tape-study");O.mkdir(exist_ok=True)
P=pathlib.Path("stock-history");H=pathlib.Path("stock-holdout")
PAGE=500;MAX_PAGES=8
START=dt.time(9,30);END=dt.time(10);EARLIEST=dt.time(9,15)
def parse(p,c,d):
    a=data(p);sym=("sh" if c.startswith("60") else "sz")+c
    if a.get("symbol")!=sym or date(a.get("date"))!=d:raise ValueError("identity")
    rows=a.get("items")
    if not isinstance(rows,list) or len(rows)>PAGE or a.get("count")!=len(rows):raise ValueError("count")
    out=[]
    for r in rows:
        if not isinstance(r,dict) or not validtime(r.get("time")) or not all(numeric(r.get(k)) for k in ("price","volume","status")):raise ValueError("row")
        p,v,s=r["price"],r["volume"],r["status"];t=dt.time.fromisoformat(r["time"])
        if p<=0 or v<=0 or int(s)!=s or t.tzinfo is not None:raise ValueError("row")
        out.append((t,p,v,int(s)))
    if any(x[0]>y[0] for x,y in zip(out,out[1:])):raise ValueError("order")
    return out
def prefix(fetch):
    out=[];last=None
    for k in range(MAX_PAGES):
        rows=fetch(k*PAGE)
        if not rows:raise ValueError("cutoff_not_reached")
        if last is not None and (rows==last or rows[0][0]<out[-1][0]):raise ValueError("page_order_or_repeat")
        out.extend(rows);last=rows
        if rows[-1][0]>=END:return [r for r in out if EARLIEST<=r[0]<END],k+1
        if len(rows)!=PAGE:raise ValueError("short_page_before_cutoff")
    raise ValueError("page_cap")
def features(rows,bars,cur):
    if any(t not in bars for t in TIMES[:6]):raise ValueError("early_bars_missing")
    early=[bars[t] for t in TIMES[:6]]
    if any(b["v"]<=0 or b["a"]<=0 for b in early):raise ValueError("early_bars_empty")
    reg=[r for r in rows if START<=r[0]<END]
    if len(reg)<20 or not rows:raise ValueError("few_trades")
    lo=min(b["l"] for b in early);hi=max(b["h"] for b in early)
    if abs(rows[0][1]-early[0]["o"])>=.011 or any(not lo-.011<=r[1]<=hi+.011 for r in rows):raise ValueError("price_crosscheck")
    # Conservative check on early-window volume AND turnover; allow 5% for boundary conventions.
    shares=sum(r[2] for r in rows)*100
    amount=sum(r[1]*r[2] for r in rows)*100
    vr=shares/sum(b["v"] for b in early);ar=amount/sum(b["a"] for b in early)
    if not .95<=vr<=1.05 or not .95<=ar<=1.05:raise ValueError("unit_or_coverage_mismatch")
    def direction(a):
        buy=sum(r[1]*r[2] for r in a if r[3]==1);sell=sum(r[1]*r[2] for r in a if r[3]==0);total=sum(r[1]*r[2] for r in a)
        if not total or (buy+sell)/total<.8:raise ValueError("direction_coverage")
        return buy/(buy+sell)
    left=[r for r in reg if r[0]<dt.time(9,45)];right=[r for r in reg if r[0]>=dt.time(9,45)]
    if len(left)<5 or len(right)<5:raise ValueError("half_window_empty")
    f=direction(reg);a=direction(left);b=direction(right)
    gap=early[0]["o"]/cur["c"]-1
    support=early[-1]["c"]>=early[0]["o"] and early[-1]["c"]>cur["c"]
    return dict(share=f,first=a,second=b,support=support,gap=gap,vol_ratio=vr,amount_ratio=ar)
RULES=("BASE","PRICE_SUPPORT","BUY_55","BOTH_HALVES_55","SUPPORT_AND_BUY","LOW_GAP_SUPPORT_AND_BUY")
def selected(rule,f):
    return {"BASE":True,"PRICE_SUPPORT":f["support"],"BUY_55":f["share"]>=.55,"BOTH_HALVES_55":min(f["first"],f["second"])>=.55,"SUPPORT_AND_BUY":f["support"] and f["share"]>=.55,"LOW_GAP_SUPPORT_AND_BUY":0<=f["gap"]<=.03 and f["support"] and f["share"]>=.55}[rule]
def outcome(p,cal,j,bars):
    n=p.get(cal[j+1]);cur=p[cal[j]]
    if not base.continuous(cur,n):return "unknown_entry",None
    # 10:05 is the open of the bar ending at 10:10. A full 5-minute delay follows the feature cutoff.
    if "1010" not in bars:return "unknown_entry",None
    op=bars["1010"]["o"]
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
    tasks=[];meta={"status":"running","attempts":0,"populations":{},"coverage":{},"method":"2025 original stocks, 2026 disjoint stocks; 60 random first-board events/year; fixed rules; early tick vs minute price/volume/amount check; 10:05 simulated entry; T+1 and costs; no portfolio or actual fills; no raw trade data"}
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
        for (y,r),v in sorted(agg.items()):
            x=summarize(v,all_data,cal)
            chosen=[a for a in v if a[2]!="filtered"]
            subset=summarize(chosen,all_data,cal)
            x.update(year=y,rule=r,selected=len(chosen),selected_promotion_pct=subset["promotion_pct"],selected_known_next=subset["known_next"])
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
                if any(t not in bars for t in TIMES[:6]):raise ValueError("early_bars_missing")
                def fetch(start):
                    coverage["page_requests"]+=1
                    try:return parse(get("trade",{"code":c.split(".")[1],"date":d.replace("-",""),"start":start,"count":PAGE},key),c.split(".")[1],d.replace("-",""))
                    finally:time.sleep(1.1)
                rows,np=prefix(fetch);coverage["cutoff_reached"]+=1
                f=features(rows,bars,cur);coverage["crosschecked"]+=1
                s,v=outcome(p,cal,j,bars)
                for rule in RULES:
                    # Each rule uses identical verified opportunities; unavailable data never interpreted as weak buying.
                    ok=selected(rule,f);agg[y,rule].append((c,j,s if ok else "filtered",v if ok else None))
            except HTTPError as e:
                coverage["http_"+str(e.code)]+=1
                if e.code in (401,403,429) or 300<=e.code<400:meta["status"]="stopped_http";break
            except ValueError as e:coverage[str(e) if str(e) in ("identity","count","row","order","cutoff_not_reached","page_order_or_repeat","short_page_before_cutoff","page_cap","early_bars_missing","early_bars_empty","few_trades","price_crosscheck","unit_or_coverage_mismatch","direction_coverage","half_window_empty","minute_provider","minute_metadata","minute_time","minute_values","provider_shape") else "value_error"]+=1
            except Exception as e:coverage[type(e).__name__]+=1
            persist();report()
            if meta["attempts"]%10==0:print("TAPE_PROGRESS",json.dumps(meta),flush=True)
    finally:bs.logout()
    if meta["status"]=="running":meta["status"]="finished"
    persist()
    for r in report():print("TAPE_RESULT",json.dumps(r),flush=True)
    print("TAPE_META",json.dumps(meta),flush=True)
def test():
    t=lambda s:dt.time.fromisoformat(s)
    rows=[(t("09:30:00"),10,1,1)]*499+[(t("09:59:59"),10,1,0)]
    x,n=prefix(lambda start:rows if start==0 else [(t("10:00:00"),10,1,0)])
    assert len(x)==500 and n==2
    try:prefix(lambda start:rows)
    except ValueError as e:assert str(e)=="page_order_or_repeat"
    else:raise AssertionError("repeat accepted")
    try:prefix(lambda start:rows[:1])
    except ValueError as e:assert str(e)=="short_page_before_cutoff"
    else:raise AssertionError("short page accepted")
    f=dict(share=.6,first=.7,second=.5,support=True,gap=.02)
    assert selected("SUPPORT_AND_BUY",f) and not selected("BOTH_HALVES_55",f)
    assert selected("LOW_GAP_SUPPORT_AND_BUY",f)
    assert TIMES[:8]==["0935","0940","0945","0950","0955","1000","1005","1010"]
    print("6 opening tape checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    else:main()
