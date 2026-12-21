"""Owned NumPy CSR arrays and one locked, reusable C++ search context."""
import ctypes as ct
import math
from pathlib import Path
from threading import RLock

import numpy as np


INT = np.ctypeslib.ndpointer(dtype=np.int32, ndim=1, flags='C_CONTIGUOUS')
DOUBLE = np.ctypeslib.ndpointer(dtype=np.float64, ndim=1, flags='C_CONTIGUOUS')


class NativeSearch:
    def __init__(self, n, sources, targets, lengths, seconds, preferences):
        self.n = n
        self.sources = np.ascontiguousarray(sources, dtype=np.int32)
        self.targets = np.ascontiguousarray(targets, dtype=np.int32)
        self.lengths = np.ascontiguousarray(lengths, dtype=np.float64)
        self.seconds = np.ascontiguousarray(seconds, dtype=np.float64)
        self.preferences = np.ascontiguousarray(preferences, dtype=np.float64)
        m = len(sources)
        if n >= 2**30 or m >= 2**30:
            raise ValueError('Graph exceeds the native int32 CSR limit')
        assert self.preferences.shape in ((6, m), (7, m))
        assert np.isfinite(self.lengths).all() and (self.lengths > 0).all()
        assert np.isfinite(self.seconds).all() and (self.seconds > 0).all()
        required = self.preferences[:6]
        assert np.isfinite(required).all() and ((0 <= required) & (required <= 1)).all()
        if len(self.preferences) == 7:
            culture = self.preferences[6]
            assert (np.isnan(culture) | (np.isfinite(culture) & (culture >= 0) & (culture <= 1))).all()
        offsets, neighbors, ids = [], [], []
        cursor = 0
        for src, dst in ((self.sources, self.targets), (self.targets, self.sources)):
            order = np.argsort(src, kind='stable').astype(np.int32)
            offsets.append(np.r_[cursor, cursor + np.cumsum(np.bincount(src, minlength=n))].astype(np.int32))
            neighbors.append(dst[order])
            ids.append(order)
            cursor += m
        self.offsets = np.concatenate(offsets)
        self.neighbors = np.concatenate(neighbors)
        self.edge_ids = np.concatenate(ids)
        self.lib = ct.CDLL(str(Path(__file__).with_name('drivepick_east.so')))
        self.lib.drivepick_create.argtypes = [ct.c_int32, ct.c_int32, ct.c_int32, INT, INT, INT, DOUBLE, DOUBLE, DOUBLE]
        self.lib.drivepick_create.restype = ct.c_void_p
        self.lib.drivepick_destroy.argtypes = [ct.c_void_p]
        self.lib.drivepick_query.argtypes = [ct.c_void_p, ct.c_int32, ct.c_int32, ct.c_int32,
                                            ct.c_double, ct.c_double, DOUBLE, DOUBLE, DOUBLE, ct.c_double, INT,
                                            ct.POINTER(ct.c_int64)]
        self.lib.drivepick_query.restype = ct.c_int32
        self.context = self.lib.drivepick_create(n, m, len(self.preferences), self.offsets, self.neighbors, self.edge_ids,
                                                self.lengths, self.seconds, self.preferences.ravel())
        if not self.context:
            raise MemoryError('Native router could not allocate search storage')
        self.output = np.empty(n, dtype=np.int32)
        self.zeros = np.zeros(m, dtype=np.float64)
        self.zero_potential = np.zeros(n, dtype=np.float64)
        self.positions = None
        self.potential_pair = None
        self.lock = RLock()

    def set_positions(self, x, y, metric_bound):
        self.positions = np.asarray(x), np.asarray(y)
        self.metric_bound = float(metric_bound)
        assert len(x)==self.n and len(y)==self.n and 0<metric_bound<=1

    def path(self, source, target, feature=-1, strength=0, time_strength=0, narrow=None, relative=None, *, validated=False, heuristic=True):
        if not (math.isfinite(strength) and math.isfinite(time_strength) and strength >= 0 and time_strength >= 0):
            raise ValueError('Invalid native preference strength')
        check = not validated and (narrow is not None or relative is not None)
        narrow = self.zeros if narrow is None else np.ascontiguousarray(narrow, dtype=np.float64)
        relative = self.zeros if relative is None else np.ascontiguousarray(relative, dtype=np.float64)
        if len(narrow) != len(self.lengths) or len(relative) != len(self.lengths):
            raise ValueError('Penalty array size mismatch')
        if check and not (np.isfinite(narrow).all() and np.isfinite(relative).all() and
                (narrow >= 0).all() and (relative >= 0).all()):
            raise ValueError('Native edge penalties must be finite and nonnegative')
        with self.lock:
            potential = self.zero_potential
            if heuristic and self.positions is not None:
                x,y=self.positions
                if np.hypot(x[source]-x[target],y[source]-y[target])>=5000:
                    if self.potential_pair!=(source,target):
                        self.potential = np.ascontiguousarray(self.metric_bound *
                            (np.hypot(x-x[target],y-y[target])-np.hypot(x-x[source],y-y[source]))/2)
                        self.potential_pair=source,target
                    potential=self.potential
            scale = 1/(1+strength) if feature==6 else 1.
            visits = ct.c_int64()
            count = self.lib.drivepick_query(self.context, source, target, feature, strength, time_strength,
                                             narrow, relative, potential, scale, self.output, ct.byref(visits))
            if count == -1:
                raise ValueError('No directed route between the selected roads')
            if count < 0:
                raise RuntimeError('Native path search failed')
            return self.output[:count].copy(), visits.value

    def close(self):
        if getattr(self, 'context', None):
            self.lib.drivepick_destroy(self.context)
            self.context = None

    def __del__(self):
        self.close()
