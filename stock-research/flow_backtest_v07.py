"""V0.7 main-order-flow research; read-only data, no live orders."""
import pathlib, json, time, sys
import numpy as np
import pandas as pd
import akshare as ak
from concurrent.futures import ThreadPoolExecutor
ROOT=pathlib.Path("stock-history")
OUT=pathlib.Path("flow-results")
OUT.mkdir(exist_ok=True)
RAW=OUT/"raw"; RAW.mkdir(exist_ok=True)
END="2026-12-14"
codes=pd.read_csv(ROOT/"sample.csv").code.tolist()
cal=pd.read_csv(ROOT/"calendar_raw.csv")
dates=pd.Index(cal.loc[(cal.is_trading_day==1)&(cal.calendar_date<=END),"calendar_date"],name="date")
assert len(codes)==len(set(codes))==550
cols={"日期":"date","主力净流入-净额":"main","超大单净流入-净额":"super","大单净流入-净额":"large","主力净流入-净占比":"main_pct","收盘价":"flow_close"}
errors=[]
def collect(code):
    market,symbol=code.split(".")
    for i in range(2):
        try:
            f=ak.stock_fund_flow_individual_hist_em(symbol=symbol,market=market)
            if not set(cols).issubset(f.columns): raise ValueError("missing documented flow columns: "+repr(list(f.columns)))
            f=f[list(cols)].rename(columns=cols)
            f["date"]=pd.to_datetime(f.date,errors="raise").dt.strftime("%Y-%m-%d")
            for k in cols.values():
                if k!="date": f[k]=pd.to_numeric(f[k],errors="coerce")
            f=f.loc[f.date.isin(dates)].copy()
            if f.empty or f.date.duplicated().any(): raise ValueError("empty or duplicate flow dates")
            f["code"]=code; f.to_csv(RAW/(code+".csv"),index=False)
            return code,len(f),None
        except Exception as e:
            if i==1:return code,0,type(e).__name__+": "+str(e)[:180]
            time.sleep(2)
    return code,0,"unknown"
success=0; failures=0
# Small batches; stop on persistent source failure rather than hammer endpoint.
for i in range(0,len(codes),5):
    with ThreadPoolExecutor(max_workers=2) as ex:
        for code,n,err in ex.map(collect,codes[i:i+5]):
            if err:errors.append({"code":code,"error":err});failures+=1
            else:success+=1;failures=0
    if i%25==0: print("flow progress",i+5,"success",success,"failures",len(errors),flush=True)
    if failures>=10:break
    time.sleep(1)
quality={"source":"Eastmoney via AKShare","price_source":"BaoStock","requested":len(codes),"successful_symbols":success,"errors":errors}
def save_quality(): (OUT/"quality.json").write_text(json.dumps(quality,ensure_ascii=False,indent=2))
save_quality()
if success<100: raise SystemExit("Insufficient real money flow data; no return metrics produced")
df=pd.concat([pd.read_csv(ROOT/(x+".csv")) for x in codes],ignore_index=True)
flow=pd.concat([pd.read_csv(p) for p in RAW.glob("*.csv")],ignore_index=True)
assert not df.duplicated(["date","code"]).any() and not flow.duplicated(["date","code"]).any()
def mat(d,k):return d.pivot(index="date",columns="code",values=k).reindex(index=dates,columns=codes)
o,h,l,c,ref,amt,st,status,turn=[mat(df,k) for k in ["open","high","low","close","preclose","amount","isST","tradestatus","turn"]]
main,super_,large,main_pct,fc=[mat(flow,k) for k in ["main","super","large","main_pct","flow_close"]]
valid=(status==1)&(o>0)&(c>0)&(ref>0)&(amt>0)&(h>=o)&(h>=c)&(l<=o)&(l<=c)&(l>0)
# Match close and amounts, check main approximately equals large + super.
matched=valid & (fc-c).abs().le(.011) & main.notna() & super_.notna() & large.notna() & (main-super_-large).abs().le((main.abs()+super_.abs()+large.abs())*.005+100) & main.abs().le(amt*1.01)
mf=main.where(matched)/amt; sf=super_.where(matched)/amt
a=(c/ref).where(valid).fillna(1).cumprod().where(valid.cummax())
ao=(a.shift()*o/ref).where((status==1)&(o>0)&(ref>0));r=a.pct_change(fill_method=None)
jump=valid&(ref-c.where(valid).ffill().shift()).abs().gt(.005)
lim=pd.DataFrame(.1,index=dates,columns=codes);lim.loc[:,[x for x in codes if x.startswith("sz.30")]]=.2
lim=lim.mask((st==1)&(lim==.1)&np.broadcast_to(np.asarray(dates<"2026-07-06")[:,None],lim.shape),.05)
up=np.floor(ref*(1+lim)*100+.5000001)/100;dn=np.floor(ref*(1-lim)*100+.5000001)/100
standard=valid&(h<=up+.001)&(l>=dn-.001)&(dn>0)
buy=(status==1)&(st==0)&(o>dn+.001)&(o<up-.001)&(o>0)
sell=(status==1)&(o>dn+.001)&(o<=up+.001)&(o>0)
eligible=standard&(st==0)&(c>=2)&(c<=29.9)&(amt.rolling(20,min_periods=15).median()>=30e6)&(valid.rolling(20).sum()>=18)&matched
m5=main.where(matched).rolling(5).sum()/amt.where(matched).rolling(5).sum()
m10=main.where(matched).rolling(10).sum()/amt.where(matched).rolling(10).sum()
persist=mf.gt(0).where(mf.notna()).rolling(10).mean()
s5=super_.where(matched).rolling(5).sum()/amt.where(matched).rolling(5).sum()
ret5=a/a.shift(5)-1;accel=m5-m10
# Common coverage for fair comparison; no missing flows treated as zero.
common=eligible&m10.notna()&s5.notna()&persist.notna()&ret5.notna()
usable=common.sum(axis=1)>=100
usable_dates=dates[usable]
quality.update({"raw_flow_rows":len(flow),"matched_rows":int(matched.sum().sum()),"matched_symbols":int(matched.any().sum()),"usable_days":len(usable_dates),"first_usable":str(usable_dates[0]) if len(usable_dates) else None,"last_usable":str(usable_dates[-1]) if len(usable_dates) else None})
save_quality()
if len(usable_dates)<60:raise SystemExit("Fewer than 60 sufficiently covered sessions; no portfolio results")
# Fixed chronological cut, no tuning on later period. All scores known after close t.
cut=usable_dates[int(len(usable_dates)*.6)]
def rank(x): return x.where(common).rank(axis=1,pct=True)
scores={"flow_day":rank(mf),"flow_5d":rank(m5),"flow_10d":rank(m10),"persistence":rank(persist),"super_5d":rank(s5),"acceleration":rank(accel),"accumulation":(.5*rank(m5)+.3*rank(persist)+.2*rank(-ret5)).where((m5>0)&(persist>=.5)&(ret5.abs()<=.05)),"start":(.6*rank(accel)+.4*rank(m5)).where((m5>0)&(ret5>0)&(ret5<=.08)),"pullback":(.6*rank(m10)+.4*rank(-ret5)).where((m10>0)&(ret5<0)&(ret5>=-.08)),"low_turn":rank(-turn.rolling(5).mean()),"random":rank(pd.DataFrame(np.random.default_rng(42).random(c.shape),index=dates,columns=codes))}
scores={k:v.where(usable,axis=0) for k,v in scores.items()}
periods={"early":(dates>=usable_dates[0])&(dates<cut),"late":(dates>=cut)&(dates<=usable_dates[-1])}
O=o.to_numpy();A=ao.to_numpy();C=a.to_numpy();B=buy.to_numpy();S=sell.to_numpy();J=jump.to_numpy()
def sim(score,mask,hold):
    s=score.to_numpy();cash=10000.;pos={};equity=[];trades=[];skipped=0;events=0
    days=np.flatnonzero(mask)
    for t in days:
        for j,q in list(pos.items()):
            events+=int(J[t,j])
            if t-q["t"]>=hold and S[t,j] and np.isfinite(A[t,j]):
                gross=q["value"]*A[t,j]/q["adj"]*.999;fee=max(5,gross*.0003)+gross*.00051
                cash+=gross-fee;trades.append({"code":codes[j],"entry":dates[q["t"]],"exit":dates[t],"pnl":gross-fee-q["cost"],"hold":t-q["t"]});del pos[j]
        eopen=cash+sum(q["value"]*(A[t,j] if np.isfinite(A[t,j]) else C[t-1,j])/q["adj"] for j,q in pos.items())
        if t>days[0] and t<=days[-1]-hold:
            candidates=sorted(np.flatnonzero(np.isfinite(s[t-1])),key=lambda j:(-s[t-1,j],codes[j]))[:2]
            for j in candidates:
                if len(pos)>=2:break
                if j in pos:continue
                if not B[t,j] or not np.isfinite(A[t,j]):skipped+=1;continue
                budget=min(cash,eopen*.3);price=O[t,j]*1.001;shares=int(max(0,budget-5)//(100*price))*100
                if shares<100:skipped+=1;continue
                value=shares*price;fee=max(5,value*.0003)+value*.00001
                if value+fee>budget:skipped+=1;continue
                cash-=value+fee;pos[j]={"t":t,"adj":A[t,j]*1.001,"value":value,"cost":value+fee}
        equity.append((dates[t],cash+sum(q["value"]*C[t,j]/q["adj"] for j,q in pos.items())))
    e=pd.DataFrame(equity,columns=["date","equity"]);p=pd.Series([x["pnl"] for x in trades],dtype=float);peak=np.maximum.accumulate(np.r_[10000,e.equity])
    return {"return":e.equity.iloc[-1]/10000-1,"mdd":(1-np.r_[10000,e.equity]/peak).max(),"trades":len(p),"win":(p>0).mean(),"pf":p[p>0].sum()/(-p[p<0].sum()) if (p<0).any() else np.nan,"open":len(pos),"skipped":skipped,"action_days":events},e,trades
results=[];factors=[]
for hold in [1,3,5,10,20]:
    y=(ao.shift(-(hold+1))/ao.shift(-1)-1).where(buy.shift(-1,fill_value=False)&sell.shift(-(hold+1),fill_value=False))
    for name,mask in periods.items():
        ix=np.flatnonzero(mask);fm=mask.copy();fm[ix[-(hold+1):]]=False
        if len(ix)<=hold+1:continue
        for k,s in scores.items():
            if k in ["accumulation","start","pullback"]:top=s.rank(axis=1,pct=True)>=.9
            else:top=s>=.9
            b=y.where(common);z=y.where(top);ic=s.corrwith(y.rank(axis=1,pct=True),axis=1)
            factors.append({"strategy":k,"period":name,"hold":hold,"signals":int(top.loc[fm].sum().sum()),"observed":int(z.loc[fm].count().sum()),"gross":z.loc[fm].mean(axis=1).mean(),"excess":(z.mean(axis=1)-b.mean(axis=1)).loc[fm].mean(),"ic":ic.loc[fm].mean()})
            rr,e,tt=sim(s,mask,hold);results.append({"strategy":k,"period":name,"hold":hold,**rr})
            e.to_csv(OUT/f"{k}_{name}_{hold}_equity.csv",index=False);pd.DataFrame(tt).to_csv(OUT/f"{k}_{name}_{hold}_trades.csv",index=False)
pd.DataFrame(factors).to_csv(OUT/"factor.csv",index=False);pd.DataFrame(results).to_csv(OUT/"portfolio.csv",index=False)
quality.update({"cut":str(cut),"status":"exploratory","limitations":["Historical data typically limited to recent ~100 sessions; both periods retrospective, not independent forward validation.","Daily flow estimates are not real institution account holdings.","Sample selection from 2025 pool; no historical industry or intraday data.","Reference-price economic proxy, no exact corporate action cash accounting; estimated price limits and open execution.","Costs: 5 CNY minimum commission each side, 0.03% commission, 0.05% sell stamp, 0.001% transfer, 0.1% slippage each side.","11 strategies and 5 holding periods tested; multiple comparisons; no production parameter selected."]})
save_quality()
print(json.dumps({k:v for k,v in quality.items() if k!="errors"},ensure_ascii=False))
print(pd.DataFrame(results).to_csv(index=False))
