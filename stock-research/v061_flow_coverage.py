"""V0.6.1: bounded historical KLineAPI capital-flow pilot, research only."""
import argparse,csv,datetime as dt,json,math,os,pathlib,random,re,sys,time
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.parse import urlencode
from urllib.error import HTTPError,URLError
OUT=pathlib.Path("stock-flow-pilot")
OUT.mkdir(exist_ok=True)
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
OPENER=build_opener(NoRedirect())
def read(p):
    with open(p,encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))
def save(p,v):
    t=p.with_suffix(".tmp");t.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding="utf-8");t.replace(p)
def parse(payload,code,date):
    if payload.get("code")!=0:raise ValueError("provider_error")
    data=payload.get("data")
    if not isinstance(data,dict):raise ValueError("bad_data")
    # The documented empty response may omit the code.
    if not data.get("items"):raise ValueError("missing_data")
    if str(data.get("code","")).zfill(6)!=code:raise ValueError("code_mismatch")
    rows=[r for r in data["items"] if r.get("日期")==date]
    if len(rows)!=1:raise ValueError("date_mismatch_or_duplicate")
    row=rows[0]; pct=float(row["主力净流入-净占比"]); amount=float(row["主力净流入-净额"])
    if not math.isfinite(pct) or not math.isfinite(amount) or abs(pct)>100 or pct*amount<0:raise ValueError("invalid_values")
    return {"date":date,"code":code,"flow_pct":pct,"flow_amount":amount}
def get(code,date,key):
    req=Request("https://klineapi.com/v1/finance/stock_fund_flow?"+urlencode({"code":code,"date":date}),headers={"X-API-Key":key,"Accept":"application/json"})
    with OPENER.open(req,timeout=15) as r:return parse(json.load(r),code,date)
def run(history):
    key=os.environ.get("KLINE_API_KEY")
    if not key: raise SystemExit("Missing KLINE_API_KEY secret; no requests sent")
    cal=sorted({r["calendar_date"] for r in read(history/"calendar_raw.csv") if r["is_trading_day"]=="1"})
    codes=sorted({r["code"].split(".")[-1] for r in read(history/"sample.csv")})
    assert len(codes)==550 and all(re.fullmatch(r"\d{6}",c) for c in codes)
    picks=random.Random(60601).sample(codes,20)
    # Probe 5 predeclared historical periods; all dates are observed trading dates.
    anchors=["2025-01-15","2025-06-15","2025-12-15","2026-06-15","2026-12-14"]
    dates=[max(d for d in cal if d<=a) for a in anchors]
    requests=[(c,d) for d in dates for c in picks]
    report=dict(source="KLineAPI",stage="coverage_only",planned=len(requests),attempts=0,cached=0,success=0,errors={},coverage_by_date={},status="running")
    save(OUT/"coverage.json",report)
    errors=0
    for c,d in requests:
        path=OUT/(c+"-"+d+".json")
        bucket=report["coverage_by_date"].setdefault(d,{"planned":0,"success":0})
        bucket["planned"]+=1
        if path.exists():
            try:
                v=json.loads(path.read_text()); assert v["date"]==d and v["code"]==c and math.isfinite(v["flow_pct"]) and math.isfinite(v["flow_amount"])
                report["cached"]+=1;report["success"]+=1;bucket["success"]+=1;save(OUT/"coverage.json",report);continue
            except (ValueError,KeyError,AssertionError,TypeError): pass
        if report["attempts"]>=100:break
        report["attempts"]+=1;fatal=False
        try:
            row=get(c,d,key);save(path,row);report["success"]+=1;bucket["success"]+=1;errors=0
        except HTTPError as e:
            reason="http_"+str(e.code);fatal=e.code in (401,403,429) or 300<=e.code<400
            report["errors"][reason]=report["errors"].get(reason,0)+1;errors+=1
        except (ValueError,KeyError,TypeError,URLError,TimeoutError,OSError) as e:
            reason=str(e) if isinstance(e,ValueError) and str(e) in ("provider_error","bad_data","missing_data","code_mismatch","date_mismatch_or_duplicate","invalid_values") else type(e).__name__
            report["errors"][reason]=report["errors"].get(reason,0)+1;errors+=1
        finally:save(OUT/"coverage.json",report)
        if fatal or errors>=10:report["status"]="stopped_on_errors";break
        time.sleep(1.05)
    if report["status"]=="running":report["status"]="finished"
    report["coverage_pct"]=100*report["success"]/len(requests)
    save(OUT/"coverage.json",report);print("FLOW_COVERAGE",json.dumps(report),flush=True)
def normalize_date(value):
    # Only unambiguous calendar dates, never infer date from the request.
    s=str(value).strip()
    for fmt in ("%Y-%m-%d","%Y%m%d","%Y/%m/%d","%Y-%m-%d %H:%M:%S","%Y-%m-%dT%H:%M:%S"):
        try:return dt.datetime.strptime(s,fmt).date().isoformat()
        except ValueError:pass
    return None

def diagnose():
    key=os.environ.get("KLINE_API_KEY")
    if not key:raise SystemExit("Missing KLINE_API_KEY; no requests sent")
    report={"stage":"date_diagnostics","planned":8,"attempts":0,"observations":[]}
    for code in ("600519","000001"):
        for day in ("2025-01-15","2026-06-15","2026-12-14",None):
            params={"code":code}
            if day:params["date"]=day
            item={"code":code,"requested_date":day}
            report["attempts"]+=1
            stop=False
            try:
                req=Request("https://klineapi.com/v1/finance/stock_fund_flow?"+urlencode(params),headers={"X-API-Key":key,"Accept":"application/json"})
                with OPENER.open(req,timeout=15) as response:payload=json.load(response)
                data=payload.get("data") or {}
                rows=data.get("items") or []
                if not isinstance(rows,list):raise ValueError("items is not a list")
                raw=[row.get("日期",row.get("date")) for row in rows if isinstance(row,dict)]
                dates=[normalize_date(v) for v in raw]
                item.update(api_code=payload.get("code"),returned_code=str(data.get("code",""))[:20],
                    row_count=len(rows),first_fields=list(rows[0].keys())[:30] if rows and isinstance(rows[0],dict) else [],
                    raw_date_examples=[str(v)[:40] for v in raw[:3]],earliest=min((d for d in dates if d),default=None),
                    latest=max((d for d in dates if d),default=None),unparsed=sum(d is None for d in dates),
                    matching_rows=dates.count(day) if day else None,
                    distinct_dates=len(set(d for d in dates if d)))
                if day:
                    try:parse(payload,code,day);item["strict_valid"]=True
                    except (ValueError,KeyError,TypeError):item["strict_valid"]=False
            except HTTPError as e:
                item["error"]="http_"+str(e.code);stop=e.code in (401,403,429) or 300<=e.code<400
            except Exception as e:item["error"]=type(e).__name__
            report["observations"].append(item)
            save(OUT/"coverage.json",report)
            print("FLOW_DIAG",json.dumps(item,ensure_ascii=False),flush=True)
            if stop:return
            time.sleep(1.1)
    print("FLOW_DIAG_COMPLETE",report["attempts"],flush=True)

def test():
    d="2025-01-02";c="000001"
    p={"code":0,"data":{"code":"000001","items":[{"日期":d,"主力净流入-净占比":2.1,"主力净流入-净额":123}]}}
    assert parse(p,c,d)["flow_pct"]==2.1
    for bad in [{"code":0,"data":{"items":[]}},{"code":1},p]:
        try:parse(bad,c,"2025-01-03")
        except ValueError:pass
        else:raise AssertionError("bad response accepted")
    assert normalize_date("20250102")=="2025-01-02"
    assert normalize_date("2025-01-02 00:00:00")=="2025-01-02"
    assert normalize_date("not-a-date") is None
    print("7 flow pilot checks passed")
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--history",default="stock-history");ap.add_argument("--selftest",action="store_true");ap.add_argument("--pilot",action="store_true");a=ap.parse_args()
    if a.selftest:test()
    elif a.pilot:run(pathlib.Path(a.history))
    else:diagnose()
