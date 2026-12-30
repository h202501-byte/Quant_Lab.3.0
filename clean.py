"""Validate a frozen snapshot and build daily research tables in SQLite."""

import argparse
import json
import sqlite3
from pathlib import Path

import exchange_calendars as xc
import numpy as np
import pandas as pd

from collect import INDICES, members

NY = "America/New_York"
PRICES = ["open", "high", "low", "close", "adj_close"]
# Ferrovial's pre-Nasdaq OTC series includes many zero-volume quotations.
START = {"FER": "2024-05-09"}


def dates(seconds):
    return pd.to_datetime(seconds, unit="s", utc=True).tz_convert(NY).tz_localize(None)


def chart(raw, key):
    doc = json.loads((raw / f"{key}.json").read_bytes())["chart"]["result"][0]
    if doc["meta"]["symbol"] != INDICES.get(key, key):
        raise ValueError(f"Unexpected symbol in {key}")
    df = pd.DataFrame(doc["indicators"]["quote"][0], index=dates(doc["timestamp"]))
    df["adj_close"] = doc["indicators"]["adjclose"][0]["adjclose"]
    return df.sort_index(), doc.get("events", {})


def add_events(df, events):
    for kind, col in [("dividends", "dividend"), ("splits", "split_ratio")]:
        values = {}
        for e in events.get(kind, {}).values():
            day = dates([e["date"]])[0].normalize()
            if col == "dividend":
                values[day] = values.get(day, 0) + e["amount"]
            else:
                ratio = e["numerator"] / e["denominator"]
                values[day] = values.get(day, 1) * ratio
        df[col] = pd.Series(values, dtype=float).reindex(df.index, fill_value=0)
    return df


def clean_prices(df, sessions, ticker):
    df = df.copy()
    df.index = df.index.normalize()
    df = df.loc[df.index.isin(sessions), PRICES + ["volume"]].sort_index()
    before = len(df)
    if ticker in START:
        df = df.loc[START[ticker] :]
    eligible = len(df)
    df = df.reset_index(names="date").drop_duplicates().set_index("date")
    if df.index.has_duplicates:
        raise ValueError(f"Conflicting quotations for {ticker}")
    valid = np.isfinite(df).all(axis=1) & df[PRICES].gt(0).all(axis=1)
    valid &= (df.volume > 0) & (df.volume % 1 == 0)
    valid &= df.high >= df[["open", "close", "low"]].max(axis=1)
    valid &= df.low <= df[["open", "close"]].min(axis=1)
    out = df.loc[valid].copy()
    if out.empty or out.index[-1] != sessions[-1]:
        raise ValueError(f"Missing final daily bar for {ticker}")
    out["volume"] = out.volume.astype("int64")
    out.insert(0, "ticker", ticker)
    stats = {
        "ticker": ticker,
        "source_rows": before,
        "pre_listing": before - eligible,
        "duplicates": eligible - len(df),
        "invalid": len(df) - len(out),
        "rows": len(out),
        "first": str(out.index[0].date()),
        "last": str(out.index[-1].date()),
        "gaps": len(sessions[sessions >= out.index[0]].difference(out.index)),
    }
    return out, stats


def market_close(df, sessions, key):
    # DXY may append an evening live tick for the next session on the same NY date.
    if key == "dxy":
        df = df.loc[df.index.hour < 18]
    s = df.close.copy()
    s.index = s.index.normalize()
    s = s.loc[s.index.isin(sessions)].dropna()
    if s.index.has_duplicates:
        raise ValueError(f"Ambiguous index close for {key}")
    s = s.reindex(sessions)
    if not (np.isfinite(s) & (s > 0)).all():
        raise ValueError(f"Invalid or missing index close for {key}")
    return s


def reconcile(raw, market):
    """Prefer Cboe for VIX, FRED for NDX and SPX. Preserve observed differences."""
    checks = []
    for key, code in [("ndx", "NASDAQ100"), ("sp500", "SP500"), ("vix", "VIXCLS")]:
        fred = pd.read_csv(
            raw / f"{code}.csv", index_col=0, parse_dates=[0], na_values=["."]
        )[code]
        fred = fred.reindex(market.index)
        yahoo = market[key]
        primary = fred
        if key == "vix":
            cboe = pd.read_csv(
                raw / "VIX_History.csv",
                index_col=0,
                parse_dates=[0],
                date_format="%m/%d/%Y",
            ).CLOSE.reindex(market.index)
            primary = cboe.fillna(fred)
        chosen = primary.fillna(yahoo)
        if not (np.isfinite(chosen) & (chosen > 0)).all():
            raise ValueError(f"Invalid reference for {key}")
        different = (fred - yahoo).abs().gt(0.015) | (chosen - yahoo).abs().gt(0.015)
        checks.append(
            pd.DataFrame(
                {"series": key, "yahoo": yahoo, "fred": fred, "selected": chosen}
            )[different]
        )
        market[key] = chosen
        market[key + "_source"] = np.where(fred.notna(), "FRED", "Yahoo")
        if key == "vix":
            market.loc[cboe.notna(), "vix_source"] = "Cboe"
    return pd.concat(checks).reset_index(names="date")


def rates(raw, sessions):
    data = pd.DataFrame(index=sessions)
    for code in ("DGS2", "DGS10"):
        obs = (
            pd.read_csv(
                raw / f"{code}.csv", index_col=0, parse_dates=[0], na_values=["."]
            )[code]
            .dropna()
            .sort_index()
        )
        if obs.index.has_duplicates or not np.isfinite(obs).all():
            raise ValueError(f"Invalid {code}")
        # Only use observations strictly earlier than the US equity session.
        previous = obs.index.get_indexer(sessions, method="pad")
        previous -= sessions.isin(obs.index).astype(int)
        if (previous < 0).any():
            raise ValueError(f"Insufficient {code} history")
        used = obs.index[previous]
        if ((sessions - used).days > 7).any():
            raise ValueError(f"Stale {code}")
        data[code.lower()] = obs.reindex(sessions)
        data[code.lower() + "_prior"] = obs.iloc[previous].to_numpy()
        data[code.lower() + "_prior_date"] = used.strftime("%Y-%m-%d")
    return data


def save(db, prices, market, coverage):
    tmp = db.with_suffix(".tmp")
    with sqlite3.connect(tmp) as conn:
        for name, frame, keys in [
            ("prices", prices, "ticker,date"),
            ("market", market, "date"),
            ("coverage", coverage, "ticker"),
        ]:
            frame.to_sql(name, conn, if_exists="replace", index=False, chunksize=5000)
            conn.execute(f"CREATE UNIQUE INDEX idx_{name} ON {name} ({keys})")
        conn.execute("CREATE INDEX by_date ON prices(date)")
        if conn.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("SQLite integrity check failed")
    conn.close()
    tmp.replace(db)


def build(raw, output, end):
    stamp, symbols = members(raw)
    end = pd.Timestamp(end)
    if end > pd.Timestamp(stamp):
        raise ValueError("Invalid snapshot cutoff")
    calendar = xc.get_calendar("XNYS")
    if not calendar.is_session(end) or calendar.session_close(end) > pd.Timestamp.now(
        tz="UTC"
    ):
        raise ValueError("Select a completed US trading session")
    sessions = calendar.sessions_in_range(
        end - pd.DateOffset(years=5) + pd.Timedelta(days=1), end
    )
    market = rates(raw, sessions)
    for key in INDICES:
        market[key] = market_close(chart(raw, key)[0], sessions, key)
    differences = reconcile(raw, market)
    frames, stats = [], []
    for ticker in symbols:
        bars, events = chart(raw, ticker)
        cleaned, details = clean_prices(bars, sessions, ticker)
        frames.append(add_events(cleaned, events))
        stats.append(details)
    prices = pd.concat(frames)
    coverage = pd.DataFrame(stats)
    for frame in (market, prices):
        frame.index = frame.index.strftime("%Y-%m-%d")
        frame.reset_index(names="date", inplace=True)
    output.mkdir(exist_ok=True, parents=True)
    save(output / "quant.sqlite", prices, market, coverage)
    differences.to_csv(output / "differences.csv", index=False)
    coverage.to_csv(output / "coverage.csv", index=False)
    summary = dict(
        roster_date=stamp,
        first=market.date.min(),
        last=market.date.max(),
        tickers=len(symbols),
        sessions=len(market),
        source_differences=len(differences),
        full_history=int((coverage.rows == len(market)).sum()),
        **coverage[
            ["source_rows", "pre_listing", "duplicates", "invalid", "rows", "gaps"]
        ]
        .sum()
        .to_dict(),
        dividends=int((prices.dividend != 0).sum()),
        splits=int((prices.split_ratio != 0).sum()),
        missing_observations=market.isna().sum().to_dict(),
    )
    report = json.dumps(summary, indent=2)
    (output / "summary.json").write_text(report + "\n")
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--as-of", required=True, help="Last completed session YYYY-MM-DD"
    )
    args = parser.parse_args()
    build(args.raw, args.output, args.as_of)
