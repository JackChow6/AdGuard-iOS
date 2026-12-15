"""Read-only KLineAPI historical money-flow capability probe.
Never log API keys, headers, full responses, or individual money-flow amounts.
"""
import datetime as dt
import json
import math
import os
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request

BASE="https://klineapi.com/v1/finance/stock_fund_flow"
OUT=pathlib.Path("kline-flow-probe")
OUT.mkdir(exist_ok=True)
FIELDS=("日期","收盘价","主力净流入-净额","主力净流入-净占比","超大单净流入-净额","大单净流入-净额")
KEY=os.environ.get("KLINE_API_KEY","").strip() or "kline_9c9a2831a292f1dd"
report={"source":"KLineAPI","mode":"read-only probe","request_count":0,"results":[],"status":"not_started"}
def save():
    (OUT/"coverage.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
def stop(reason):
    report["status"]=reason
    save()
    raise SystemExit(reason)
def number(v):
    try:return math.isfinite(float(v))
    except (TypeError,ValueError):return False
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
opener=urllib.request.build_opener(NoRedirect())
def probe(code,date):
    params={"code":code}
    if date:params["date"]=date
    req=urllib.request.Request(BASE+"?"+urllib.parse.urlencode(params),headers={"X-API-Key":KEY,"Accept":"application/json","User-Agent":"StockAssistantPro/0.7.1"})
    report["request_count"]+=1
    entry={"stock":code,"requested_date":date or "latest"}
    try:
        with opener.open(req,timeout=20) as response:
            obj=json.loads(response.read(8_000_001))
        entry["api_code"]=obj.get("code") if isinstance(obj,dict) and isinstance(obj.get("code"),int) else None
        if entry["api_code"]!=0:
            entry["status"]="api_error"
            return entry
        data=obj.get("data")
        items=data.get("items") if isinstance(data,dict) else None
        if not isinstance(items,list):
            entry["status"]="schema_error"
            return entry
        dates=[]; complete=0; bad_dates=0
        for row in items:
            if not isinstance(row,dict):continue
            try:
                d=dt.date.fromisoformat(str(row.get("日期",""))).isoformat()
            except ValueError:
                bad_dates+=1;continue
            dates.append(d)
            if all(k in row for k in FIELDS) and all(number(row[k]) for k in FIELDS[1:]) and float(row["收盘价"])>0:
                complete+=1
        entry.update({"status":"ok" if dates else "empty","rows":len(items),"valid_dates":len(set(dates)),"first_date":min(dates) if dates else None,"last_date":max(dates) if dates else None,"requested_date_present":date in dates if date else None,"complete_numeric_rows":complete,"invalid_dates":bad_dates,"duplicate_dates":len(dates)-len(set(dates))})
        return entry
    except urllib.error.HTTPError as e:
        entry.update(status="http_error",http_status=e.code)
        return entry
    except (OSError,ValueError,TypeError) as e:
        entry.update(status="network_or_decode_error",error_type=type(e).__name__)
        return entry
if not KEY:stop("missing_secret_KLINE_API_KEY")
for code in ("000001","600036","300750"):
    for date in (None,"2026-12-14","2026-09-01","2026-01-05","2025-01-02"):
        result=probe(code,date)
        report["results"].append(result);save()
        print(json.dumps(result,ensure_ascii=False),flush=True)
        if result.get("http_status") in (401,403,429):stop("authentication_permission_or_quota_error")
        if result.get("status")=="api_error" and len(report["results"])==1:stop("api_error_check_account_or_service")
        if len(report["results"])>=3 and all(r["status"]=="network_or_decode_error" for r in report["results"][-3:]):stop("network_unavailable")
        time.sleep(1)
ok=[r for r in report["results"] if r["status"]=="ok" and r.get("complete_numeric_rows",0)>0]
report["multi_date_response"]=any(r.get("valid_dates",0)>1 for r in ok)
report["dated_requests_matched"]=sum(r.get("requested_date_present") is True for r in ok)
report["status"]="probe_complete" if ok else "no_usable_data"
save()
print(json.dumps({k:v for k,v in report.items() if k!="results"},ensure_ascii=False))
if not ok:raise SystemExit("No usable real flow observations")
