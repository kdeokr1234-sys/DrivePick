
from pathlib import Path

import numpy as np
import pandas as pd

from sklearn.ensemble import RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline

BASE = Path(__file__).resolve().parent

COMMON = [
    "green", "water", "curve",
    "straight", "smooth"
]

SEOUL = COMMON + ["tree", "culture"]

GG_EAST = COMMON + [
    "river", "valley", "forest2",
    "cafe", "rural"
]

FEATURES = (
    ["seoul_ratio", "gg_east_ratio"]
    + [f"seoul_rf_{f}_s" for f in SEOUL]
    + [f"gg_east_rf_{f}_s" for f in GG_EAST]
)


def create_model():

    return Pipeline([
        (
            "imputer",
            SimpleImputer(
                strategy="constant",
                fill_value=-1,
                keep_empty_features=True
            )
        ),
        (
            "rf",
            RandomForestRegressor(
                n_estimators=120,
                min_samples_leaf=2,
                random_state=42
            )
        )
    ])


def prepare_features(df):

    X = df[FEATURES].copy()

    X = X.apply(
        pd.to_numeric,
        errors="raise"
    )

    invalid = (
        X.notna()
        & ((X < 0) | (X > 1))
    )

    if invalid.any().any():
        raise ValueError("Invalid feature score")

    return X


if __name__ == "__main__":

    df = pd.read_csv(
        BASE / "route_features_v2.csv"
    )

    X = prepare_features(df)

    print("=== DrivePick RF V2 ===")
    print("Routes:", len(X))
    print("Input features:", len(FEATURES))
    print("Missing values:", X.isna().sum().sum())

    # 기능 검증용 가상 별점
    # 실제 사용자 평가 데이터가 아님
    demo_ratings = {
        "최단": 2,
        "직선길": 3,
        "수변길": 5,
        "숲길": 5,
        "카페길": 4
    }

    y = df["preset"].map(demo_ratings)

    model = create_model()

    model.fit(X, y)

    df["estimated_stars"] = np.clip(
        model.predict(X), 1, 5
    )

    result = df[
        ["preset", "estimated_stars"]
    ].sort_values(
        "estimated_stars",
        ascending=False
    )

    print("\n=== DEMO prediction ===")
    print(result.round(3).to_string(index=False))
    print("\nRF V2 test completed")
