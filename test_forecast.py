import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

import forecast as f


class ForecastTests(unittest.TestCase):
    def test_calendar(self):
        # Friday before Memorial Day, early close after Thanksgiving, and DST.
        for ts, base, target in [
            ("2026-05-25 16:00Z", "2026-05-22", "2026-05-26"),
            ("2026-05-26 15:00Z", "2026-05-22", "2026-05-26"),
            ("2026-11-27 23:00Z", "2026-11-27", "2026-11-30"),
            ("2026-12-31 23:05Z", "2026-12-31", "2027-01-04"),
        ]:
            self.assertEqual(
                f.session_pair(pd.Timestamp(ts)),
                (pd.Timestamp(base), pd.Timestamp(target)),
            )
        self.assertIsNone(f.session_pair(pd.Timestamp("2026-11-27 18:10Z")))
        self.assertIsNone(f.session_pair(pd.Timestamp("2026-05-26 20:20Z")))

    def test_value_and_date_alignment(self):
        now = pd.Timestamp("2026-12-30 16:00Z")
        days = f.CAL.sessions_window("2026-12-29", -21)
        ctx = pd.DataFrame(
            {
                "ndx": 1000,
                "sp500": 1500,
                "vix": 18,
                "dxy": 103,
                "dgs2_prior": 3.5,
                "dgs10_prior": 4.3,
                "dgs2_prior_date": days - pd.Timedelta(days=1),
                "dgs10_prior_date": days - pd.Timedelta(days=1),
            },
            index=days.rename(None),
        )
        rows = [[str(d.date()), 100, 100, 100, 100, 50] for d in days]
        rows.append(["2026-12-30", 900, 900, 900, 900, 500])
        source = {"rows": rows, "source": "fixture"}
        with patch("forecast.context_for", return_value=(ctx, "online")):
            result = f.forecast("ABC", source, Path("unused"), now)
        self.assertEqual(result["close"], 100)
        self.assertEqual(result["target"], "2026-12-30")
        self.assertAlmostEqual(
            result["predicted_close"], 100 * (1 + result["predicted_return"])
        )
        self.assertEqual(
            f.forecast("ABC", {"rows": rows[:-2]}, None, now)["error"], "missing"
        )
        self.assertEqual(
            f.forecast("ABC", {"rows": rows[1:]}, None, now)["error"], "incomplete"
        )

    def test_frozen_model(self):
        params, _ = f.frozen()
        matrix = pd.DataFrame(
            [params["mean"], params["mean"] + params["scale"]], columns=f.FEATURES
        )
        expected = [params["intercept"], params["intercept"] + sum(params["coef"])]
        np.testing.assert_allclose(f.infer(matrix[matrix.columns[::-1]]), expected)

    def test_parity_with_trusted_snapshot(self):
        import hashlib
        import json

        model = f.REPORTS.parents[1] / "artifacts" / f.VERSION / "model.joblib"
        if not model.exists():
            self.skipTest("Original binary not installed")
        import joblib

        self.assertEqual(
            hashlib.sha256(model.read_bytes()).hexdigest(),
            json.loads((f.REPORTS / "metadata.json").read_text())["model_sha256"],
        )
        params, _ = f.frozen()
        matrix = pd.DataFrame(
            params["mean"] + np.eye(len(f.FEATURES)) * params["scale"],
            columns=f.FEATURES,
        )
        np.testing.assert_allclose(
            f.infer(matrix), joblib.load(model).predict(matrix), atol=1e-14
        )
