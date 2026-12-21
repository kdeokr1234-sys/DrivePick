"""RF-only regression tests. No real roads, private DB or live server."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from unittest.mock import patch
import sys
import time
import unittest
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"server"))
import rf_trainer_v2 as trainer
from drivepick_rf_v2 import FEATURES, prepare_features

def ratings():
    rows=[]
    for g in range(6):
        for i in range(5):
            east = g%2
            value=(i+1)/5
            f={k: (value if k.startswith("gg_east_" if east else "seoul_") else None) for k in FEATURES}
            f.update(seoul_ratio=float(not east), gg_east_ratio=float(east))
            rows.append(dict(route_id=f"{g}-{i}", stars=i+1, trip_group=str(g), features=f))
    return rows

def wait_until(predicate, timeout=20):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError("background job timed out")

class SpeedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(lambda: wait_until(lambda: not trainer._INFLIGHT))
        self.kw=dict(rows=ratings(), db_path=Path(self.tmp.name)/"db", model_dir=self.tmp.name)

    def test_disk_memory_same_predictions_and_validation(self):
        original, initial=trainer.train_or_load(1,**self.kw)
        self.assertTrue(initial["validation_passed"],initial)
        trainer.clear_memory_cache()
        X=prepare_features(pd.DataFrame([r["features"] for r in self.kw["rows"]]))
        disk,s=trainer.train_or_load(1,**self.kw)
        self.assertEqual(s["cache_source"],"disk")
        with patch.object(trainer.joblib,"load",side_effect=AssertionError("disk read on cache hit")), \
             patch.object(trainer,"assess_validation",side_effect=AssertionError("retrain on cache hit")):
            memory,s2=trainer.get_or_schedule(1,**self.kw)
            self.assertEqual(s2["cache_source"],"memory")
            self.assertEqual(initial["validation"],s2["validation"])
            np.testing.assert_array_equal(original.predict(X),disk.predict(X))
            np.testing.assert_array_equal(original.predict(X),memory.predict(X))

    def test_changed_ratings_never_use_stale_model_and_no_duplicate_job(self):
        trainer.train_or_load(1,**self.kw)
        newrows=ratings()
        newrows[0]["stars"]=2
        new={**self.kw,"rows":newrows}
        started,release=Event(),Event()
        assess=trainer.assess_validation
        def slow(*a):
            started.set()
            if not release.wait(15):
                raise RuntimeError("test worker not released")
            return assess(*a)
        with patch.object(trainer,"assess_validation",side_effect=slow) as check:
            try:
                m,s=trainer.get_or_schedule(1,**new)
                self.assertIsNone(m)
                self.assertEqual(s["reason"],"training_pending")
                self.assertFalse(s["validation_passed"])
                self.assertTrue(started.wait(5))
                for _ in range(8):
                    m,s=trainer.get_or_schedule(1,**new)
                    self.assertIsNone(m)
                    self.assertFalse(s["validation_passed"])
                self.assertEqual(check.call_count,1)
            finally:
                release.set()
            wait_until(lambda:not trainer._INFLIGHT)
            m,s=trainer.get_or_schedule(1,**new)
            self.assertIsNotNone(m)
            self.assertEqual(s["cache_source"],"memory")
            self.assertEqual(check.call_count,1)

    def test_two_user_jobs_enter_training_independently(self):
        entered,release=Event(),Event()
        count=0
        lock=Lock()
        assess=trainer.assess_validation
        def slow(*a):
            nonlocal count
            with lock:
                count+=1
                if count==2:
                    entered.set()
            if not release.wait(15):
                raise RuntimeError("test worker not released")
            return assess(*a)
        with patch.object(trainer,"assess_validation",side_effect=slow):
            try:
                for user in (1,2):
                    model,status=trainer.get_or_schedule(user,**self.kw)
                    self.assertIsNone(model)
                    self.assertEqual(status["model_state"],"training")
                self.assertTrue(entered.wait(5),"global training lock blocks another account")
            finally:
                release.set()
            wait_until(lambda:not trainer._INFLIGHT)
        a,_=trainer.get_or_schedule(1,**self.kw)
        b,_=trainer.get_or_schedule(2,**self.kw)
        self.assertIsNotNone(a); self.assertIsNotNone(b); self.assertIsNot(a,b)

    def test_queue_limit_and_training_failure_fallback(self):
        started,release=Event(),Event()
        def fail(*a):
            started.set()
            if not release.wait(15):
                raise RuntimeError("test worker not released")
            raise RuntimeError("simulated failure")
        with patch.object(trainer,"MAX_PENDING",1), patch.object(trainer,"assess_validation",side_effect=fail):
            with self.assertLogs(trainer.LOG,level="ERROR"):
                try:
                    trainer.get_or_schedule(1,**self.kw)
                    self.assertTrue(started.wait(5))
                    m,s=trainer.get_or_schedule(2,**self.kw)
                    self.assertIsNone(m)
                    self.assertEqual(s["reason"],"training_busy")
                finally:
                    release.set()
                wait_until(lambda:not trainer._INFLIGHT)
            m,s=trainer.get_or_schedule(1,**self.kw)
            self.assertIsNone(m)
            self.assertFalse(s["validation_passed"])
            self.assertEqual(s["reason"],"training_failed")

    def test_memory_cache_bounded(self):
        with patch.object(trainer,"MEMORY_LIMIT",2):
            trainer.clear_memory_cache()
            # Harmless placeholders exercise eviction without training 3 models.
            for k in range(3):
                trainer._remember(Path(self.tmp.name)/str(k),{"signature":str(k)})
            self.assertEqual(len(trainer._MEMORY),2)
            self.assertIsNone(trainer._memory_hit(Path(self.tmp.name)/"0","0"))
            trainer.clear_memory_cache()

if __name__ == "__main__":
    unittest.main(verbosity=2)
