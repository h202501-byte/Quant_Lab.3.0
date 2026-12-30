"""Recompute all exported values from per-symbol arrays and check split boundaries."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from prepare import FEATURES, SPLITS, TARGET, read_snapshot


def verify(db, folder):
    prices, market = read_snapshot(db)
    frames = []
    start = 0
    for name, end in zip(
        SPLITS,
        [int(len(market) * 0.6), int(len(market) * 0.8), len(market)],
        strict=True,
    ):
        df = pd.read_csv(folder / f"{name}.csv", parse_dates=["date", "target_date"])
        if df.columns.tolist() != ["date", "ticker", "target_date", *FEATURES, TARGET]:
            raise ValueError(f"Unexpected columns in {name}")
        positions = market.index.get_indexer(df.date)
        if not ((positions >= start) & (positions + 1 < end)).all():
            raise ValueError(f"Boundary leakage in {name}")
        if not (market.index[positions + 1] == df.target_date).all():
            raise ValueError("Target is not the next session")
        if not np.isfinite(df[TARGET]).all():
            raise ValueError("Missing target")
        frames.append(df)
        start = end
    latest = pd.read_csv(folder / "latest.csv", parse_dates=["date"])
    if (
        latest.columns.tolist() != ["date", "ticker", *FEATURES]
        or not latest.date.eq(market.index[-1]).all()
    ):
        raise ValueError("Invalid latest rows")
    panel = pd.concat([*frames, latest], ignore_index=True)
    if (
        panel.duplicated(["ticker", "date"]).any()
        or not np.isfinite(panel[FEATURES]).all().all()
    ):
        raise ValueError("Duplicate keys or invalid inputs")
    cutoffs = market.index[[int(len(market) * 0.6) - 1, int(len(market) * 0.8) - 1]]
    if set(panel.ticker) != set(prices.ticker):
        raise ValueError("Ticker coverage mismatch")
    for ticker, bars in prices.sort_values("date").groupby("ticker"):
        eligible = bars.date.iloc[20:]
        dates = eligible[~eligible.isin(cutoffs)]
        check = panel.loc[panel.ticker == ticker]
        if not np.array_equal(check.date, dates):
            raise ValueError(f"Coverage mismatch for {ticker}")
        idx = market.index.get_indexer(dates)
        i = pd.Index(bars.date).get_indexer(dates)
        p = bars.close.to_numpy()
        w = sliding_window_view(p, 21)[i - 20]
        v = sliding_window_view(bars.volume.to_numpy(), 20)[i - 19]
        refs = market.iloc[idx]
        expected = np.column_stack(
            [
                w[:, -1] / w[:, -2] - 1,
                w[:, -1] / w[:, -6] - 1,
                w[:, -1] / w[:, 0] - 1,
                (np.diff(w, axis=1) / w[:, :-1]).std(axis=1, ddof=1),
                v[:, -1] / v.mean(axis=1),
                w[:, -1] / w[:, 1:].mean(axis=1) - 1,
                refs.ndx.to_numpy() / market.ndx.to_numpy()[idx - 1] - 1,
                refs.sp500.to_numpy() / market.sp500.to_numpy()[idx - 1] - 1,
                refs.vix,
                refs.dgs10_prior,
                refs.dgs2_prior,
                refs.dxy,
            ]
        )
        np.testing.assert_allclose(
            check[FEATURES], expected, atol=1e-11, rtol=1e-10, err_msg=ticker
        )
        np.testing.assert_allclose(
            check[TARGET].iloc[:-1],
            p[i[:-1] + 1] / p[i[:-1]] - 1,
            atol=1e-14,
            rtol=1e-12,
            err_msg=ticker,
        )
    print(
        f"Verified {len(panel)} feature rows and {len(panel) - len(latest)} next-session targets"
    )


if __name__ == "__main__":
    verify(Path(sys.argv[1]), Path(sys.argv[2]))
