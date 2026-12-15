"""V1.0.4: lagged seal + auction + completed opening bar study.
Fixed draw, no outcome selection. Auction assumed published before regular
session; availability timestamp not independently verified. Entry at 09:40 after two completed bars, with conservative slippage.
No actual fill is asserted. No raw vendor data.
"""
import collections,json,os,pathlib,random,statistics,sys,time
from urllib.request import Request
from urllib.parse import urlencode
from urllib.error import HTTPError
import v07_limit_up_study as base
from v10_microstructure_audit import date,numeric
from v102_seal_coverage import pool,seal
from v08_intraday_pilot import minute_rows,TIMES,FIELDS
from v071_limit_rank import fee
from v061_flow_coverage import OPENER,save
P=pathlib.Path("stock-history");H=pathlib.Path("stock-holdout")
O=pathlib.Path("stock-auction-confirm");O.mkdir(exist_ok=True)
def get(endpoint,args,key):
    req=Request("https://klineapi.com/v1/"+endpoint+"?"+urlencode(args),headers={"X-API-Key":key,"Accept":"application/json"})
    with OPENER.open(req,timeout=20) as r:return json.loads(r.read(8_000_001))
def auction(payload,d,c,prevclose):
    if not isinstance(payload,dict) or payload.get("code")!=0:raise ValueError("provider_error")
    x=payload.get("data")
    if not isinstance(x,dict) or date(x.get("date"))!=date(d):raise ValueError("date_mismatch")
    rows=x.get("items")
    if not isinstance(rows,list) or len(rows)!=1 or x.get("count")!=1:raise ValueError("row_count")
    r=rows[0]
    if not isinstance(r,dict) or r.get("code")!=c or date(r.get("date"))!=date(d):raise ValueError("row_identity")
    if not all(numeric(r.get(k)) for k in ("open","amount","vol","change_pct")) or min(r["open"],r["amount"],r["vol"])<=0:raise ValueError("invalid_numeric")
    gap=100*(r["open"]/prevclose-1)
    if abs(gap-r["change_pct"])>.15:raise ValueError("gap_mismatch")
    return gap,r["open"]
def groups(gap,f):
    g="negative" if gap<0 else "0_to_3" if gap<=3 else "3_to_6" if gap<=6 else "above_6"
    return {"all":"ALL","auction_gap":g,"seal_and_gap":f["first_seal"]+":"+g,"breaks_and_gap":f["breaks"]+":"+g}
def confirm(b,auction_open,cur,nxt):
    # Only inspect first two completed five-minute bars and subsequent opening price.
    if not base.continuous(cur,nxt):return "unknown_entry",None
    if any(t not in b for t in TIMES[:3]):return "missing_early_bars",None
    a,z=(b[t] for t in TIMES[:2])
    if abs(a["o"]-auction_open)>=.011:return "auction_open_mismatch",None
    if any(r["v"]<=0 or r["h"]>nxt["up"]+.005 or r["l"]<nxt["dn"]-.005 for r in (a,z)):return "invalid_early_bars",None
    if z["c"]<a["o"] or z["c"]<=cur["c"]:return "filtered_confirmation",None
    op=b[TIMES[2]]["o"]
    if op<=nxt["dn"]+.005 or op>=nxt["up"]-.005:return "blocked_entry",None
    return "eligible",op
def execute(p,cal,j,op):
    n=p[cal[j+1]]
    buy=min(n["up"],op*1.001);q=int(3000//(100*buy))*100
    while q>0 and q*buy+fee(q*buy)>3000:q-=100
    if not q:return "unaffordable",None
    cost=q*buy+fee(q*buy);prev=n
    for d in cal[j+2:]:
        r=p.get(d)
        if not base.continuous(prev,r):return "unresolved_exit",None
        if r["o"]<=r["dn"]+.005:prev=r;continue
        sell=max(r["dn"],r["o"]*.999)
        return "closed",(q*sell-fee(q*sell,True))/cost-1
    return "unresolved_exit",None
def summarize(a,data,cal):
    counts=collections.Counter();v=[];known=hit=0
    for c,j,s,ret in a:
        counts[s]+=1
        if ret is not None:v.append(ret)
        p=data[c];n=p.get(cal[j+1])
        if base.continuous(p.get(cal[j]),n):known+=1;hit+=int(n["board"])
    return dict(events=len(a),days=len({j for c,j,s,r in a}),known_next=known,promotion_pct=100*hit/known if known else None,executions=dict(counts),mean_closed_pct=100*statistics.mean(v) if v else None,win_pct=100*sum(r>0 for r in v)/len(v) if v else None,stress_opportunity_pct=100*(sum(v)-counts["unresolved_exit"])/len(a) if a else None)
def main():
    import baostock as bs
    key=os.environ.get("KLINE_API_KEY")
    if not key:print("AUCTION_BLOCKED missing credential");return
    cal=sorted({r["calendar_date"] for r in base.read(P/"calendar_raw.csv") if r["is_trading_day"]=="1" and r["calendar_date"]<="2026-12-14"})
    codes=[r["code"] for r in base.read(P/"sample.csv") if r["code"].startswith(("sh.60","sz.00"))]
    base.P=P;data={c:base.load(c,set(cal))[0] for c in codes}
    new=json.loads((H/"sample.json").read_text());assert not set(codes)&set(new)
    base.P=H;data.update({c:base.load(c,set(cal))[0] for c in new if (H/(c+".csv")).exists()})
    assert len(data)==587
    short={c.split(".")[1]:c for c in data}
    candidates=collections.defaultdict(list);coverage=collections.Counter();agg=collections.defaultdict(list)
    report={"pool_days":0,"candidate_counts":{},"auction_attempts":0,"coverage":{},"status":"running"}
    def persist():
        report["coverage"]=dict(coverage);save(O/"coverage.json",report)
    login=bs.login()
    if login.error_code!="0":raise RuntimeError("BaoStock login failed")
    try:
        for j,d in enumerate(cal):
            if d<"2026-11-03" or j+2>=len(cal):continue
            rows=pool(get("limit_up",{"date":d.replace("-","")},key),d)
            report["pool_days"]+=1
            for r in rows:
                c=short.get(r["code"]);f=seal(r)
                if not c or not f or j<20:continue
                x=data[c].get(d)
                if x is None or not x["board"] or not numeric(r.get("price")) or abs(x["c"]-r["price"])>=.011:continue
                hist=[data[c].get(t) for t in cal[j-20:j+1]]
                if not all(base.continuous(a,b) for a,b in zip(hist,hist[1:])):continue
                streak=0
                for b in reversed(hist):
                    if not b["board"]:break
                    streak+=1
                if streak==21 or not numeric(r.get("lianban")) or r["lianban"]!=streak:continue
                candidates["FIRST" if streak==1 else "SECOND_PLUS"].append((c,j,f))
            persist();time.sleep(1.1)
        report["candidate_counts"]={k:len(v) for k,v in candidates.items()}
        tasks=[]
        for stage,a in sorted(candidates.items()):
            # Fixed seed and capped count by stage; no next-day returns consulted.
            tasks.extend((stage,c,j,f) for c,j,f in random.Random(10301).sample(sorted(a,key=lambda x:(x[1],x[0])),min(70,len(a))))
        report["planned"]=len(tasks);persist()
        for stage,c,j,f in tasks:
            report["auction_attempts"]+=1;d=cal[j+1];p=data[c];cur=p[cal[j]];n=p.get(d)
            try:
                gap,op=auction(get("auction_history",{"date":d.replace("-",""),"code":c.split(".")[1]},key),d,c.split(".")[1],cur["c"])
                coverage["valid_auction"]+=1
                if n is not None:
                    coverage["daily_open_compared"]+=1
                    if abs(n["o"]-op)>=.011:coverage["daily_open_difference"]+=1
                # Query only same-day five-minute bars; no full-day OHLC gate.
                try:
                    rs=bs.query_history_k_data_plus(c,FIELDS,start_date=d,end_date=d,frequency="5",adjustflag="3")
                    if rs.error_code!="0":raise ValueError("minute_provider")
                    raw=[]
                    while rs.next():raw.append(rs.get_row_data())
                    if rs.error_code!="0":raise ValueError("minute_provider")
                    bars=minute_rows(raw,c,[d]).get(d,{})
                    s,entry=confirm(bars,op,cur,n)
                    if entry is not None:s,ret=execute(p,cal,j,entry)
                    else:ret=None
                except Exception:
                    s,ret="minute_error",None
                coverage["entry_"+s]+=1
                for k,g in groups(gap,f).items():agg[stage,k,g].append((c,j,s,ret))
                if (f["first_seal"]=="afternoon" or f["breaks"]!="0") and 0<=gap<=3:
                    agg[stage,"fixed_rule","weak_seal_low_gap"].append((c,j,s,ret))
            except HTTPError as e:
                coverage["http_"+str(e.code)]+=1
                if e.code in (401,403,429) or 300<=e.code<400:report["status"]="stopped_on_http";break
            except (ValueError,KeyError,TypeError) as e:
                reason=str(e) if str(e) in ("provider_error","date_mismatch","row_count","row_identity","invalid_numeric","gap_mismatch") else type(e).__name__
                coverage[reason]+=1
            except Exception as e:coverage[type(e).__name__]+=1
            persist()
            if report["auction_attempts"]%10==0:print("CONFIRM_PROGRESS",report["auction_attempts"],dict(coverage),flush=True)
            time.sleep(1.1)
    except HTTPError as e:report["status"]="pool_http_"+str(e.code)
    except Exception as e:report["status"]="pool_"+type(e).__name__
    finally:bs.logout()
    if report["status"]=="running":report["status"]="finished"
    report["method"]="prior close seal features and next-session auction gap; auction timestamp not verified; two completed 5-minute bars, 09:40 hypothetical entry, T+1 delayed exit; 3000 yuan lot and fees; small retrospective sample; no portfolio; auction vs opening bar cross-check only; no raw data retained"
    persist()
    results=[]
    for (stage,k,g),a in sorted(agg.items()):
        r=summarize(a,data,cal);r.update(stage=stage,factor=k,group=g);results.append(r)
        if k=="all" or len(a)>=10:print("CONFIRM_FACTOR",json.dumps(r),flush=True)
    save(O/"summary.json",results);print("CONFIRM_META",json.dumps(report),flush=True)
def test():
    p={"code":0,"data":{"date":"20261214","count":1,"items":[{"date":"2026-12-14","code":"000001","open":10.2,"amount":100000,"vol":9800,"change_pct":2}]}}
    assert abs(auction(p,"20261214","000001",10)[0]-2)<1e-8
    try:auction(p,"20261214","000002",10)
    except ValueError:pass
    else:raise AssertionError("wrong code accepted")
    try:auction(p,"20261214","000001",11)
    except ValueError:pass
    else:raise AssertionError("wrong gap accepted")
    assert groups(2,{"first_seal":"before_1000","breaks":"0"})["auction_gap"]=="0_to_3"
    cur=dict(c=10);n=dict(pc=10,up=11,dn=9)
    b={t:dict(o=10.2,h=10.3,l=10.1,c=10.25,v=100) for t in TIMES[:3]}
    assert confirm(b,10.2,cur,n)==("eligible",10.2)
    assert confirm(b,10.3,cur,n)[0]=="auction_open_mismatch"
    assert confirm({},10.2,cur,n)[0]=="missing_early_bars"
    print("7 auction confirmation checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    else:main()
