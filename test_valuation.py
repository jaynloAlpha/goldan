import unittest

import numpy as np
import pandas as pd

import core


class ValuationTest(unittest.TestCase):
    def test_each_reachable_price_interval_retains_its_true_band(self):
        for past in (np.arange(1., 121.), np.repeat([10., 20., 30.], [55, 5, 60]), np.ones(120)):
            ladder = core.price_ladder(pd.Series(past), cpi=4., spot_basis=0.5)
            for value in np.unique(past * 2):
                for price in (np.nextafter(value, -np.inf), value, np.nextafter(value, np.inf)):
                    score = 100 * (len(past) - np.sum(past * 2 <= price)) / len(past)
                    label = next(label for threshold, label, _ in core.BANDS if score > threshold or threshold == 0)
                    hits = [row["action"] for row in ladder
                            if (row["lo"] is None or row["lo"] <= price)
                            and (row["hi"] is None or price < row["hi"])]
                    self.assertEqual(hits, [label])

    def test_missing_historical_month_does_not_turn_into_a_neutral_score(self):
        dates = pd.date_range("2000-01-31", periods=122, freq="ME")
        gold = pd.Series(np.arange(10., 132.), index=dates)
        cpi = pd.Series(150., index=dates)
        cpi.iloc[50] = np.nan
        last = core.valuation_frame(gold, cpi).iloc[-1]
        self.assertTrue(pd.isna(last["value_score"]))
        self.assertGreater(last["momentum_12m_pct"], 0)

    def test_quarter_is_unobservable_until_its_report_and_gaps_are_not_padded(self):
        rows = [
            {"period": f"2020-Q{i}", "available_date": day, "cb_tonnes": i * 10,
             "mine_tonnes": 100., "source": "test"} for i, day in enumerate(
                 ["2020-05-01", "2020-08-01", "2020-11-01", "2021-02-02"], 1)
        ]
        self.assertIsNone(core.official_reference(rows, "2021-02-01"))
        self.assertEqual(core.official_intensity(rows, "2021-02-02"), 25)
        self.assertIsNone(core.official_reference(rows[1:], "2021-02-02"))


if __name__ == "__main__":
    unittest.main()
