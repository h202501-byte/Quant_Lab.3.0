import itertools
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from prepare import FEATURES, TARGET
from train import read_table, scores, select, walk_forward


class TrainingTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(9)
        days = pd.bdate_range("2024-01-01", periods=101)
        frame = pd.DataFrame(rng.normal(size=(100, 12)), columns=FEATURES)
        frame.insert(0, "target_date", days[1:])
        frame.insert(0, "ticker", "ABC")
        frame.insert(0, "date", days[:-1])
        frame[TARGET] = rng.normal(size=100)
        self.train = frame.iloc[:70].copy()
        self.val = frame.iloc[71:].copy()

    def test_train_only_normalization_and_selection(self):
        self.val[FEATURES] += 50
        model, trials = select(self.train, self.val)
        np.testing.assert_allclose(model[0].mean_, self.train[FEATURES].mean())
        self.assertEqual(model[1].alpha, min(trials, key=lambda t: t["rmse"])["alpha"])

    def test_reject_leaking_date(self):
        with tempfile.TemporaryDirectory() as d:
            self.val.to_csv(Path(d) / "validation.csv", index=False)
            with self.assertRaisesRegex(ValueError, "Overlapping"):
                read_table(Path(d), "validation", self.val.date.min())

    def test_direction(self):
        metrics = scores([0, -2, 3], np.array([1, 1, 2]))
        self.assertEqual(metrics["direction"], 0.5)
        self.assertIsNone(scores([0, 1], np.zeros(2))["direction"])

    def test_expanding_windows(self):
        folds = walk_forward(self.train, 1.0)
        self.assertEqual(len(folds), 4)
        for a, b in itertools.pairwise(folds):
            self.assertLess(a["last_target"], b["start"])
            self.assertLess(a["train_rows"], b["train_rows"])
