"""Verify saved output independently of the in-memory cleaning steps."""

import json
import sqlite3
import sys
from pathlib import Path


def verify(folder):
    summary = json.loads((folder / "summary.json").read_text())
    db = sqlite3.connect(
        (folder / "quant.sqlite").resolve().as_uri() + "?mode=ro", uri=True
    )
    checks = [
        ("PRAGMA integrity_check", "ok"),
        ("SELECT count(*) FROM prices", summary["rows"]),
        ("SELECT count(DISTINCT ticker) FROM prices", summary["tickers"]),
        ("SELECT count(*) FROM market", summary["sessions"]),
        ("SELECT count(*) FROM prices JOIN market USING(date)", summary["rows"]),
        (
            "SELECT count(*) FROM (SELECT ticker,date FROM prices GROUP BY ticker,date HAVING count(*)>1)",
            0,
        ),
        (
            """SELECT count(*) FROM prices WHERE coalesce(min(open,low,close,adj_close,volume),0)<=0
         OR high IS NULL OR high<max(open,close) OR low>min(open,close)
         OR dividend IS NULL OR split_ratio IS NULL""",
            0,
        ),
        (
            """SELECT count(*) FROM market WHERE dgs2_prior_date>=date OR dgs10_prior_date>=date
          OR dgs2_prior_date IS NULL OR dgs10_prior_date IS NULL OR dgs2_prior IS NULL OR dgs10_prior IS NULL
          OR coalesce(min(ndx,sp500,vix,dxy),0)<=0""",
            0,
        ),
        (
            """SELECT count(*) FROM coverage c JOIN market m ON m.date BETWEEN c.first AND c.last
        LEFT JOIN prices p ON p.date=m.date AND p.ticker=c.ticker WHERE p.date IS NULL""",
            0,
        ),
    ]
    for sql, expected in checks:
        actual = db.execute(sql).fetchone()[0]
        if actual != expected:
            raise ValueError(f"{sql}: expected {expected}, got {actual}")
    db.close()
    print(f"Passed {len(checks)} SQLite checks")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
