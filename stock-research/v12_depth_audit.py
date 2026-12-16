"""Bounded live shape and historical trade pagination audit. No raw rows saved."""
import collections,datetime as dt,json,math,os,pathlib,re,time
from urllib.request import Request
from urllib.parse import urlencode
from urllib.error import HTTPError
from v061_flow_coverage import OPENER,save
from v10_microstructure_audit import date,numeric
O=pathlib.Path("stock-depth-audit");O.mkdir(exist_ok=True)
def get(endpoint,args,key):
    req=Request("https://klineapi.com/v1/"+endpoint+"?"+urlencode(args),headers={"X-API-Key":key,"Accept":"application/json"})
    with OPENER.open(req,timeout=20) as r:return json.loads(r.read(4_000_001))
def validtime(v):
    if not isinstance(v,str):return False
    try:dt.time.fromisoformat(v);return True
    except ValueError:return False
def data(p):
    if not isinstance(p,dict) or p.get("code")!=0 or not isinstance(p.get("data"),dict):raise ValueError("provider_shape")
    return p["data"]
def book(p,c):
    d=data(p);sym=("sh" if c.startswith("60") else "sz")+c
    if d.get("code")!=c or d.get("symbol")!=sym:raise ValueError("identity")
    o={"keys":sorted(d),"time_valid":validtime(d.get("time")),"response_timestamp_present":bool(p.get("timestamp")),"levels":{}}
    for k in ("bid","ask"):
        rows=d.get(k)
        if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):raise ValueError("levels")
        o["levels"][k]={"count":len(rows),"numeric":sum(numeric(r.get("price")) and numeric(r.get("volume")) and min(r["price"],r["volume"])>=0 for r in rows)}
    o["date_independently_verified"]=False
    return o
def trade(p,c,d):
    a=data(p);sym=("sh" if c.startswith("60") else "sz")+c
    if a.get("symbol")!=sym or date(a.get("date"))!=d:raise ValueError("identity_or_date")
    rows=a.get("items")
    if not isinstance(rows,list) or len(rows)>100 or len(rows)!=a.get("count"):raise ValueError("count")
    times=[];sides=collections.Counter()
    for r in rows:
        if not isinstance(r,dict) or not validtime(r.get("time")) or not all(numeric(r.get(k)) and r[k]>0 for k in ("price","volume")) or not numeric(r.get("status")) or int(r["status"])!=r["status"]:raise ValueError("invalid_row")
        times.append(dt.time.fromisoformat(r["time"]));sides[str(r["status"])]+=1
    return {"count":len(rows),"ordered":all(x<=y for x,y in zip(times,times[1:])),"first":times[0].isoformat() if times else None,"last":times[-1].isoformat() if times else None,"directions":dict(sides)},rows
def main():
    key=os.environ.get("KLINE_API_KEY")
    if not key:print("DEPTH_BLOCKED missing credential");return
    report={"books":[],"pages":[],"status":"running","method":"two stocks, latest five levels and two historical dates with 100-row pages; no trade rows retained; page difference is not proof of completeness; volume units not independently checked"}
    stop=False
    for c in ("000001","600519"):
        try:r=book(get("orderbook",{"code":c},key),c);r["status"]="parsed"
        except HTTPError as e:r={"status":"http_"+str(e.code)};stop=e.code in (401,403,429)
        except Exception as e:r={"status":type(e).__name__}
        r["code"]=c;report["books"].append(r);print("DEPTH_BOOK",json.dumps(r),flush=True)
        if stop:break
        time.sleep(1.1)
        for d in ("20250102","20261214"):
            prev=None
            for start in (0,100):
                try:
                    a,rows=trade(get("trade",{"code":c,"date":d,"start":start,"count":100},key),c,d)
                    a["status"]="parsed";a["same_as_prior_page"]=rows==prev if prev is not None and rows else None
                    prev=rows
                except HTTPError as e:a={"status":"http_"+str(e.code)};stop=e.code in (401,403,429)
                except Exception as e:a={"status":type(e).__name__}
                a.update(code=c,date=d,start=start);report["pages"].append(a)
                print("DEPTH_PAGE",json.dumps(a),flush=True);save(O/"summary.json",report)
                if stop:break
                time.sleep(1.1)
            if stop:break
        if stop:break
    report["status"]="stopped" if stop else "finished";save(O/"summary.json",report)
    print("DEPTH_META",json.dumps({"status":report["status"],"books":len(report["books"]),"pages":len(report["pages"]),"parsed_pages":sum(a["status"]=="parsed" for a in report["pages"])}),flush=True)
if __name__=="__main__":main()
