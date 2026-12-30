"""Download one reproducible input snapshot. Existing files in the snapshot are reused."""

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

UNIVERSE = "https://api.nasdaq.com/api/quote/list-type/nasdaq100"
CHART = "https://query1.finance.yahoo.com/v8/finance/chart/"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="
CBOE = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
INDICES = {"ndx": "^NDX", "sp500": "^GSPC", "vix": "^VIX", "dxy": "DX-Y.NYB"}


def members(raw):
    data = json.loads((raw / "universe.json").read_bytes())["data"]
    rows = data["data"]["rows"]
    symbols = [row["symbol"] for row in rows]
    if (
        len(set(symbols)) != int(data["totalrecords"])
        or len(symbols) != len(set(symbols))
        or not 100 <= len(symbols) <= 110
        or not all(re.fullmatch(r"[A-Z][A-Z.-]{0,9}", s) for s in symbols)
    ):
        raise ValueError("Invalid Nasdaq-100 roster")
    return data["date"], sorted(symbols)


def fetch(path, url):
    if path.exists():
        return
    for attempt in range(4):
        try:
            with urlopen(
                Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=35
            ) as stream:
                body = stream.read()
            if path.suffix == ".json":
                doc = json.loads(body)
                if "chart" in doc:
                    if not doc["chart"]["result"][0]["timestamp"]:
                        raise ValueError("Empty Yahoo response")
                else:
                    if not doc["data"]["data"]["rows"]:
                        raise ValueError("Empty Nasdaq response")
            elif path.name == "VIX_History.csv":
                if not body.startswith(b"DATE,OPEN,HIGH,LOW,CLOSE"):
                    raise ValueError("Unexpected Cboe header")
            elif not body.startswith(f"observation_date,{path.stem}".encode()):
                raise ValueError("Unexpected FRED header")
            tmp = path.with_suffix(".part")
            tmp.write_bytes(body)
            tmp.replace(path)
            return
        except Exception as exc:
            if attempt == 3:
                raise RuntimeError(f"{path.name}: {exc}") from exc
            time.sleep(2**attempt)


def collect(raw):
    raw.mkdir(parents=True, exist_ok=True)
    fetch(raw / "universe.json", UNIVERSE)
    date, symbols = members(raw)
    print(date, len(symbols), flush=True)
    jobs = [
        (raw / f"{key}.csv", FRED + key)
        for key in ("DGS2", "DGS10", "NASDAQ100", "SP500", "VIXCLS")
    ]
    jobs.append((raw / "VIX_History.csv", CBOE))
    for key, ticker in [*INDICES.items(), *((s, s) for s in symbols)]:
        url = CHART + quote(ticker) + "?range=5y&interval=1d&events=div%2Csplits"
        jobs.append((raw / f"{key}.json", url))
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = [pool.submit(fetch, *args) for args in jobs]
        errors = [str(t.exception()) for t in tasks if t.exception()]
    if errors:
        raise SystemExit("\n".join(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    collect(parser.parse_args().raw)
