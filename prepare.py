"""Create pooled, unscaled feature and target tables from a clean snapshot."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import exchange_calendars as xc
import numpy as np
import pandas as pd

FEATURES = [
    "return_1d",
    "return_5d",
    "return_20d",
    "volatility_20d",
    "volume_ratio",
    "ma20_ratio",
    "nasdaq_return",
    "sp500_return",
    "vix",
    "treasury_10y",
    "treasury_2y",
    "dollar_index",
]
TARGET = "target_return_1d"
SPLITS = ("train", "validation", "test")


def read_snapshot(path):
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    ) as con:
        prices = pd.read_sql(
            "SELECT date,ticker,close,volume FROM prices", con, parse_dates=["date"]
        )
        market = pd.read_sql(
            "SELECT * FROM market ORDER BY date",
            con,
            parse_dates=["date"],
            index_col="date",
        )
    sessions = xc.get_calendar("XNYS").sessions_in_range(
        market.index[0], market.index[-1]
    )
    if not market.index.equals(sessions):
        raise ValueError("Incomplete market calendar")
    return prices, market


def feature_panel(prices, market):
    market = market.rename_axis("date")
    days = market.index
    if len(days) < 21 or not days.is_monotonic_increasing or not days.is_unique:
        raise ValueError("Invalid session index")
    if not prices.date.isin(days).all() or prices.ticker.isna().any():
        raise ValueError("Unknown date or missing ticker")
    for name in ("dgs2", "dgs10"):
        lag = days - pd.to_datetime(market[name + "_prior_date"])
        if not lag.dt.days.between(1, 7).all():
            raise ValueError("Rate date must precede the feature date by 1 to 7 days")
    for values in (prices[["volume", "close"]], market[["ndx", "sp500", "vix", "dxy"]]):
        if not (np.isfinite(values) & (values > 0)).all().all():
            raise ValueError("Nonpositive or missing price, index or volume")

    # Wide matrices align every ticker with the exchange calendar before shifting.
    close = prices.pivot(index="date", columns="ticker", values="close").reindex(days)
    volume = prices.pivot(index="date", columns="ticker", values="volume").reindex(days)
    if (close.notna().cummax() & close.isna()).any().any():
        raise ValueError("Gap after a ticker's first observation")
    daily = close.pct_change(fill_method=None)
    fields = {
        "return_1d": daily,
        "return_5d": close.pct_change(5, fill_method=None),
        "return_20d": close.pct_change(20, fill_method=None),
        "volatility_20d": daily.rolling(20).std(ddof=1),
        "volume_ratio": volume / volume.rolling(20).mean(),
        "ma20_ratio": close / close.rolling(20).mean() - 1,
        TARGET: close.shift(-1) / close - 1,
    }
    common = pd.DataFrame(
        {
            "nasdaq_return": market.ndx.pct_change(fill_method=None),
            "sp500_return": market.sp500.pct_change(fill_method=None),
            "vix": market.vix,
            "treasury_10y": market.dgs10_prior,
            "treasury_2y": market.dgs2_prior,
            "dollar_index": market.dxy,
            "target_date": days.to_series().shift(-1),
        }
    )
    ready = close.notna() & close.shift(20).notna()
    panel = pd.DataFrame(
        {key: value.stack(future_stack=True) for key, value in fields.items()}
    )
    panel = (
        panel.loc[ready.stack(future_stack=True)].join(common, on="date").reset_index()
    )
    panel = panel.sort_values(["date", "ticker"], ignore_index=True)
    if not np.isfinite(panel[FEATURES]).all().all():
        raise ValueError("Invalid feature values")
    return panel


def make_tables(prices, market):
    days = market.index
    panel = feature_panel(prices, market)
    latest = panel.loc[panel.date == days[-1], ["date", "ticker", *FEATURES]].copy()
    labeled = panel.loc[
        panel.date < days[-1], ["date", "ticker", "target_date", *FEATURES, TARGET]
    ]
    if not np.isfinite(labeled[TARGET]).all():
        raise ValueError("Invalid target")
    boundaries = np.split(days.to_numpy(), [len(days) * 3 // 5, len(days) * 4 // 5])
    tables = {}
    for name, period in zip(SPLITS, boundaries, strict=True):
        subset = labeled.loc[
            labeled.date.ge(period[0]) & labeled.target_date.le(period[-1])
        ]
        if subset.empty:
            raise ValueError(f"Empty {name} split")
        tables[name] = subset.reset_index(drop=True)
    stats = {
        "source_rows": len(prices),
        "sessions": len(days),
        "warmup_rows": len(prices) - len(panel),
        "boundary_rows": len(labeled) - sum(map(len, tables.values())),
        "labeled_rows": sum(map(len, tables.values())),
        "source_tickers": prices.ticker.nunique(),
        "features": FEATURES,
        "target": TARGET,
        "scaled": False,
        "tables": {},
    }
    tables["latest"] = latest.reset_index(drop=True)
    for name, table in tables.items():
        stats["tables"][name] = {
            "rows": len(table),
            "tickers": table.ticker.nunique(),
            "start": str(table.date.min().date()),
            "end": str(table.date.max().date()),
            "last_target": str(table.target_date.max().date())
            if name != "latest"
            else None,
        }
    return tables, stats


def load_xy(folder, split="train"):
    """Keep identifiers and label dates out of the numeric model inputs."""
    if split not in SPLITS:
        raise ValueError(split)
    table = pd.read_csv(Path(folder) / f"{split}.csv")
    return table[FEATURES], table[TARGET]


def build(db, out):
    tables, stats = make_tables(*read_snapshot(db))
    out.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        df.to_csv(out / f"{name}.csv", index=False, date_format="%Y-%m-%d")
    report = json.dumps(stats, indent=2)
    (out / "manifest.json").write_text(report + "\n")
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("db", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    build(args.db, args.out)
