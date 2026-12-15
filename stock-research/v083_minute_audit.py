"""V0.8.3 audit minute-to-daily discrepancies without weakening trade checks."""
import collections,json,math,pathlib,random,statistics,sys,time
from v08_intraday_pilot import read,load,candidates,minute_rows,TIMES,FIELDS
P=pathlib.Path("stock-history")
O=pathlib.Path("stock-minute-audit");O.mkdir(exist_ok=True)
def check(b,d):
    if d is None:return {"status":"no_valid_daily"}
    if not b:return {"status":"no_minutes"}
    missing=sorted(set(TIMES)-set(b))
    if missing:return {"status":"incomplete_minutes","missing":missing,"count":len(b)}
    rows=[b[t] for t in TIMES]
    vals={"open":rows[0]["o"],"high":max(x["h"] for x in rows),"low":min(x["l"] for x in rows),"close":rows[-1]["c"]}
    targets={"open":d["o"],"high":d["h"],"low":d["l"],"close":d["c"]}
    diff={k:round(vals[k]-targets[k],6) for k in vals}
    fail=[k for k,v in diff.items() if abs(v)>=.011]
    return {"status":"mismatch" if fail else "aligned","fields":fail,"delta":diff,
            "volume_ratio":sum(x["v"] for x in rows)/d["v"],"amount_ratio":sum(x["a"] for x in rows)/d["a"]}
def save(obj):
    (O/"audit.json").write_text(json.dumps(obj,indent=2))
def main():
    import baostock as bs
    cal=sorted({r["calendar_date"] for r in read(P/"calendar_raw.csv") if r["is_trading_day"]=="1" and r["calendar_date"]<="2026-12-14"})
    codes=sorted({r["code"] for r in read(P/"sample.csv") if r["code"].startswith(("sh.60","sz.00"))})
    data={c:load(c,set(cal))[0] for c in codes}
    by=candidates(data,cal)
    tasks=[]
    for year in ("2025","2026"):
        # New deterministic draw; not selected according to prior failures or returns.
        picks=random.Random(8300+int(year)).sample(sorted(by[year]),30)
        tasks.extend((year,c,j) for c,j in picks)
    counts=collections.Counter();patterns=collections.Counter();missing=collections.Counter();examples=[];ratios=collections.defaultdict(list);errors=collections.Counter()
    attempts=0
    def report():
        return {"planned":len(tasks),"attempts":attempts,"daily_checks":dict(counts),
          "mismatch_patterns":dict(patterns),"missing_times":dict(missing),"errors":dict(errors),
          "median_ratios":{k:statistics.median(v) for k,v in ratios.items()},
          "examples":examples,"method":"strict unchanged OHLC checks; open/high/low/close differences, missing bars and turnover ratios; no assumptions about auction inclusion; no trading decisions"}
    login=bs.login()
    if login.error_code!="0":raise RuntimeError("login failed")
    try:
        for year,c,j in tasks:
            attempts+=1;days=cal[j+1:j+3]
            try:
                rs=bs.query_history_k_data_plus(c,FIELDS,start_date=days[0],end_date=days[1],frequency="5",adjustflag="3")
                if rs.error_code!="0":raise ValueError("provider_error")
                raw=[]
                while rs.next():raw.append(rs.get_row_data())
                if rs.error_code!="0":raise ValueError("provider_error")
                b=minute_rows(raw,c,days)
                for d in days:
                    x=check(b.get(d,{}),data[c].get(d));s=x["status"]
                    counts[s]+=1
                    if s=="mismatch":
                        patterns["+".join(x["fields"])]+=1
                        if len(examples)<12:examples.append({"code":c,"date":d,**x})
                    if s=="incomplete_minutes":missing.update(x["missing"])
                    for k in ("volume_ratio","amount_ratio"):
                        if k in x:ratios[s+":"+k].append(x[k])
            except Exception as e:errors[type(e).__name__]+=1
            save(report())
            if attempts%10==0:print("AUDIT_PROGRESS",attempts,dict(counts),flush=True)
            time.sleep(.5)
    finally:bs.logout()
    result=report();save(result);print("MINUTE_AUDIT",json.dumps(result),flush=True)
def test():
    b={t:dict(o=10,h=10,l=10,c=10,v=100,a=1000) for t in TIMES}
    d=dict(o=10,h=10,l=10,c=10,v=4800,a=48000)
    assert check(b,d)["status"]=="aligned"
    assert check(b,dict(d,o=10.02))["fields"]==["open"]
    assert check({},d)["status"]=="no_minutes"
    b.pop(TIMES[0]);assert check(b,d)["missing"]==[TIMES[0]]
    print("4 minute audit checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    else:main()
