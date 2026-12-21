"""Synthetic repeatable RF benchmark (not live routing latency).
Baseline = previous disk-per-request behavior, same signature and model.
Measures RF only, excludes DB reads, network and route search.
"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
from time import perf_counter,sleep
from statistics import median
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import rf_trainer_v2 as t
from drivepick_rf_v2 import FEATURES,prepare_features

def main():
    rng=np.random.default_rng(42)
    rows=[]
    for i in range(60):
        east=i%2
        f={k:float(rng.uniform()) if k.startswith("gg_east_" if east else "seoul_") else None for k in FEATURES}
        f.update(seoul_ratio=float(not east),gg_east_ratio=float(east))
        rows.append(dict(route_id=str(i),stars=1+int(5*f["gg_east_rf_green_s" if east else "seoul_rf_green_s"]),trip_group=str(i//5),features=f))
    X=prepare_features(pd.DataFrame([r["features"] for r in rows[:3]]))
    with TemporaryDirectory() as d:
        kw=dict(rows=rows,db_path=Path(d)/"db",model_dir=d)
        start=perf_counter(); model,status=t.train_or_load(1,**kw)
        training_ms=(perf_counter()-start)*1000
        expected=model.predict(X)
        disk, memory=[],[]
        for _ in range(40):
            t.clear_memory_cache()
            start=perf_counter()
            m,s=t.train_or_load(1,**kw); pred=m.predict(X)
            disk.append((perf_counter()-start)*1000)
            assert s["cache_source"]=="disk"
            np.testing.assert_array_equal(expected,pred)
            start=perf_counter()
            m,s2=t.get_or_schedule(1,**kw); pred=m.predict(X)
            memory.append((perf_counter()-start)*1000)
            assert s2["cache_source"]=="memory"
            np.testing.assert_array_equal(expected,pred)
        start=perf_counter(); m,s=t.get_or_schedule(2,**kw)
        request_ms=(perf_counter()-start)*1000
        assert m is None and s["model_state"]=="training"
        end=perf_counter()+30
        while t._INFLIGHT and perf_counter()<end:
            sleep(.01)
        assert not t._INFLIGHT
        m,s=t.get_or_schedule(2,**kw)
        assert m is not None
        np.testing.assert_array_equal(expected,m.predict(X))
        report=dict(synthetic_ratings=60,candidates=3,repetitions=40,
            sync_training_ms=round(training_ms,3),
            disk_per_request_median_ms=round(median(disk),3),
            memory_cached_median_ms=round(median(memory),3),
            warm_rf_reduction_percent=round(100*(1-median(memory)/median(disk)),2),
            background_submit_ms=round(request_ms,3),same_predictions=True,
            same_validation=(status["validation"]==s["validation"]),
            validation_passed=s["validation_passed"])
        print(json.dumps(report,indent=2))
if __name__=="__main__":
    main()
