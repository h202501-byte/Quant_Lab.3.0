import tempfile
import unittest
from pathlib import Path

import pandas as pd

from clean import add_events, clean_prices, market_close, rates


class CleaningTests(unittest.TestCase):
    def setUp(self):
        self.days = pd.DatetimeIndex(["2024-01-05", "2024-01-08", "2024-01-09"])
        self.bars = pd.DataFrame(
            {
                "open": 10,
                "high": 12,
                "low": 9,
                "close": 11,
                "adj_close": 10.9,
                "volume": 20,
            },
            index=self.days,
        )

    def test_exact_duplicates_and_invalid_ohlc(self):
        self.bars.loc[self.days[1], "high"] = 8
        out, stats = clean_prices(
            pd.concat([self.bars, self.bars.head(1)]), self.days, "TEST"
        )
        self.assertEqual(
            (stats["duplicates"], stats["invalid"], stats["gaps"]), (1, 1, 1)
        )
        self.assertEqual(len(out), 2)

    def test_conflicting_prices_fail(self):
        with self.assertRaises(ValueError):
            clean_prices(
                pd.concat([self.bars, self.bars.assign(close=10)]), self.days, "TEST"
            )

    def test_partial_last_bar_fails(self):
        self.bars.iloc[-1] = float("nan")
        with self.assertRaises(ValueError):
            clean_prices(self.bars, self.days, "TEST")

    def test_dollar_index_live_tick_excluded(self):
        self.bars.loc[pd.Timestamp("2024-01-09 22:00"), "close"] = 99
        self.assertEqual(market_close(self.bars, self.days, "dxy").iloc[-1], 11)

    def test_rate_uses_only_earlier_observations(self):
        with tempfile.TemporaryDirectory() as folder:
            for code in ("DGS2", "DGS10"):
                (Path(folder) / f"{code}.csv").write_text(
                    f"observation_date,{code}\n2024-01-04,1\n2024-01-05,2\n2024-01-08,\n2024-01-09,3\n"
                )
            result = rates(Path(folder), self.days)
            self.assertEqual(result.dgs2_prior.tolist(), [1, 2, 2])
            self.assertTrue(pd.isna(result.dgs10.iloc[1]))

    def test_split_recorded_without_double_adjustment(self):
        events = {
            "splits": {
                "a": {
                    "date": int(pd.Timestamp("2024-01-08 14:30Z").timestamp()),
                    "numerator": 4,
                    "denominator": 1,
                }
            }
        }
        out = add_events(self.bars, events)
        self.assertEqual(out.split_ratio.tolist(), [0, 4, 0])
        self.assertEqual(out.close.tolist(), [11] * 3)
