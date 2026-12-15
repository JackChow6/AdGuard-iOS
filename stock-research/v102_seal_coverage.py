"""V1.0.2: recent dated limit-pool coverage and end-of-day seal factor pilot.
No raw provider responses retained. Do not use closing seal fields for earlier
intraday entries. Price joins independently checked against sampled daily data.
"""
import collections,datetime as dt,json,os,pathlib,re,statistics,sys,time
from urllib.request import Request
from urllib.parse import urlencode
from urllib.error import HTTPError
import v07_limit_up_study as base
from v10_microstructure_audit import date,numeric,timevalid
from v061_flow_coverage import OPENER,save
from v072_limit_hold import simulate
P=pathlib.Path("stock-history");H=pathlib.Path("stock-holdout")
O=pathlib.Path("stock-seal-pilot");O.mkdir(exist_ok=True)
def pool(payload,d):
    if not isinstance(payload,dict) or payload.get("code")!=0:raise ValueError("provider_error")
    x=payload.get("data")
    if not isinstance(x,dict) or date(x.get("date"))!=date(d):raise ValueError("date_mismatch")
    rows=x.get("items")
    if not isinstance(rows,list) or x.get("count")!=len(rows):raise ValueError("count_mismatch")
    codes=[r.get("code") for r in rows if isinstance(r,dict)]
    if len(codes)!=len(rows) or any(not isinstance(c,str) or not re.fullmatch(r"\d{6}",c) for c in codes) or len(set(codes))!=len(codes):raise ValueError("invalid_codes")
    return rows
def seal(r):
    a,b=r.get("fbt"),r.get("lbt")
    if not timevalid(a) or not timevalid(b):return None
    a,b=dt.time.fromisoformat(a),dt.time.fromisoformat(b)
    z=r.get("zbc");cash=r.get("zj")
    if a>b or not numeric(z) or z<0 or int(z)!=z or not numeric(cash) or cash<0:return None
    return {"first_seal":"before_1000" if a<dt.time(10) else "1000_to_1130" if a<=dt.time(11,30) else "afternoon",
            "breaks":"0" if z==0 else "1" if z==1 else "2_plus",
            "reseal":"same_time" if a==b else "later",
            "all":"ALL"}
def summarize(rows,data,cal):
    counts=collections.Counter();v=[];gaps=[];hit=0
    for c,j in rows:
        p=data[c];n=p.get(cal[j+1]);cur=p.get(cal[j])
        if base.continuous(cur,n):gaps.append(n["o"]/cur["c"]-1);hit+=int(n["board"])
        s,r,_=simulate(p,cal,j,"FIXED");counts[s]+=1
        if r is not None:v.append(r)
    return dict(events=len(rows),days=len({j for c,j in rows}),known_next=len(gaps),promotion_pct=100*hit/len(gaps) if gaps else None,mean_gap_pct=100*statistics.mean(gaps) if gaps else None,executions=dict(counts),mean_closed_pct=100*statistics.mean(v) if v else None,stress_opportunity_pct=100*(sum(v)-counts["unresolved_exit"])/len(rows) if rows else None)
def main():
    key=os.environ.get("KLINE_API_KEY")
    if not key:print("SEAL_BLOCKED missing credential");return
    cal=sorted({r["calendar_date"] for r in base.read(P/"calendar_raw.csv") if r["is_trading_day"]=="1" and r["calendar_date"]<="2026-12-14"})
    assert cal[-1]=="2026-12-14"
    codes=[r["code"] for r in base.read(P/"sample.csv") if r["code"].startswith(("sh.60","sz.00"))]
    base.P=P;data={c:base.load(c,set(cal))[0] for c in codes}
    new=json.loads((H/"sample.json").read_text());assert not set(codes)&set(new)
    base.P=H;data.update({c:base.load(c,set(cal))[0] for c in new if (H/(c+".csv")).exists()})
    assert len(data)==587
    short={c.split(".")[1]:c for c in data}
    tasks=cal[-40:];report={"planned":len(tasks),"sample":len(data),"dates":[],"status":"running"}
    agg=collections.defaultdict(list);consecutive=0
    for d in tasks:
        j=cal.index(d);out={"date":d};stop=False
        try:
            req=Request("https://klineapi.com/v1/limit_up?"+urlencode({"date":d.replace("-","")}),headers={"X-API-Key":key,"Accept":"application/json"})
            with OPENER.open(req,timeout=20) as res:rows=pool(json.loads(res.read(8_000_001)),d)
            cov=collections.Counter();found=set()
            for r in rows:
                c=short.get(r["code"]);f=seal(r);cov["rows"]+=1
                for k in ("fbt","lbt","zj","zbc","lianban"):
                    if r.get(k) is not None and r.get(k)!="":cov[k+"_present"]+=1
                if f:cov["valid_seal"]+=1
                if not c:continue
                found.add(c);cov["sample_pool"]+=1
                x=data[c].get(d)
                if x is None:cov["no_valid_daily"]+=1;continue
                if not x["board"] or not numeric(r.get("price")) or abs(x["c"]-r["price"])>=.011:
                    cov["price_or_board_mismatch"]+=1;continue
                cov["matched_board"]+=1
                if not f:continue
                cov["matched_seal"]+=1
                # Locally reconstruct anchored streak; vendor count is diagnostic.
                if j<20:continue
                hist=[data[c].get(t) for t in cal[j-20:j+1]]
                if not all(base.continuous(a,b) for a,b in zip(hist,hist[1:])):continue
                streak=0
                for row in reversed(hist):
                    if not row["board"]:break
                    streak+=1
                if streak==len(hist) or j+1>=len(cal):continue
                stage="FIRST" if streak==1 else "SECOND" if streak==2 else "THIRD_PLUS"
                if numeric(r.get("lianban")) and r["lianban"]!=streak:cov["streak_mismatch"]+=1;continue
                for k,v in f.items():agg[stage,k,v].append((c,j))
            expected={c for c,p in data.items() if p.get(d) is not None and p[d]["board"]}
            cov["sample_daily_boards"]=len(expected);cov["daily_boards_absent_pool"]=len(expected-found)
            out.update(status="ok",counts=dict(cov));consecutive=0
        except HTTPError as e:out["status"]="http_"+str(e.code);stop=e.code in (401,403,429) or 300<=e.code<400;consecutive+=1
        except Exception as e:out["status"]=type(e).__name__;consecutive+=1
        report["dates"].append(out);save(O/"coverage.json",report);print("SEAL_DAY",json.dumps(out),flush=True)
        if stop or consecutive>=5:report["status"]="stopped";break
        time.sleep(1.1)
    if report["status"]=="running":report["status"]="finished"
    report["seal_days"]=sum(x.get("counts",{}).get("valid_seal",0)>0 for x in report["dates"])
    report["matched_seal_events"]=sum(x.get("counts",{}).get("matched_seal",0) for x in report["dates"])
    report["method"]="recent 40 sessions; dated complete provider pool; 587 sampled main-board stocks; price and board cross-check; locally anchored streak; end-of-day factors only; no exact execution fills; not independent validation; no seal money ratio until units verified"
    save(O/"coverage.json",report)
    results=[]
    for (stage,k,g),rows in sorted(agg.items()):
        v=summarize(rows,data,cal);v.update(stage=stage,factor=k,group=g);results.append(v)
        print("SEAL_FACTOR",json.dumps(v),flush=True)
    save(O/"summary.json",results)
    print("SEAL_META",json.dumps({k:v for k,v in report.items() if k!="dates"}),flush=True)
def test():
    r=dict(code="000001",fbt="09:30:00",lbt="10:00:00",zbc=1,zj=100)
    assert seal(r)["first_seal"]=="before_1000"
    assert seal(dict(r,zj=None)) is None
    assert seal(dict(r,lbt="09:20:00")) is None
    p={"code":0,"data":{"date":"20261214","count":1,"items":[r]}}
    assert pool(p,"2026-12-14")==[r]
    try:pool(p,"2026-12-11")
    except ValueError:pass
    else:raise AssertionError("date mismatch accepted")
    print("5 seal factor checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    else:main()
