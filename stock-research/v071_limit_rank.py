"""V0.7.1: train on 2025, chronological evaluation on 2026.
Candidate selection at signal close; no future outcomes used for ranking.
2026 was already inspected in V0.7: this is retrospective validation, not a blind test.
Main-board non-ST sample; inferred limits; no sector, order book or exact fills.
"""
import collections, csv, json, math, pathlib, statistics, sys
from v07_limit_up_study import read,load,continuous,features,bucket
P=pathlib.Path("stock-history")
O=pathlib.Path("stock-limit-rank")
O.mkdir(exist_ok=True)
TRAIN_END="2025-12-31"
TEST_START="2026-01-01"
TEST_END="2026-12-14"

def make_features(hist,stage,breadth,market):
    f=features(hist,stage,breadth)
    f.pop("all",None)
    x=hist[-1];prev=hist[-2]
    f["today_return"]=bucket(x["c"]/x["pc"]-1,[-.03,0,.03,.06],["<-3%","-3~0%","0~3%","3~6%",">=6%"])
    f["five_day_return"]=bucket(x["c"]/hist[-6]["c"]-1,[-.05,0,.05,.12],["<-5%","-5~0%","0~5%","5~12%",">=12%"])
    f["close_position"]=bucket((x["c"]-x["l"])/max(.01,x["h"]-x["l"]),[.3,.7],["low","mid","high"])
    f["amount"]=bucket(x["a"],[30e6,100e6,300e6,1e9],["<30m","30~100m","100~300m","300m~1b",">=1b"])
    f["prior_limit_count"]=str(min(3,sum(q["board"] for q in hist[:-1])))
    f["market_board_fraction"]=bucket(market,[.005,.015,.03],["<0.5%","0.5~1.5%","1.5~3%",">=3%"])
    return f

def outcome(prices,cal,j,stage):
    x=prices.get(cal[j]);n=prices.get(cal[j+1]) if j+1<len(cal) else None
    if not continuous(x,n):return None,None
    y=int(n["board"])
    if not y:return 0,0
    n2=prices.get(cal[j+2]) if j+2<len(cal) else None
    chain=int(n2["board"]) if continuous(n,n2) else None
    return y,chain

class Rank:
    def __init__(self,rows):
        self.n=len(rows);self.pos=sum(r["y"] for r in rows)
        self.base=(self.pos+1)/(self.n+2)
        self.count=collections.defaultdict(lambda:[0,0])
        for r in rows:
            for k,v in r["f"].items():
                q=self.count[k,v];q[0]+=1;q[1]+=r["y"]
    def score(self,f):
        # Smoothed univariate log-odds lifts, averaged to reduce double counting.
        # A rank score, not a calibrated probability.
        base=self.base
        terms=[]
        for k,v in f.items():
            n,p=self.count[k,v]
            if n<20:continue
            q=(p+100*base)/(n+100)
            terms.append(math.log(q/(1-q))-math.log(base/(1-base)))
        return sum(terms)/len(terms) if terms else 0.0

def fee(v,sell=False):
    return max(5,v*.0003)+v*.00001+(v*.0005 if sell else 0)
def trade(prices,cal,j):
    # Independent hypothetical 3,000 yuan trade, not portfolio ROI.
    # Entry at next open; T+1 exit at following open, delayed for down-limit.
    if j+1>=len(cal):return "unknown_entry",None,0
    x=prices.get(cal[j]);n=prices.get(cal[j+1])
    if not continuous(x,n):return "unknown_entry",None,0
    if n["o"]>=n["up"]-.005 or n["o"]<=n["dn"]+.005:return "blocked_entry",None,0
    buy=min(n["up"],n["o"]*1.001)
    q=int(3000//(100*buy))*100
    while q>0 and q*buy+fee(q*buy)>3000:q-=100
    if q<=0:return "unaffordable",None,0
    cost=q*buy+fee(q*buy);prev=n;delays=0
    for k in range(j+2,len(cal)):
        r=prices.get(cal[k])
        # Missing/discontinuous bars may be suspension, corporate action or bad data.
        # Do not manufacture an executable exit or silently drop its count.
        if not continuous(prev,r):return "unresolved_exit",None,delays
        if r["o"]<=r["dn"]+.005:prev=r;delays+=1;continue
        sell=max(r["dn"],r["o"]*.999)
        return "closed",(q*sell-fee(q*sell,True))/cost-1,delays
    return "unresolved_exit",None,delays
def report(rows,data,cal):
    c=collections.Counter();rets=[];delay=0
    for r in rows:
        status,v,d=trade(data[r["code"]],cal,r["j"]);c[status]+=1;delay+=d
        if v is not None:rets.append(v)
    known=[r for r in rows if r["y"] is not None]
    chain=[r for r in rows if r["chain"] is not None]
    return dict(signals=len(rows),days=len(set(r["date"] for r in rows)),known_next=len(known),
        next_board=sum(r["y"] for r in known),next_board_pct=100*sum(r["y"] for r in known)/len(known) if known else None,
        known_two_day=len(chain),two_consecutive_boards=sum(r["chain"] for r in chain),
        two_board_pct=100*sum(r["chain"] for r in chain)/len(chain) if chain else None,
        executions=dict(c),delay_sessions=delay,mean_closed_trade_pct=100*statistics.mean(rets) if rets else None,
        positive_closed_pct=100*sum(r>0 for r in rets)/len(rets) if rets else None)
def main():
    cal=sorted({r["calendar_date"] for r in read(P/"calendar_raw.csv") if r["is_trading_day"]=="1" and r["calendar_date"]<=TEST_END})
    assert cal[-1]==TEST_END
    sample=sorted({r["code"] for r in read(P/"sample.csv") if r["code"].startswith(("sh.60","sz.00"))})
    data={c:load(c,set(cal))[0] for c in sample}
    market={}
    for d in cal:
        a=[p[d] for p in data.values() if p.get(d) is not None]
        if len(a)>=100:market[d]=(sum(r["c"]>r["pc"] for r in a)/len(a),sum(r["board"] for r in a)/len(a))
    train=collections.defaultdict(list);test=collections.defaultdict(list)
    for c,p in data.items():
        hist=[];streak=0;anchored=False
        for j,d in enumerate(cal):
            x=p.get(d)
            if x is None or (hist and not continuous(hist[-1],x)):hist=[];streak=0;anchored=False
            if x is None:continue
            hist.append(x);hist=hist[-21:]
            if x["board"]:streak+=1
            else:streak=0;anchored=True
            if len(hist)<21 or not anchored or streak not in (0,1) or d not in market or d<"2025-01-02" or j+1>=len(cal):continue
            stage="PREBOARD" if streak==0 else "FIRST"
            f=make_features(hist,streak,*market[d]);y,chain=outcome(p,cal,j,stage)
            row=dict(code=c,date=d,j=j,f=f,y=y,chain=chain)
            if d<=TRAIN_END and cal[j+1]<=TRAIN_END and y is not None:train[stage].append(row)
            elif d>=TEST_START:test[stage].append(row)
    results=[]
    for stage in ("PREBOARD","FIRST"):
        model=Rank(train[stage]);by=collections.defaultdict(list)
        for r in test[stage]:
            r["score"]=model.score(r["f"]);by[r["date"]].append(r)
        top=[];top1=[];others=[]
        for d,rows in sorted(by.items()):
            rows.sort(key=lambda r:(-r["score"],r["code"]))
            top.extend(rows[:3]);top1.extend(rows[:1]);others.extend(rows[3:])
        for name,rows in (("ALL",test[stage]),("TOP3",top),("TOP1",top1),("REST",others)):
            v=report(rows,data,cal);v.update(stage=stage,group=name,training_rows=model.n,training_positive=model.pos)
            results.append(v);print("RANK_RESULT",json.dumps(v),flush=True)
    (O/"summary.json").write_text(json.dumps(results,indent=2))
    meta={"training":"2025, only next-day labels known by year end","test":"2026 through Dec 14; previously examined, not blind","main_board_sample":len(sample),"trade":"independent 3000 CNY hypothetical, 100-share lot, min commission 5, T+1, down-limit exits delayed, unknown discontinuities reported","limitations":"inferred historical limits, sampled stocks, no corporate action settlement, daily bars cannot prove actual fill, no sector or order book data, not portfolio ROI"}
    (O/"method.json").write_text(json.dumps(meta,indent=2))
    print("RANK_METHOD",json.dumps(meta),flush=True)
def test_logic():
    r=[{"y":int(i<80),"f":{"x":"a" if i<100 else "b"}} for i in range(200)]
    m=Rank(r);assert m.score({"x":"a"})>m.score({"x":"b"})
    assert m.score({"x":"new"})==0
    dates=["2026-01-05","2026-01-06","2026-01-07","2026-01-08"]
    def q(pc,o,c,dn,up):return dict(pc=pc,o=o,c=c,dn=dn,up=up)
    p=dict(zip(dates,[q(10,10,10,9,11),q(10,10,10,9,11),q(10,9,9,9,11),q(9,9,9,8.1,9.9)]))
    s,v,d=trade(p,dates,0);assert s=="closed" and v<0 and d==1
    p[dates[1]]["o"]=11;assert trade(p,dates,0)[0]=="blocked_entry"
    print("4 rank study checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test_logic()
    else:main()
