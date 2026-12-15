"""V1.0 provider contract audit: no raw vendor data or keys in output.
Historical requests must echo the requested date, not a current snapshot.
A documented field is not evidence it is populated historically.
"""
import collections,datetime as dt,json,math,os,pathlib,re,sys,time
from urllib.request import Request
from urllib.parse import urlencode
from urllib.error import HTTPError
from v061_flow_coverage import OPENER,read,save
O=pathlib.Path("stock-microstructure-audit");O.mkdir(exist_ok=True)
POOL_FIELDS=("code","board","industry","price","limit_price","lianban","fbt","lbt","zj","zbc","amount","float_capital","turnover_rate")
AUCTION_FIELDS=("code","date","open","vol","amount","change_pct")
def date(v):
    s=str(v)
    try:return dt.datetime.strptime(s,"%Y%m%d" if len(s)==8 else "%Y-%m-%d").strftime("%Y%m%d")
    except ValueError:return None
def numeric(v):return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)
def timevalid(v):
    if not isinstance(v,str):return False
    try:t=dt.time.fromisoformat(v);return dt.time(9,15)<=t<=dt.time(15,1)
    except ValueError:return False
def inspect(payload,kind,wanted=None,code=None):
    if not isinstance(payload,dict) or payload.get("code")!=0:return dict(status="provider_error")
    d=payload.get("data")
    if not isinstance(d,dict):return dict(status="unexpected_shape",data_type=type(d).__name__)
    result={"keys":sorted(d.keys()),"returned_date":date(d.get("date"))}
    if wanted and result["returned_date"]!=wanted:return dict(result,status="date_unverified")
    if kind=="auction_history":
        if "items" in d:
            rows=d["items"];fields=AUCTION_FIELDS
        else:rows=[d];fields=AUCTION_FIELDS
    elif kind in ("limit_up","limit_up_break","lianban"):
        rows=d.get("items");fields=POOL_FIELDS
    else:
        # Live endpoints: inspect shape only; do not claim freshness from request time.
        return dict(result,status="shape_only",timestamp_present=bool(payload.get("timestamp") or d.get("timestamp")),list_lengths={k:len(v) for k,v in d.items() if isinstance(v,list)})
    if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):return dict(result,status="unexpected_rows")
    if not rows:return dict(result,status="empty",rows=0)
    if code and str(d.get("code",""))!=code and not all(str(r.get("code",""))==code for r in rows):return dict(result,status="code_unverified")
    present={f:sum(r.get(f) is not None and r.get(f)!="" for r in rows) for f in fields}
    valid={}
    for f in ("fbt","lbt"): 
        if f in fields:valid[f]=sum(timevalid(r.get(f)) for r in rows)
    for f in ("zj","zbc","lianban","price","limit_price","amount","float_capital","open","vol","change_pct"):
        if f in fields:valid[f]=sum(numeric(r.get(f)) and (f=="change_pct" or r[f]>=0) for r in rows)
    codes=[str(r.get("code","")) for r in rows]
    result.update(status="dated_shape_verified",rows=len(rows),nonnull=present,valid=valid,duplicate_codes=len(codes)-len(set(codes)),declared_count=d.get("count") if numeric(d.get("count")) else None)
    return result
def main():
    key=os.environ.get("KLINE_API_KEY")
    if not key:print("MICRO_BLOCKED missing credential");return
    cal=sorted({r["calendar_date"] for r in read(pathlib.Path("stock-history/calendar_raw.csv")) if r["is_trading_day"]=="1" and r["calendar_date"]<="2026-12-14"})
    days=[next(d for d in cal if d>=target) for target in ("2025-01-02","2025-06-03","2025-12-01","2026-06-01","2026-11-02","2026-12-14")]
    tasks=[]
    for d in days:
        datearg=d.replace("-","")
        for p in ("limit_up","limit_up_break","lianban"):
            tasks.append((p,{"date":datearg},datearg,None))
        for c in ("600519","000001"):
            tasks.append(("auction_history",{"date":datearg,"code":c},datearg,c))
    for p,args in [("orderbook",{"code":"000001"}),("trade",{"code":"000001"}),("plates_zt",{}),("stock_sector",{"code":"000001"}),("up_down_count",{})]:
        tasks.append((p,args,None,None))
    report={"planned":len(tasks),"results":[],"status":"running","method":"bounded dated contract checks; shape-only live probes; no raw payload or credential stored; no evidence of execution prices or history until validated"}
    for p,args,d,c in tasks:
        stop=False
        try:
            req=Request("https://klineapi.com/v1/"+p+"?"+urlencode(args),headers={"X-API-Key":key,"Accept":"application/json"})
            with OPENER.open(req,timeout=20) as r:payload=json.loads(r.read(8_000_001))
            item=inspect(payload,p,d,c)
        except HTTPError as e:
            item=dict(status="http_"+str(e.code));stop=e.code in (401,429) or 300<=e.code<400
        except Exception as e:item=dict(status=type(e).__name__)
        item.update(endpoint=p,requested_date=d,requested_code=c)
        report["results"].append(item);save(O/"audit.json",report);print("MICRO_RESULT",json.dumps(item),flush=True)
        if stop:report["status"]="stopped_on_http";break
        time.sleep(1.1)
    if report["status"]=="running":report["status"]="finished"
    save(O/"audit.json",report)
    print("MICRO_META",json.dumps({"planned":len(tasks),"attempted":len(report["results"]),"status":report["status"],"counts":dict(collections.Counter(r["status"] for r in report["results"]))}),flush=True)
def test():
    p={"code":0,"data":{"date":"20251201","items":[{"code":"000001","fbt":"09:31:00","zj":0,"zbc":1,"lianban":2}]}}
    assert inspect(p,"limit_up","20251201")["valid"]["fbt"]==1
    assert inspect(p,"limit_up","20251202")["status"]=="date_unverified"
    assert inspect({"code":0,"data":{"date":"20251201","items":[]}},"limit_up","20251201")["status"]=="empty"
    assert inspect({"code":0,"data":{"date":"20251201","code":"000002","open":10}},"auction_history","20251201","000001")["status"]=="code_unverified"
    assert not timevalid("23:59:59")
    print("5 microstructure contract checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    else:main()
