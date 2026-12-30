import unittest

import numpy as np
import pandas as pd

from prepare import FEATURES, TARGET, make_tables


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.days = pd.bdate_range("2023-01-02", periods=100, name="date")
        t = np.arange(100)
        self.market = pd.DataFrame(
            {
                "ndx": 1000 + t,
                "sp500": 3000 + t,
                "vix": 20,
                "dxy": 102,
                "dgs2_prior": 3,
                "dgs10_prior": 4,
                "dgs2_prior_date": self.days - pd.Timedelta(days=1),
                "dgs10_prior_date": self.days - pd.Timedelta(days=1),
            },
            index=self.days,
        )
        self.bars = pd.concat(
            [
                pd.DataFrame(
                    {
                        "date": self.days,
                        "ticker": name,
                        "close": 100 + t * k,
                        "volume": 10 + t,
                    }
                ).iloc[start:]
                for name, k, start in [("AAA", 1, 0), ("BBB", 5, 10)]
            ],
            ignore_index=True,
        )

    def test_window_and_target(self):
        tables, stats = make_tables(
            self.bars.sample(frac=1, random_state=42), self.market
        )
        train = tables["train"]
        first = train.iloc[0]
        self.assertEqual(first.date, self.days[20])
        self.assertEqual(train[train.ticker == "BBB"].date.min(), self.days[30])
        self.assertAlmostEqual(first.return_20d, 0.2)
        self.assertAlmostEqual(first.volume_ratio, 30 / 20.5)
        self.assertAlmostEqual(first.ma20_ratio, 120 / 110.5 - 1)
        self.assertAlmostEqual(
            first.volatility_20d, np.std(1 / np.arange(100, 120), ddof=1)
        )
        self.assertAlmostEqual(first[TARGET], 121 / 120 - 1)
        self.assertEqual(stats["warmup_rows"], 40)

    def test_split_isolation(self):
        tables, stats = make_tables(self.bars, self.market)
        self.assertEqual(stats["boundary_rows"], 4)
        self.assertLess(
            tables["train"].target_date.max(), tables["validation"].date.min()
        )
        self.assertLess(
            tables["validation"].target_date.max(), tables["test"].date.min()
        )
        self.assertNotIn(TARGET, tables["latest"])
        self.assertEqual(len(tables["latest"]), 2)

    def test_future_edits_do_not_change_features(self):
        original, _ = make_tables(self.bars, self.market)
        self.bars.loc[self.bars.date >= self.days[31], "close"] *= 2
        self.market.loc[self.days[31] :, "vix"] = 55
        changed, _ = make_tables(self.bars, self.market)
        keep = original["train"].date <= self.days[30]
        pd.testing.assert_frame_equal(
            original["train"].loc[keep, FEATURES], changed["train"].loc[keep, FEATURES]
        )
        self.assertFalse(
            original["train"]
            .loc[keep, TARGET]
            .equals(changed["train"].loc[keep, TARGET])
        )

    def test_gap_rejected(self):
        with self.assertRaisesRegex(ValueError, "Gap"):
            make_tables(self.bars.drop(index=42), self.market)

    def test_same_day_rate_rejected(self):
        self.market["dgs2_prior_date"] = self.days
        with self.assertRaisesRegex(ValueError, "Rate date"):
            make_tables(self.bars, self.market)
