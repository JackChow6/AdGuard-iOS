"""V1.0.3: lagged seal quality + next-session auction study.
Fixed draw, no outcome selection. Auction assumed published before regular
session; availability timestamp not independently verified. Next regular
open is hypothetical execution, not an auction fill. No raw vendor data.
"""
import collections,json,os,pathlib,random,statistics,sys,time
from urllib.request import Request
from urllib.parse import urlencode
from urllib.error import HTTPError
import v07_limit_up_study as base
from v10_microstructure_audit import date,numeric
from v102_seal_coverage import pool,seal,summarize
from v061_flow_coverage import OPENER,save
P=pathlib.Path("stock-history");H=pathlib.Path("stock-holdout")
O=pathlib.Path("stock-auction-pilot");O.mkdir(exist_ok=True)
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
def main():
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
            tasks.extend((stage,c,j,f) for c,j,f in random.Random(10301).sample(sorted(a,key=lambda x:(x[1],x[0])),min(100,len(a))))
        report["planned"]=len(tasks);persist()
        for stage,c,j,f in tasks:
            report["auction_attempts"]+=1;d=cal[j+1];p=data[c];cur=p[cal[j]];n=p.get(d)
            try:
                gap,op=auction(get("auction_history",{"date":d.replace("-",""),"code":c.split(".")[1]},key),d,c.split(".")[1],cur["c"])
                coverage["valid_auction"]+=1
                if n is not None:
                    coverage["daily_open_compared"]+=1
                    if abs(n["o"]-op)>=.011:coverage["daily_open_difference"]+=1
                # Open comparison is an audit, NOT a future-dependent selection gate.
                for k,g in groups(gap,f).items():agg[stage,k,g].append((c,j))
            except HTTPError as e:
                coverage["http_"+str(e.code)]+=1
                if e.code in (401,403,429) or 300<=e.code<400:report["status"]="stopped_on_http";break
            except (ValueError,KeyError,TypeError) as e:
                reason=str(e) if str(e) in ("provider_error","date_mismatch","row_count","row_identity","invalid_numeric","gap_mismatch") else type(e).__name__
                coverage[reason]+=1
            except Exception as e:coverage[type(e).__name__]+=1
            persist()
            if report["auction_attempts"]%10==0:print("AUCTION_PROGRESS",report["auction_attempts"],dict(coverage),flush=True)
            time.sleep(1.1)
    except HTTPError as e:report["status"]="pool_http_"+str(e.code)
    except Exception as e:report["status"]="pool_"+type(e).__name__
    if report["status"]=="running":report["status"]="finished"
    report["method"]="prior close seal features and next-session auction gap; auction timestamp not verified; hypothetical regular open entry and T+1 exit; 3000 yuan lot and fees; small recent retrospective sample; no portfolio; audit opening discrepancy without gating on it; no raw data retained"
    persist()
    results=[]
    for (stage,k,g),a in sorted(agg.items()):
        r=summarize(a,data,cal);r.update(stage=stage,factor=k,group=g);results.append(r)
        if k=="all" or len(a)>=10:print("AUCTION_FACTOR",json.dumps(r),flush=True)
    save(O/"summary.json",results);print("AUCTION_META",json.dumps(report),flush=True)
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
    print("4 auction pilot checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    else:main()
