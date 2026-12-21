"""Read-only audit of DrivePick preference weights, using the existing real route engine.

Default: two actual OD groups, five preference keys, fixed k values and existing adaptive k.
--full: six OD groups in both directions; considerably slower.
--self-test: tiny synthetic fixture, no road data required.
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import math
from pathlib import Path
import runpy
from datetime import datetime

TRIPS = [
    ("01_konkuk_dasan", (37.5404,127.0692), (37.6156,127.1529)),
    ("02_seoul_gapyeong", (37.5547,126.9707), (37.8147,127.5107)),
    ("03_gangnam_yangpyeong", (37.4979,127.0276), (37.4927,127.4918)),
    ("04_jamsil_gwangju", (37.5133,127.1001), (37.3996,127.2524)),
    ("05_cheongnyangni_deokso", (37.5803,127.0469), (37.5869,127.2089)),
    ("06_hanam_seoul", (37.5393,127.2148), (37.5547,126.9707)),
]
KEYS = ("straight","water","green","cafe","curve")
FIXED_K = (0, 1, 10, 50)

FIELDS = ("trip","leg","preference","method","k","km","minutes","distance_extra_pct",
          "time_extra_pct","score","score_gain","score_coverage_pct","narrow2_total_m",
          "narrow2_outside_near_m","narrow1_total_m","turn_violations","within_limits",
          "feasible","same_as_baseline","error")

def path_metrics(e, path, key, near):
    edges=[(x,y,e["G"][x][y]) for x,y in zip(path,path[1:])]
    km, minutes=e["km_min"](path)
    length=sum(float(d["length"]) for _,_,d in edges)
    if not math.isfinite(length) or length<=0 or not math.isfinite(minutes) or minutes<=0:
        raise ValueError("invalid route length or time")
    score=sum(float(d[key])*float(d["length"]) for _,_,d in edges)/length
    if not math.isfinite(score) or not 0<=score<=1:
        raise ValueError("invalid engine score")
    # Effective engine score uses zero for missing features. Coverage is tracked separately
    # using the corresponding original segment, when present.
    src=e.get("seg")
    coverage=None
    if src is not None and key+"_s" in src.columns:
        valid=sum(float(d["length"]) for _,_,d in edges if e["pd"].notna(src.iloc[d["seg"]][key+"_s"]))
        coverage=100*valid/length
    return dict(km=km, minutes=minutes, score=score, score_coverage_pct=coverage,
        narrow2_total_m=sum(d["length"] for _,_,d in edges if d["nlv"]==2),
        narrow2_outside_near_m=sum(d["length"] for x,_,d in edges if d["nlv"]==2 and e["real"](x) not in near),
        narrow1_total_m=sum(d["length"] for _,_,d in edges if d["nlv"]==1),
        turn_violations=e["violations"](path))

def row(e, trip, leg, key, method, k, path, raw, base, near):
    m=path_metrics(e,path,key,near)
    de=100*(m["km"]/base["km"]-1)
    te=100*(m["minutes"]/base["minutes"]-1)
    within=(m["km"]/base["km"]-1<=e["MAX_DETOUR"]+1e-10 and
            m["minutes"]/base["minutes"]-1<=e["MAX_TIME"]+1e-10)
    return dict(trip=trip,leg=leg,preference=key,method=method,k=k,**m,
                distance_extra_pct=de,time_extra_pct=te,score_gain=m["score"]-base["score"],
                within_limits=within,feasible=within and m["turn_violations"]==0,
                same_as_baseline=path==raw,error="")

def audit_leg(e, trip, leg, start, end, keys, emit):
    s,t=e["nearest"](*start),e["nearest"](*end)
    if s==t: raise ValueError("same start/end node")
    raw=e["nx"].shortest_path(e["G"],s,t,weight="length")
    near=e["near_set"](s,t)
    for key in keys:
        base=path_metrics(e,raw,key,near)
        emit(row(e,trip,leg,key,"pure_shortest",0,raw,raw,base,near))
        # Use the real engine's own cost function, without editing its globals.
        fixed=sorted({float(k) for k in FIXED_K if k<=e["K_MAX"]}|{float(e["K_MAX"])})
        for k in fixed:
            try:
                p=e["nx"].shortest_path(e["G"],s,t,weight=e["cost"](key,k,near))
                emit(row(e,trip,leg,key,"fixed",k,p,raw,base,near))
            except Exception as err:
                emit(dict(trip=trip,leg=leg,preference=key,method="fixed",k=k,error=repr(err)))
        try:
            p,k=e["route"](s,t,key)
            emit(row(e,trip,leg,key,"adaptive",k,p,raw,base,near))
        except Exception as err:
            emit(dict(trip=trip,leg=leg,preference=key,method="adaptive",error=repr(err)))

def fmt(v, digits=2):
    return "-" if v is None or v=="" else f"{v:.{digits}f}" if isinstance(v,(int,float)) else str(v)

def summarize(rows):
    grouped={}
    for r in rows:
        grouped.setdefault((r["trip"],r["leg"],r["preference"]),[]).append(r)
    summary=[]
    for (trip,leg,key), batch in grouped.items():
        adaptive=next((r for r in batch if r["method"]=="adaptive" and not r.get("error")),None)
        feasible=[r for r in batch if r["method"]=="fixed" and not r.get("error") and r.get("feasible")]
        # Discrete sensitivity test only: this is not a continuous global optimum.
        # If target scores tie, prefer lower narrow exposure, then shorter route, then lower k.
        best=max(feasible,key=lambda r:(round(r["score"],10),-r["narrow2_outside_near_m"],-r["km"],-r["k"]),default=None)
        s={"trip":trip,"leg":leg,"preference":key,"adaptive_k":adaptive["k"] if adaptive else "",
           "adaptive_score_gain":adaptive["score_gain"] if adaptive else "",
           "adaptive_distance_extra_pct":adaptive["distance_extra_pct"] if adaptive else "",
           "adaptive_time_extra_pct":adaptive["time_extra_pct"] if adaptive else "",
           "adaptive_feasible":adaptive["feasible"] if adaptive else "",
           "adaptive_narrow2_outside_near_m":adaptive["narrow2_outside_near_m"] if adaptive else "",
           "adaptive_score_coverage_pct":adaptive["score_coverage_pct"] if adaptive else "",
           "best_tested_fixed_k":best["k"] if best else "",
           "best_tested_fixed_score_gain":best["score_gain"] if best else "",
           "best_tested_fixed_distance_extra_pct":best["distance_extra_pct"] if best else "",
           "best_tested_fixed_time_extra_pct":best["time_extra_pct"] if best else "",
           "best_tested_fixed_narrow2_outside_near_m":best["narrow2_outside_near_m"] if best else "",
           "fixed_beats_adaptive_score":bool(best and adaptive and best["score"]>adaptive["score"]+1e-9),
           "tested_fixed_feasible_count":len(feasible),
           "errors":sum(bool(r.get("error")) for r in batch)}
        summary.append(s)
    return summary

def self_test():
    # Small synthetic graph demonstrates that increasing k can improve score,
    # but that not every preferable path is within the configured limit.
    class MiniNX:
        def shortest_path(self,g,s,t,weight):
            return min(paths,key=lambda p:sum((g[x][y][weight] if isinstance(weight,str) else weight(x,y,g[x][y])) for x,y in zip(p,p[1:])))
    paths=[[0,1,3],[0,2,3],[0,4,3]]
    g={0:{},1:{},2:{},4:{}}
    for mid,length,value in [(1,100,.2),(2,120,.8),(4,180,.95)]:
        for x,y in [(0,mid),(mid,3)]:
            g[x][y]=dict(length=length,green=value,nlv=0,sec=length/10)
    def cost(key,k,near):
        return lambda x,y,d:d["length"]*(1+k*(1-d[key]))
    def km_min(p):
        es=[g[x][y] for x,y in zip(p,p[1:])]
        return sum(d["length"] for d in es)/1000,sum(d["sec"] for d in es)/60
    e=dict(G=g,nx=MiniNX(),cost=cost,km_min=km_min,near_set=lambda s,t:set(),nearest=lambda x,y:int(x),
           real=lambda x:x,violations=lambda p:0,MAX_DETOUR=.3,MAX_TIME=.5,K_MAX=50.)
    e["route"]=lambda s,t,key:(paths[1],1.)
    rows=[]; audit_leg(e,"fixture","out",(0,0),(3,0),("green",),rows.append)
    assert len(rows)==6 and rows[0]["same_as_baseline"]
    assert rows[2]["score_gain"]>.5 and rows[2]["feasible"]
    # At least one sampled high-k path sacrifices too much distance.
    assert any(r["method"]=="fixed" and not r["feasible"] for r in rows)
    a=summarize(rows)[0]
    assert a["adaptive_feasible"] and a["tested_fixed_feasible_count"]>=2 and not a["fixed_beats_adaptive_score"]
    print("WEIGHT AUDIT SELF-TEST PASSED (synthetic fixture only)")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine",type=Path,default=Path.cwd()/"서울경기_통합"/"integrated_engine.py")
    p.add_argument("--full",action="store_true")
    p.add_argument("--self-test",action="store_true")
    args=p.parse_args()
    if args.self_test: self_test(); return
    engine=args.engine.resolve()
    if not engine.is_file(): raise SystemExit("Engine not found: "+str(engine))
    # Reject test_total_rf.py or other scripts which generate/overwrite route outputs.
    if engine.name!="integrated_engine.py": raise SystemExit("Use integrated_engine.py, not a route export script.")
    for n in ("total_segments.gpkg","total_nodes.gpkg","total_restrictions.csv"):
        if not (engine.parent/n).is_file(): raise SystemExit("Missing real road data: "+n)
    print("Loading existing graph once. Please wait.",flush=True)
    e=runpy.run_path(str(engine))
    required=("G","nx","cost","route","km_min","near_set","nearest","violations","real","MAX_DETOUR","MAX_TIME","K_MAX","NW","NW1","REL","NEAR")
    if not all(k in e for k in required): raise SystemExit("Engine interface differs from audited version. No sweep run.")
    if not all(k in e["PRESETS"].values() for k in KEYS): raise SystemExit("Engine preference keys differ. No sweep run.")
    selected=TRIPS if args.full else [TRIPS[3],TRIPS[5]]
    out=Path.cwd()/("weight_audit_"+datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    out.mkdir()
    rows=[]
    settings={k:e[k] for k in ("MAX_DETOUR","MAX_TIME","K_MAX","NW","NW1","REL","NEAR")}
    (out/"settings.txt").write_text("engine="+str(engine)+"\nengine_sha256="+hashlib.sha256(engine.read_bytes()).hexdigest()+"\n"+str(settings)+"\nmode="+("full" if args.full else "quick")+
        "\nCompleted result requires SWEEP COMPLETE.\n",encoding="utf-8")
    with (out/"weight_results.csv").open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=FIELDS); w.writeheader(); f.flush()
        def emit(r):
            rows.append(r); w.writerow(r); f.flush()
            print(r["trip"],r["leg"],r["preference"],r["method"],"k="+fmt(r.get("k")),
                  "score="+fmt(r.get("score"),3),"distance%="+fmt(r.get("distance_extra_pct"),1),
                  "time%="+fmt(r.get("time_extra_pct"),1),"feasible="+str(r.get("feasible",False)),
                  r.get("error",""),flush=True)
        for trip,a,b in selected:
            audit_leg(e,trip,"out",a,b,KEYS,emit)
            if args.full: audit_leg(e,trip,"back",b,a,KEYS,emit)
    sums=summarize(rows)
    with (out/"weight_summary.csv").open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=list(sums[0]));w.writeheader();w.writerows(sums)
    print("\n=== WEIGHT AUDIT SUMMARY ===",flush=True)
    for a in sums:
        print(a["trip"],a["leg"],a["preference"],"adaptive k="+fmt(a["adaptive_k"]),
              "gain="+fmt(a["adaptive_score_gain"],3),"distance%="+fmt(a["adaptive_distance_extra_pct"],1),
              "time%="+fmt(a["adaptive_time_extra_pct"],1),"feasible="+str(a["adaptive_feasible"]),
              "best tested k="+fmt(a["best_tested_fixed_k"]),"fixed gain="+fmt(a["best_tested_fixed_score_gain"],3),
              "outside narrow2(m)="+fmt(a["adaptive_narrow2_outside_near_m"],1),"errors="+str(a["errors"]),flush=True)
    print("Adaptive feasible:",sum(a["adaptive_feasible"] is True for a in sums),"/",len(sums))
    print("Positive adaptive target-score gain:",sum(isinstance(a["adaptive_score_gain"],(int,float)) and a["adaptive_score_gain"]>1e-9 for a in sums),"/",len(sums))
    print("Feasible tested fixed score beats adaptive:",sum(a["fixed_beats_adaptive_score"] for a in sums),"/",len(sums))
    print("Errors:",sum(a["errors"] for a in sums))
    print("Results:",out)
    print("SWEEP COMPLETE (review results; not a global optimization proof)")
if __name__=="__main__": main()
