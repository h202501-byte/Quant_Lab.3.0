"""Quant Lab's local read-only quote and OHLC viewer."""

import argparse
import json
import logging
import math
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from forecast import forecast

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
DB = ROOT / "data/clean/quant.sqlite"
NY = ZoneInfo("America/New_York")
SYMBOLS = json.loads((WEB / "symbols.json").read_text(encoding="utf-8"))
TYPES = {
    ".js": "text/javascript",
    ".css": "text/css",
    ".html": "text/html",
    ".svg": "image/svg+xml",
    ".json": "application/json",
}
ASSETS = {
    "/" + p.relative_to(WEB).as_posix(): p
    for p in WEB.rglob("*")
    if p.is_file() and (p.suffix in TYPES or p.name in ("NOTICE", "LICENSE"))
}
ASSETS["/"] = WEB / "index.html"
LOCKS = {(s, k): Lock() for s in SYMBOLS for k in ["bars", "quote"]}
CACHE = {}


def fetch(url):
    request = Request(
        url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    )
    with urlopen(request, timeout=6) as f:
        return json.load(f)


def number(value):
    n = float(str(value).replace("$", "").replace(",", "").replace("%", ""))
    if not math.isfinite(n):
        raise ValueError("Invalid number")
    return n


def trade_time(label):
    """Return UTC seconds for an ET trade, or None for an unknown format."""
    value = label.removeprefix("Closed at ").removesuffix(" ET").strip()
    for pattern in ("%b %d, %Y %I:%M %p", "%b %d, %Y %I:%M:%S %p"):
        try:
            return int(datetime.strptime(value, pattern).replace(tzinfo=NY).timestamp())
        except ValueError:
            continue
    return None


def quote(s):
    data = fetch(f"https://api.nasdaq.com/api/quote/{s}/info?assetclass=stocks")["data"]
    if data["symbol"] != s:
        raise ValueError("Symbol mismatch")
    p = data["primaryData"]
    price = number(p["lastSalePrice"])
    if price <= 0 or not p["lastTradeTimestamp"]:
        raise ValueError("Invalid trade")
    return {
        "price": price,
        "time": p["lastTradeTimestamp"],
        "traded": trade_time(p["lastTradeTimestamp"]),
        "change": number(p["netChange"]),
        "percent": number(p["percentageChange"]),
        "real": p.get("isRealTime") is True,
        "session": data["marketStatus"],
        "source": "Nasdaq",
        "checked": int(time.time()),
    }


def bars(s):
    data = fetch(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{s}?range=5y&interval=1d&events=div%2Csplits"
    )["chart"]["result"][0]
    if data["meta"]["symbol"] != s:
        raise ValueError("Symbol mismatch")
    q = data["indicators"]["quote"][0]
    rows = {}
    for i, t in enumerate(data["timestamp"]):
        day = datetime.fromtimestamp(t, NY).date().isoformat()
        if s == "FER" and day < "2024-05-09":
            continue
        values = [q[k][i] for k in ("open", "high", "low", "close", "volume")]
        if any(x is None or not math.isfinite(x) or x <= 0 for x in values):
            continue
        o, h, l, c, v = values
        if h >= max(o, c) and l <= min(o, c):
            rows[day] = [day, o, h, l, c, v]
    if len(rows) < 2:
        raise ValueError("Missing history")
    return {
        "rows": [rows[k] for k in sorted(rows)],
        "source": "Yahoo Finance",
        "checked": int(time.time()),
    }


def snapshot(s):
    if not DB.is_file():
        raise ValueError("No local history")
    with closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(
            "SELECT date,open,high,low,close,volume FROM prices WHERE ticker=? ORDER BY date",
            (s,),
        ).fetchall()
    if len(rows) < 2:
        raise ValueError("No local symbol")
    return {"rows": rows, "source": "SQLite", "stale": True}


def lookup(s, kind):
    key = s, kind
    with LOCKS[key]:
        expiry, old = CACHE.get(key, (0, None))
        if time.monotonic() < expiry:
            return old
        try:
            result = (quote if kind == "quote" else bars)(s)
            ttl = 10 if kind == "quote" else 90
        except (OSError, KeyError, TypeError, ValueError, IndexError) as exc:
            logging.getLogger(__name__).warning("%s %s: %s", s, kind, exc)
            ttl = 10
            if old and "error" not in old:
                result = {**old, "stale": True}
            elif kind == "bars":
                try:
                    result = snapshot(s)
                except (sqlite3.Error, ValueError):
                    result = {"error": "history unavailable"}
            else:
                result = {"error": "quote unavailable"}
        CACHE[key] = time.monotonic() + ttl, result
        return result


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ASSETS:
            f = ASSETS[path]
            return self.send(200, f.read_bytes(), TYPES.get(f.suffix, "text/plain"))
        route = re.fullmatch(r"/api/(bars|quote|mini|forecast)/([A-Z.-]+)", path)
        if not route or route[2] not in SYMBOLS:
            return self.send(404, b"Not found", "text/plain")
        kind, s = route.groups()
        if kind == "forecast":
            try:
                result = forecast(s, lookup(s, "bars"), DB)
            except Exception:
                logging.getLogger(__name__).exception("Forecast unavailable for %s", s)
                result = {"error": "unavailable"}
        else:
            result = lookup(s, "bars" if kind == "mini" else kind)
        if kind == "mini" and "rows" in result:
            result = {**result, "rows": result["rows"][-22:]}
        self.send(
            503 if "error" in result else 200,
            json.dumps(result, allow_nan=False).encode(),
            "application/json",
        )

    def send(self, status, body, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header(
            "Cache-Control", "no-store" if mime == "application/json" else "no-cache"
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'",
        )
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args()
    with ThreadingHTTPServer((args.host, args.port), Handler) as httpd:
        print(f"http://{args.host}:{args.port}", flush=True)
        httpd.serve_forever()
