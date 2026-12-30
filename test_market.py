import unittest
from datetime import UTC, datetime
from unittest.mock import patch

import market


class MarketTests(unittest.TestCase):
    def setUp(self):
        market.CACHE.clear()
        self.addCleanup(market.CACHE.clear)

    def test_trade_clock(self):
        for month, hour in [("Jan", 15), ("Jun", 14)]:
            ts = market.trade_time(f"{month} 12, 2026 10:14 AM ET")
            self.assertEqual(datetime.fromtimestamp(ts, UTC).hour, hour)
        self.assertIsNone(market.trade_time("unknown"))

    @patch("market.fetch")
    def test_quote(self, fetch):
        fetch.return_value = {
            "data": {
                "symbol": "AAPL",
                "marketStatus": "Market Open",
                "primaryData": {
                    "lastSalePrice": "$1,034.01",
                    "lastTradeTimestamp": "Sep 21, 2026 11:20 AM ET",
                    "netChange": "-2.14",
                    "percentageChange": "-0.21%",
                    "isRealTime": True,
                },
            }
        }
        quote = market.lookup("AAPL", "quote")
        self.assertEqual(quote["price"], 1034.01)
        self.assertEqual(quote["percent"], -0.21)
        self.assertTrue(quote["real"])
        market.lookup("AAPL", "quote")
        self.assertEqual(fetch.call_count, 1)
        with self.assertRaises(ValueError):
            market.quote("NVDA")

    @patch("market.fetch", side_effect=TimeoutError)
    def test_stale(self, fetch):
        market.CACHE["AAPL", "quote"] = (0, {"price": 123})
        self.assertTrue(market.lookup("AAPL", "quote")["stale"])
        with patch("market.snapshot", return_value={"stale": True, "source": "SQLite"}):
            self.assertEqual(market.lookup("AAPL", "bars")["source"], "SQLite")
        self.assertIn("error", market.lookup("GOOG", "quote"))

    def test_private_files(self):
        self.assertNotIn("/market.py", market.ASSETS)
        self.assertNotIn("/data/clean/quant.sqlite", market.ASSETS)
        self.assertTrue(
            all(path.is_relative_to(market.WEB) for path in market.ASSETS.values())
        )
