"""V0.9: freeze V0.7.1/V0.8.5 models; test disjoint stock sample.
Same calendar/market reference as development; cross-sectional holdout, not
an independent future-period test. No trading or credentials.
"""
import collections,csv,json,pathlib,random,re,statistics,sys,time
from v071_limit_rank import read,load,continuous,make_features,Rank
from v085_chain_precursors import chain,metrics
P=pathlib.Path("stock-history"); H=pathlib.Path("stock-holdout");H.mkdir(exist_ok=True)
O=pathlib.Path("stock-holdout-report");O.mkdir(exist_ok=True)
START="2025-10-01";END="2026-12-14";CUT="2025-12-31"
FIELDS="date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg,isST"
def save(p,obj):
    t=p.with_suffix(".tmp");t.write_text(json.dumps(obj,indent=2),encoding="utf-8");t.replace(p)
def select(pool,used):
    universe=sorted({c for c in pool if re.fullmatch(r"(?:sh\.60[0135]|sz\.00[0123])\d{3}",c)}-set(used))
    return random.Random(9002026).sample(universe,200)
def collect():
    import baostock as bs
    used=[r["code"] for r in read(P/"sample.csv")]
    pool=[r["code"] for r in read(P/"historical_pool_raw.csv")]
    picks=select(pool,used)
    assert len(set(picks))==200 and not set(picks)&set(used)
    save(H/"sample.json",picks)
    report=dict(planned=200,completed=0,attempts=0,empty=[],failed=[],status="running",seed=9002026,overlap=0)
    save(H/"coverage.json",report)
    login=bs.login()
    if login.error_code!="0":raise RuntimeError("login failed")
    consecutive=0
    try:
        for c in picks:
            report["attempts"]+=1
            try:
                rs=bs.query_history_k_data_plus(c,FIELDS,start_date=START,end_date=END,frequency="d",adjustflag="3")
                if rs.error_code!="0":raise ValueError("provider_error")
                rows=[]
                while rs.next():rows.append(rs.get_row_data())
                if rs.error_code!="0":raise ValueError("provider_error")
                if not rows:report["empty"].append(c);consecutive=0;continue
                dates=[r[0] for r in rows]
                if rs.fields!=FIELDS.split(",") or dates!=sorted(set(dates)) or any(r[1]!=c or r[9]!="3" for r in rows):raise ValueError("metadata")
                path=H/(c+".csv");tmp=path.with_suffix(".tmp")
                with tmp.open("w",newline="",encoding="utf-8") as f:
                    w=csv.writer(f);w.writerow(rs.fields);w.writerows(rows)
                tmp.replace(path);report["completed"]+=1;consecutive=0
            except Exception as e:report["failed"].append({"code":c,"error":type(e).__name__});consecutive+=1
            finally:
                save(H/"coverage.json",report)
                if report["attempts"]%10==0:print("HOLDOUT_PROGRESS",report["attempts"],report["completed"],flush=True)
                time.sleep(.3)
            if consecutive>=10:report["status"]="stopped_on_errors";break
    finally:bs.logout()
    if report["status"]=="running":report["status"]="finished"
    save(H/"coverage.json",report);print("HOLDOUT_COVERAGE",json.dumps(report),flush=True)
def make_rows(data,cal,market,training):
    result=[]
    for c,p in data.items():
        hist=[];anchor=False;streak=0
        for j,d in enumerate(cal):
            x=p.get(d)
            if x is None or (hist and not continuous(hist[-1],x)):hist=[];anchor=False;streak=0
            if x is None:continue
            hist.append(x);hist=hist[-21:]
            if x["board"]:streak+=1
            else:streak=0;anchor=True
            if len(hist)<21 or not anchor or streak!=0 or d not in market or d<"2025-01-02":continue
            if j+5>=len(cal) or cal[j+5][:4]!=d[:4]:continue
            if training!=(d<=CUT):continue
            f=make_features(hist,0,*market[d])
            labels={h:chain(p,cal,j,h) for h in range(1,6)}
            result.append(dict(code=c,date=d,j=j,f=f,labels=labels,y=labels[3]))
    return result
def evaluate():
    import v07_limit_up_study as base
    report=json.loads((H/"coverage.json").read_text());picks=json.loads((H/"sample.json").read_text())
    used=[r["code"] for r in read(P/"sample.csv")]
    assert not set(used)&set(picks)
    if report["completed"]<180 or report["attempts"]!=200:
        print("HOLDOUT_BLOCKED",json.dumps(report),flush=True);return
    cal=sorted({r["calendar_date"] for r in read(P/"calendar_raw.csv") if r["is_trading_day"]=="1" and r["calendar_date"]<=END})
    assert cal[-1]==END
    source=sorted(c for c in used if c.startswith(("sh.60","sz.00")))
    old={c:load(c,set(cal))[0] for c in source}
    market={}
    for d in cal:
        a=[p[d] for p in old.values() if p.get(d) is not None]
        if len(a)>=100:market[d]=(sum(r["c"]>r["pc"] for r in a)/len(a),sum(r["board"] for r in a)/len(a))
    train=make_rows(old,cal,market,True)
    models={h:Rank([dict(r,y=r["labels"][h]) for r in train if r["labels"][h] is not None]) for h in (1,3)}
    # Chain model should exactly reproduce the frozen V0.8.5 training set.
    assert models[3].n==79455 and models[3].pos==82
    base.P=H
    new={c:load(c,set(cal))[0] for c in picks if (H/(c+".csv")).exists()}
    rows=make_rows(new,cal,market,False)
    by=collections.defaultdict(list)
    for r in rows:by[r["date"]].append(r)
    rng=random.Random(9002027)
    random1=[];random3=[]
    for d,a in sorted(by.items()):
        x=rng.sample(sorted(a,key=lambda r:r["code"]),min(3,len(a)))
        random1.extend(x[:1]);random3.extend(x)
    groups={"ALL":rows,"RANDOM1":random1,"RANDOM3":random3}
    for h,m in models.items():
        top1=[];top3=[]
        for d,a in sorted(by.items()):
            x=sorted(a,key=lambda r:(-m.score(r["f"]),r["code"]))
            top1.extend(x[:1]);top3.extend(x[:3])
        groups[f"TARGET{h}_TOP1"]=top1;groups[f"TARGET{h}_TOP3"]=top3
    results=[]
    for name,a in groups.items():
        m=metrics(a,new,cal);m["group"]=name;results.append(m);print("HOLDOUT_RESULT",json.dumps(m),flush=True)
    meta=dict(coverage=report,train_stocks=len(source),test_stocks=len(new),training={h:{"rows":m.n,"positive":m.pos} for h,m in models.items()},method="fixed V0.8.5 feature construction and smoothed rank, labels 1 or 3 consecutive boards; 2025 train, 2026 disjoint stocks; original sample market reference; same periods previously studied; random daily controls; independent 3000 yuan simulated trades, not portfolio ROI; no claims about live fills")
    save(O/"summary.json",dict(meta=meta,results=results));print("HOLDOUT_META",json.dumps(meta),flush=True)
def test():
    pool=["sh.600"+str(i).zfill(3) for i in range(300)]
    used=pool[:50];a=select(pool,used)
    assert len(set(a))==200 and not set(a)&set(used)
    assert a==select(list(reversed(pool)),used)
    print("2 holdout selection checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    elif "--collect" in sys.argv:collect()
    elif "--evaluate" in sys.argv:evaluate()
