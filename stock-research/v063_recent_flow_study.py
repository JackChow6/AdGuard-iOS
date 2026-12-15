"""Recent capital-flow factor event study. No orders; no full portfolio backtest.
Provider returns a rolling series. Join actual dates to BaoStock amounts.
Money units are not documented: main/turnover is a provisional ratio; ranks
are invariant to a common positive scaling factor. Raw vendor data not published.
"""
import csv, datetime as dt, json, math, os, pathlib, random, statistics, time, collections, sys
from urllib.request import Request
from urllib.parse import urlencode
from urllib.error import HTTPError
from v061_flow_coverage import OPENER, normalize_date

P=pathlib.Path("stock-history")
O=pathlib.Path("stock-flow-pilot")
O.mkdir(exist_ok=True)
END="2026-12-14"
def read(path):
    with path.open(encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))
def save(name,obj):
    tmp=O/(name+".tmp")
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(O/name)
def num(v):
    if isinstance(v,bool):raise ValueError("invalid number")
    n=float(v)
    if not math.isfinite(n):raise ValueError("nonfinite")
    return n
def series(payload,code,calendar):
    if payload.get("code")!=0:raise ValueError("provider_error")
    data=payload["data"]
    if str(data.get("code","")).zfill(6)!=code:raise ValueError("code_mismatch")
    items=data["items"]
    if not isinstance(items,list) or not items:raise ValueError("empty_data")
    output={}; seen=set(); invalid=0
    for r in items:
        d=normalize_date(r.get("日期"))
        if d is None or d in seen:raise ValueError("invalid_or_duplicate_date")
        seen.add(d)
        if d>END:continue
        if d not in calendar:invalid+=1;continue
        try:output[d]=num(r["主力净流入-净额"])
        except (ValueError,KeyError,TypeError):invalid+=1
    if not output:raise ValueError("no_valid_history")
    return output,invalid
def load_prices(code,calendar):
    output={}
    for r in read(P/(code+".csv")):
        d=r["date"]
        if d not in calendar or d in output:continue
        try:
            if r["code"]!=code or r["tradestatus"]!="1" or r["isST"]!="0" or r["adjustflag"]!="3":continue
            op,hi,lo,cl,pc,amount=[num(r[k]) for k in ("open","high","low","close","preclose","amount")]
            if min(op,hi,lo,cl,pc,amount)<=0 or hi<max(op,cl) or lo>min(op,cl):continue
            output[d]=dict(o=op,h=hi,l=lo,c=cl,pc=pc,a=amount)
        except (ValueError,KeyError,TypeError):continue
    return output
def forward(prices,cal,j,h,code):
    if j+h>=len(cal):return None
    rows=[prices.get(d) for d in cal[j:j+h+1]]
    if any(r is None for r in rows):return None
    # Reject detectable corporate actions/discontinuities inside holding window.
    if any(abs(b["pc"]-a["c"])>.011 for a,b in zip(rows,rows[1:])):return None
    # Conservative approximate entry limit filter; not exact exchange limit.
    rate=.2 if code.startswith("sz.30") else .1
    if rows[1]["o"]>=rows[1]["pc"]*(1+rate)-.005:return None
    return rows[-1]["c"]/rows[1]["o"]-1
def study(flows,prices,cal):
    byday=collections.defaultdict(list)
    for code,fs in flows.items():
        ps=prices[code]
        ratios={d:v/ps[d]["a"] for d,v in fs.items() if d in ps and abs(v/ps[d]["a"])<=1}
        for j,d in enumerate(cal):
            if j<4 or d not in ratios:continue
            dates=cal[j-4:j+1]
            if any(k not in ratios for k in dates):continue
            values=[ratios[k] for k in dates]
            factor=statistics.mean(values)
            # All inputs end at signal close. Forward returns start next open.
            byday[d].append((factor,code,j))
    records=[]
    for d,items in sorted(byday.items()):
        if len(items)<50:continue
        items.sort(key=lambda x:(x[0],x[1])); n=len(items)//5
        groups={"bottom20":items[:n],"top20":items[-n:],"universe":items}
        for h in (1,3,5):
            if items[0][2]+h>=len(cal):continue
            for group,rows in groups.items():
                vals=[forward(prices[c],cal,j,h,c) for _,c,j in rows]
                vals=[v for v in vals if v is not None]
                records.append(dict(date=d,horizon=h,group=group,selected=len(rows),valid=len(vals),mean_pct=100*statistics.mean(vals) if vals else None,positive_pct=100*sum(v>0 for v in vals)/len(vals) if vals else None))
    summaries=[]
    for h in (1,3,5):
        groups={}
        for g in ("bottom20","top20","universe"):
            a=[r for r in records if r["horizon"]==h and r["group"]==g and r["mean_pct"] is not None]
            groups[g]={"days":len(a),"observations":sum(r["valid"] for r in a),"selected":sum(r["selected"] for r in a),"mean_daily_group_return_pct":statistics.mean(r["mean_pct"] for r in a) if a else None}
        top={r["date"]:r["mean_pct"] for r in records if r["horizon"]==h and r["group"]=="top20" and r["mean_pct"] is not None}
        bottom={r["date"]:r["mean_pct"] for r in records if r["horizon"]==h and r["group"]=="bottom20" and r["mean_pct"] is not None}
        spreads=[top[d]-bottom[d] for d in sorted(top.keys()&bottom.keys())]
        summaries.append(dict(horizon=h,groups=groups,paired_days=len(spreads),top_minus_bottom_pp=statistics.mean(spreads) if spreads else None))
    return records,summaries
def run():
    key=os.environ.get("KLINE_API_KEY")
    if not key:raise SystemExit("Missing KLINE_API_KEY")
    cal=sorted({r["calendar_date"] for r in read(P/"calendar_raw.csv") if r["is_trading_day"]=="1" and r["calendar_date"]<=END})
    codes=sorted({r["code"] for r in read(P/"sample.csv")})
    assert len(codes)==550 and cal[-1]==END
    # Fixed seed for a reproducible request order if stopped early.
    random.Random(60602).shuffle(codes)
    report=dict(planned=550,attempts=0,success=0,errors={},invalid_rows=0,matched_rows=0,scale_rejected_rows=0,status="running",cutoff=END,unit="unverified common monetary unit assumption; rank study only")
    flows={};prices={};errors=0
    for code in codes:
        short=code.split(".")[-1];report["attempts"]+=1;stop=False
        try:
            req=Request("https://klineapi.com/v1/finance/stock_fund_flow?"+urlencode({"code":short}),headers={"X-API-Key":key,"Accept":"application/json"})
            with OPENER.open(req,timeout=15) as r:payload=json.load(r)
            fs,invalid=series(payload,short,set(cal));ps=load_prices(code,set(cal))
            joined={d:v for d,v in fs.items() if d in ps}
            good={d:v for d,v in joined.items() if abs(v/ps[d]["a"])<=1}
            report["invalid_rows"]+=invalid;report["scale_rejected_rows"]+=len(joined)-len(good)
            if not good:raise ValueError("no_joined_rows")
            flows[code]=good;prices[code]=ps;report["success"]+=1;report["matched_rows"]+=len(good);errors=0
        except HTTPError as e:
            reason="http_"+str(e.code);stop=e.code in (401,403,429) or 300<=e.code<400
            report["errors"][reason]=report["errors"].get(reason,0)+1;errors+=1
        except Exception as e:
            reason=type(e).__name__
            if isinstance(e,ValueError) and str(e) in ("provider_error","code_mismatch","empty_data","invalid_or_duplicate_date","no_valid_history","no_joined_rows"):reason=str(e)
            report["errors"][reason]=report["errors"].get(reason,0)+1;errors+=1
        if report["attempts"]%20==0:print("FLOW_PROGRESS",report["attempts"],report["success"],flush=True)
        save("coverage.json",report)
        if stop or errors>=10:report["status"]="stopped_on_errors";break
        time.sleep(1.1)
    if report["status"]=="running":report["status"]="finished"
    all_dates=sorted({d for fs in flows.values() for d in fs})
    report.update(earliest=all_dates[0] if all_dates else None,latest=all_dates[-1] if all_dates else None,distinct_dates=len(all_dates))
    save("coverage.json",report);print("FLOW_COVERAGE",json.dumps(report),flush=True)
    rows,summary=study(flows,prices,cal)
    save("factor_summary.json",summary)
    if rows:
        with (O/"factor_daily.csv").open("w",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    print("FACTOR_RESULTS",json.dumps(summary),flush=True)
def selftest():
    p={"code":0,"data":{"code":"000001","items":[{"日期":"2026-12-14","主力净流入-净额":100},{"日期":"2026-12-15","主力净流入-净额":200}]}}
    assert series(p,"000001",{"2026-12-14"})==({"2026-12-14":100},0)
    p["data"]["items"].append(p["data"]["items"][0])
    try:series(p,"000001",{"2026-12-14"})
    except ValueError:pass
    else:raise AssertionError("duplicate accepted")
    ds=["2026-12-10","2026-12-11","2026-12-14"]
    px={d:{"o":10,"c":10,"pc":10} for d in ds}
    assert forward(px,ds,0,2,"sh.600000")==0
    px[ds[-1]]["pc"]=9
    assert forward(px,ds,0,2,"sh.600000") is None
    print("4 recent-flow checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:selftest()
    else:run()
