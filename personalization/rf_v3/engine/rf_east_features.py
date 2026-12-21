"""RF features from the exact selected physical segments; no routing changes."""
import logging
import numpy as np

LOG = logging.getLogger(__name__)
SCHEMA = "east_rf19_v1"
REGION_FEATURES = {
    "seoul": ("green", "water", "curve", "straight", "smooth", "tree", "culture"),
    "gg_east": ("green", "water", "curve", "straight", "smooth", "river", "valley", "forest2", "cafe", "rural"),
}
OPTIONAL_COLUMNS = ("river_s", "valley_s", "forest2_s", "cafe_s", "rural_s")


def available_optional_columns(path, reader):
    """Discover optional fields on the same default GPKG layer as EastEngine."""
    try:
        columns = reader(path, rows=0, ignore_geometry=True).columns
        return [c for c in OPTIONAL_COLUMNS if c in columns]
    except Exception:
        LOG.warning("RF optional fields could not be inspected; leave them missing", exc_info=True)
        return []


class RegionalFeatures:
    def __init__(self, segments):
        self.regions = segments["region"].to_numpy()
        keys = {f + "_s" for fs in REGION_FEATURES.values() for f in fs}
        self.values = {k: np.asarray(segments[k], dtype=float)
                       for k in keys if k in segments.columns}

    def extract(self, indices, lengths):
        idx = np.asarray(indices)
        length = np.asarray(lengths, dtype=float)
        if (idx.ndim != 1 or not np.issubdtype(idx.dtype, np.integer)
                or length.ndim != 1 or len(idx) != len(length) or not len(idx)
                or np.any(idx < 0) or np.any(idx >= len(self.regions))
                or not np.isfinite(length).all() or np.any(length <= 0)):
            return None
        regions = self.regions[idx]
        if not np.isin(regions, list(REGION_FEATURES)).all():
            return None
        total = float(length.sum())
        features = {}
        for region, keys in REGION_FEATURES.items():
            mask = regions == region
            features[region + "_ratio"] = float(length[mask].sum() / total)
            common_observed = False
            for feature in keys:
                key = region + "_rf_" + feature + "_s"
                col = self.values.get(feature + "_s")
                value = None
                if col is not None and mask.any():
                    x = col[idx]
                    valid = mask & np.isfinite(x) & (x >= 0) & (x <= 1)
                    if valid.any():
                        value = float(np.average(x[valid], weights=length[valid]))
                        if feature in ("green", "water", "curve", "straight", "smooth"):
                            common_observed = True
                features[key] = value
            # Do not label a present region with no observed common RF data.
            if mask.any() and not common_observed:
                return None
        return features
