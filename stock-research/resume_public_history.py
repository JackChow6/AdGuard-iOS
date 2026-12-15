"""Read-only public historical data collection. No trading, no credentials."""
import csv, json, pathlib, random, re, time, os
import baostock as bs

OUT=pathlib.Path("stock-history")
OUT.mkdir(exist_ok=True)
START="2024-10-01"
END="2026-12-14"
POOL="2025-01-02"
FIELDS="date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg,isST"
report={"source":"BaoStock","start":START,"end":END,"pool_date":POOL,"seed":20251215,"status":"started","completed":0,"failed":[],"empty":[]}
def save():
    tmp=OUT/"coverage.json.tmp"
    tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2))
    tmp.replace(OUT/"coverage.json")
def rows(result):
    if result.error_code!="0": raise RuntimeError(result.error_code+" "+result.error_msg)
    result_rows=[]
    while result.next():
        result_rows.append(result.get_row_data())
    if result.error_code!="0": raise RuntimeError(result.error_code+" "+result.error_msg)
    return result.fields,result_rows
def write(name,fields,data):
    tmp=OUT/(name+".tmp")
    with tmp.open("w",newline="",encoding="utf-8") as f:
        w=csv.writer(f);w.writerow(fields);w.writerows(data)
    tmp.replace(OUT/name)
def cached(code):
    path=OUT/(code+".csv")
    if not path.exists(): return False
    try:
        with path.open(newline="",encoding="utf-8") as f:
            reader=csv.DictReader(f)
            if reader.fieldnames!=FIELDS.split(","): return False
            data=list(reader)
        dates=[x["date"] for x in data]
        return bool(data) and dates==sorted(set(dates)) and dates[-1]==END and all(x["code"]==code and x["adjustflag"]=="3" and None not in x and None not in x.values() for x in data)
    except (OSError,ValueError,KeyError,csv.Error): return False
try:
    save()
    login=bs.login()
    if login.error_code!="0": raise RuntimeError(login.error_code+" "+login.error_msg)
    fields,cal=rows(bs.query_trade_dates(start_date=START,end_date=END))
    write("calendar_raw.csv",fields,cal)
    fields,stocks=rows(bs.query_all_stock(day=POOL))
    write("historical_pool_raw.csv",fields,stocks)
    universe=sorted({x[0] for x in stocks if re.fullmatch(r"(?:sh\.60[0135]|sz\.00[0123]|sz\.30[01])\d{3}",x[0])})
    if not universe: raise RuntimeError("historical stock pool empty")
    sample=random.Random(report["seed"]).sample(universe,min(550,len(universe)))
    report["universe_size"]=len(universe)
    report["requested"]=len(sample)
    if (OUT/"sample.csv").exists():
        with (OUT/"sample.csv").open(newline="",encoding="utf-8") as f:
            prior=[x["code"] for x in csv.DictReader(f)]
        if prior!=sample: raise RuntimeError("Historical pool changed: refusing to mix samples")
    write("sample.csv",["code"],[[c] for c in sample])
    save()
    report["reused"]=0
    for code in sample:
        if cached(code):
            report["completed"]+=1
            report["reused"]+=1
            save()
            continue
        try:
            fields,data=rows(bs.query_history_k_data_plus(code,FIELDS,start_date=START,end_date=END,frequency="d",adjustflag="3"))
            if not data:
                report["empty"].append(code)
                continue
            write(code+".csv",fields,data)
            report["completed"]+=1
        except Exception as e:
            report["failed"].append({"code":code,"error":str(e)})
            if len(report["failed"])>=10: raise RuntimeError("Too many data source failures")
        finally:
            save()
            if report["completed"]%10==0: print("progress",report["completed"],"/",len(sample),flush=True)
            time.sleep(0.2)
    report["status"]="collected" if report["completed"]>=500 else "insufficient"
except Exception as e:
    report["status"]="failed"
    report["error"]=str(e)
    raise
finally:
    save()
    print(json.dumps(report,ensure_ascii=False))
    try: bs.logout()
    except Exception: pass
