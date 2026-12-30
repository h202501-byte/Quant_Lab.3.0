"""Evaluate the frozen Quant Lab regression for one completed US session."""

import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from urllib.parse import quote
from urllib.request import Request, urlopen

import exchange_calendars as xc
import numpy as np
import pandas as pd

from clean import NY, chart, market_close, rates, reconcile
from collect import CBOE, CHART, FRED, INDICES
from prepare import FEATURES, feature_panel

VERSION = "v0.1.0"
REPORTS = Path(__file__).resolve().parent / "reports" / VERSION
CAL = xc.get_calendar("XNYS")
CONTEXT_LOCK = Lock()
CONTEXT = {}


@lru_cache(maxsize=1)
def frozen():
    params = json.loads((REPORTS / "parameters.json").read_text())
    metrics = json.loads((REPORTS / "metrics.json").read_text())["test"]
    if params["features"] != FEATURES:
        raise ValueError("Unexpected model feature order")
    for key in ("coef", "mean", "scale"):
        values = np.array(params[key], dtype=float)
        if values.shape != (len(FEATURES),) or not np.isfinite(values).all():
            raise ValueError("Invalid model parameters")
        params[key] = values
    if (params["scale"] <= 0).any():
        raise ValueError("Invalid scaling")
    return params, metrics


def infer(inputs):
    params, _ = frozen()
    x = inputs[FEATURES].to_numpy(dtype=float)
    y = ((x - params["mean"]) / params["scale"]) @ params["coef"] + params["intercept"]
    if not np.isfinite(y).all() or (y <= -1).any():
        raise ValueError("Invalid model output")
    return y


def session_pair(now):
    local = now.tz_convert(NY)
    today = local.tz_localize(None).normalize()
    base = CAL.date_to_session(today, direction="previous")
    if now < CAL.session_close(base):
        base = CAL.previous_session(base)
    # Wait for the later close of the dollar index even on early-close days.
    if local < base.tz_localize(NY) + pd.Timedelta(hours=18):
        return None
    return base, CAL.next_session(base)


def online_context(days):
    jobs = {
        f"{code}.csv": FRED + code
        for code in ("DGS2", "DGS10", "NASDAQ100", "SP500", "VIXCLS")
    }
    jobs["VIX_History.csv"] = CBOE
    for key, ticker in INDICES.items():
        jobs[key + ".json"] = (
            CHART + quote(ticker) + "?range=5y&interval=1d&events=div%2Csplits"
        )
    with TemporaryDirectory() as tmp:
        raw = Path(tmp)

        def download(job):
            name, url = job
            with urlopen(
                Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=4
            ) as response:
                (raw / name).write_bytes(response.read())

        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(download, jobs.items()))
        context = rates(raw, days)
        for key in INDICES:
            context[key] = market_close(chart(raw, key)[0], days, key)
        reconcile(raw, context)
        return context


def context_for(days, db):
    key = (days[-1], db)
    with CONTEXT_LOCK:
        if key in CONTEXT:
            expiry, value = CONTEXT[key]
            if expiry > time.monotonic():
                if value is None:
                    raise ValueError("Waiting for market data")
                return value
        if db.is_file():
            with closing(
                sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
            ) as con:
                data = pd.read_sql(
                    "SELECT * FROM market WHERE date BETWEEN ? AND ? ORDER BY date",
                    con,
                    params=(str(days[0].date()), str(days[-1].date())),
                    index_col="date",
                    parse_dates=["date"],
                )
            if data.index.equals(days):
                CONTEXT.clear()
                CONTEXT[key] = (time.monotonic() + 600, (data, "SQLite"))
                return data, "SQLite"
        CONTEXT.clear()
        try:
            value = online_context(days), "online"
        except Exception:
            CONTEXT[key] = (time.monotonic() + 60, None)
            raise
        CONTEXT[key] = (time.monotonic() + 600, value)
        return value


def forecast(symbol, history, db, now=None):
    if now is None:
        now = pd.Timestamp.now(tz="UTC")
    pair = session_pair(now)
    if pair is None:
        return {"error": "settling"}
    day, target = pair
    days = CAL.sessions_window(day, -21)
    end = str(day.date())
    rows = [(r[0], symbol, r[4], r[5]) for r in history.get("rows", []) if r[0] <= end][
        -21:
    ]
    if not rows or rows[-1][0] != end:
        return {"error": "missing", "as_of": end}
    if "checked" in history and history["checked"] < CAL.session_close(day).timestamp():
        return {"error": "settling"}
    prices = pd.DataFrame(rows, columns=["date", "ticker", "close", "volume"])
    prices.date = pd.to_datetime(prices.date)
    if not pd.DatetimeIndex(prices.date).equals(days):
        return {"error": "incomplete"}
    context, provider = context_for(days, db)
    panel = feature_panel(prices, context)
    if len(panel) != 1 or panel.date.iloc[0] != day:
        raise ValueError("No complete feature row")
    change = float(infer(panel)[0])
    close = float(prices.close.iloc[-1])
    _, metrics = frozen()
    return {
        "symbol": symbol,
        "model": VERSION,
        "as_of": end,
        "target": str(target.date()),
        "close": close,
        "predicted_close": close * (1 + change),
        "predicted_return": change,
        "market_source": provider,
        "price_source": history["source"],
        "cached": bool(history.get("stale")),
        "mae": metrics["ridge"]["mae"],
        "baseline_mae": metrics["unchanged"]["mae"],
        "direction": metrics["ridge"]["direction"],
    }
