"""V0.9.1 research acceptance gate, not a live-trading approval.
No thresholds tuned from disjoint sample outcomes. Fail closed on missing data.
"""
import json,pathlib,sys,math
O=pathlib.Path("stock-acceptance");O.mkdir(exist_ok=True)
def check(report):
    meta=report["meta"]; cov=meta["coverage"];rows={r["group"]:r for r in report["results"]}
    prerequisites={"collection_complete":cov["attempts"]==200 and cov["completed"]>=180 and cov["status"]=="finished",
        "sample_disjoint":cov["overlap"]==0 and meta["test_stocks"]>=180,
        "frozen_three_board_training":meta["training"]["3"]["rows"]==79455 and meta["training"]["3"]["positive"]==82}
    results=[]
    for target in (1,3):
        for n in (1,3):
            name=f"TARGET{target}_TOP{n}";r=rows[name];control=rows[f"RANDOM{n}"]
            for mode in ("FIXED","HOLD_BOARD"):
                x=r[mode];b=control[mode];e=x["executions"]
                def gt(a,c):return isinstance(a,(float,int)) and isinstance(c,(float,int)) and math.isfinite(a) and math.isfinite(c) and a>c
                gates={"enough_closed":e.get("closed",0)>=100,
                    "enough_signal_days":r["days"]>=100,
                    "no_unresolved_exit":e.get("unresolved_exit",0)==0,
                    "positive_after_cost":gt(x["closed_mean_pct"],0),
                    "positive_stress_opportunity":gt(x["stress_opportunity_pct"],0),
                    "beats_random_opportunity":gt(x["stress_opportunity_pct"],b["stress_opportunity_pct"]),
                    "beats_random_target_hit_rate":gt(r[str(target)+"_pct"],control[str(target)+"_pct"])}
                results.append(dict(model=name,exit=mode,passed=all(prerequisites.values()) and all(gates.values()),gates=gates,
                    closed=e.get("closed",0),unresolved=e.get("unresolved_exit",0),mean_closed_pct=x["closed_mean_pct"],stress_opportunity_pct=x["stress_opportunity_pct"],random_stress_opportunity_pct=b["stress_opportunity_pct"]))
    return dict(prerequisites=prerequisites,results=results,
        eligible_for_next_research=any(r["passed"] for r in results),
        live_trading_approved=False,
        next_required=["untouched future-period test","portfolio accounting with position overlap and cash","exact historical limit and corporate-action validation","prospective paper execution"],
        method="Fixed exploratory gate; no significance or multiple-testing adjustment; passing does not establish profitability; disjoint stocks share previously observed market dates.")
def main(path):
    try:
        r=check(json.loads(path.read_text()))
    except (OSError,KeyError,TypeError,ValueError) as e:
        r={"eligible_for_next_research":False,"live_trading_approved":False,"status":"blocked","reason":type(e).__name__}
    (O/"decision.json").write_text(json.dumps(r,indent=2))
    print("ACCEPTANCE",json.dumps(r),flush=True)
def test():
    cov=dict(attempts=200,completed=200,status="finished",overlap=0)
    meta=dict(coverage=cov,test_stocks=200,training={"3":{"rows":79455,"positive":82}})
    def row(name,ret):
        x=dict(executions={"closed":120},closed_mean_pct=ret,stress_opportunity_pct=ret)
        return dict(group=name,days=120,**{"1_pct":2 if ret>0 else 1,"3_pct":.2 if ret>0 else .1},FIXED=x,HOLD_BOARD=x.copy())
    a={"meta":meta,"results":[row(f"RANDOM{n}",-1) for n in (1,3)]+[row(f"TARGET{h}_TOP{n}",.1) for h in (1,3) for n in (1,3)]}
    assert check(a)["eligible_for_next_research"]
    a["meta"]["coverage"]["overlap"]=1;assert not check(a)["eligible_for_next_research"]
    a["meta"]["coverage"]["overlap"]=0
    for r in a["results"]:
        if r["group"].startswith("TARGET"):
            for mode in ("FIXED","HOLD_BOARD"):r[mode]["executions"]["unresolved_exit"]=1
    assert not check(a)["eligible_for_next_research"]
    assert not check(a)["live_trading_approved"]
    print("4 acceptance checks passed")
if __name__=="__main__":
    if "--selftest" in sys.argv:test()
    else:main(pathlib.Path(sys.argv[1] if len(sys.argv)>1 else "stock-holdout-report/summary.json"))
