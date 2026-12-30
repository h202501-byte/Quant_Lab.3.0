"""Fit one pooled Ridge pipeline. Select alpha by validation RMSE only."""

import argparse
import hashlib
import json
import platform
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from prepare import FEATURES, SPLITS, TARGET

GRID = tuple(10.0**i for i in range(-2, 8))


def read_table(folder, name, previous_end=None):
    df = pd.read_csv(folder / f"{name}.csv", parse_dates=["date", "target_date"])
    if list(df.columns) != ["date", "ticker", "target_date", *FEATURES, TARGET]:
        raise ValueError("Unexpected schema")
    if (
        df.empty
        or df.duplicated(["date", "ticker"]).any()
        or df.isna().any().any()
        or not np.isfinite(df[FEATURES + [TARGET]]).all().all()
        or not df.target_date.gt(df.date).all()
    ):
        raise ValueError(f"Invalid {name} data")
    if previous_end is not None and df.date.min() <= previous_end:
        raise ValueError("Overlapping date ranges")
    return df


def fit(train, alpha):
    model = make_pipeline(StandardScaler(), Ridge(alpha=alpha, solver="svd"))
    return model.fit(train[FEATURES], train[TARGET])


def scores(y, p):
    y = np.asarray(y)
    moving = y != 0
    return {
        "mae": float(mean_absolute_error(y, p)),
        "rmse": float(root_mean_squared_error(y, p)),
        "r2": float(r2_score(y, p)),
        "direction": float((np.sign(y[moving]) == np.sign(p[moving])).mean())
        if moving.any() and np.any(p)
        else None,
    }


def compare(df, model, mean):
    y = df[TARGET].to_numpy()
    pred = model.predict(df[FEATURES])
    return {
        "ridge": scores(y, pred),
        "unchanged": scores(y, np.zeros_like(y)),
        "train_mean": scores(y, np.full_like(y, mean)),
        "up_fraction": float((y[y != 0] > 0).mean()) if np.any(y) else None,
        "nonflat_rows": int((y != 0).sum()),
    }


def select(train, validation):
    trials = []
    for alpha in GRID:
        model = fit(train, alpha)
        pred = model.predict(validation[FEATURES])
        trials.append({"alpha": alpha, **scores(validation[TARGET], pred)})
    best = min(trials, key=lambda item: item["rmse"])
    return fit(train, best["alpha"]), trials


def walk_forward(train, alpha):
    # Keep complete trading days together and purge labels crossing each cutoff.
    blocks = np.array_split(np.sort(train.date.unique()), 5)
    folds = []
    for block in blocks[1:]:
        earlier = train[train.target_date < block[0]]
        later = train[train.date.isin(block) & (train.target_date <= block[-1])]
        m = fit(earlier, alpha)
        folds.append(
            {
                "start": str(later.date.min().date()),
                "last_target": str(later.target_date.max().date()),
                "train_rows": len(earlier),
                "rows": len(later),
                **compare(later, m, earlier[TARGET].mean()),
            }
        )
    return folds


def save_json(path, data):
    path.write_text(
        json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def run(folder, out):
    train = read_table(folder, "train")
    val = read_table(folder, "validation", train.target_date.max())
    model, trials = select(train, val)
    scaler, ridge = model.steps[0][1], model.steps[1][1]
    folds = walk_forward(train, ridge.alpha)
    # The final pipeline is frozen before the held-out table is opened.
    test = read_table(folder, "test", val.target_date.max())
    tables = dict(zip(SPLITS, [train, val, test], strict=True))
    mean = float(train[TARGET].mean())
    metrics = {key: compare(df, model, mean) for key, df in tables.items()}
    out.mkdir(exist_ok=True, parents=True)
    path = out / "model.joblib"
    joblib.dump(model, path, compress=3)
    restored = joblib.load(path)
    x = test[FEATURES]
    predicted = model.predict(x)
    np.testing.assert_array_equal(restored.predict(x), predicted)
    params = {
        "features": FEATURES,
        "mean": scaler.mean_.tolist(),
        "scale": scaler.scale_.tolist(),
        "coef": ridge.coef_.tolist(),
        "intercept": float(ridge.intercept_),
        "alpha": ridge.alpha,
    }
    save_json(out / "parameters.json", params)
    manual = (
        (x.to_numpy() - scaler.mean_) / scaler.scale_
    ) @ ridge.coef_ + ridge.intercept_
    np.testing.assert_allclose(manual, predicted, rtol=1e-12, atol=1e-14)
    metadata = {
        "target": TARGET,
        "model": "StandardScaler + Ridge",
        "alpha": ridge.alpha,
        "selection": "Minimum validation RMSE",
        "train_mean": mean,
        "versions": {
            "python": platform.python_version(),
            "sklearn": sklearn.__version__,
            "joblib": joblib.__version__,
            "numpy": np.__version__,
            "pandas": pd.__version__,
        },
        "model_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "sets": {
            k: {
                "rows": len(df),
                "tickers": df.ticker.nunique(),
                "start": str(df.date.min().date()),
                "last_target": str(df.target_date.max().date()),
                "sha256": hashlib.sha256(
                    (folder / f"{k}.csv").read_bytes()
                ).hexdigest(),
            }
            for k, df in tables.items()
        },
    }
    save_json(out / "metadata.json", metadata)
    save_json(out / "metrics.json", metrics)
    save_json(out / "validation_grid.json", trials)
    save_json(out / "walk_forward.json", folds)
    audit = test[["ticker", "date", "target_date", TARGET]].copy()
    audit["predicted"] = predicted
    audit["residual"] = audit[TARGET] - predicted
    audit.to_csv(out / "test_predictions.csv", index=False)
    print("Selected alpha", ridge.alpha)
    print(json.dumps(metrics, indent=2))
    print([(t["alpha"], round(t["rmse"], 9)) for t in trials])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    run(args.folder, args.out)
