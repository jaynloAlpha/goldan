"""Regression checks for the walk-forward cutoffs and apples-to-apples forecasts."""
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pandas as pd

import backtest
import broad_dollar
import gld_shares


def sample_panel(months=150):
    rng = np.random.default_rng(240)
    dates = pd.date_range("2000-01-31", periods=months, freq="ME")
    market = pd.DataFrame({
        "gold": np.exp(np.cumsum(rng.normal(0.001, 0.03, months))),
        "tradable_gold": np.exp(np.cumsum(rng.normal(0.002, 0.04, months))),
        "cash_index": np.exp(np.arange(months) * 0.002),
        "value_score": rng.uniform(0, 100, months),
        "momentum_12m_pct": rng.normal(0, 1, months),
        "tips": rng.normal(1, 0.5, months),
        "official_pct": rng.normal(12, 4, months),
    }, index=dates)
    return market


class WalkForwardTest(unittest.TestCase):
    def test_gld_uses_first_filing_and_waits_until_day_after_filing(self):
        base = {"form": "10-Q", "accn": "0000000000-24-000000"}
        def fact(end, filed, val):
            return {**base, "end": end, "filed": filed, "val": val}
        data = {"cik": 1222333, "facts": {"us-gaap": {"SharesOutstanding": {"units": {
            "shares": [fact("2024-03-31", "2024-05-02", 100), fact("2024-06-30", "2024-08-01", 110),
                       fact("2024-06-30", "2024-08-25", 115), fact("2024-12-31", "2025-02-01", 120)]
        }}}}}
        filings = gld_shares.first_filings(data)
        self.assertIsNone(gld_shares.reference(filings, date(2024, 8, 1)))
        ref = gld_shares.reference(filings, date(2024, 8, 2))
        self.assertAlmostEqual(ref["pct"], 10)
        self.assertEqual(ref["filed"], "2024-08-01")
        self.assertIsNone(gld_shares.reference(filings, date(2025, 2, 2)))

    def test_dollar_archive_publication_holiday_and_rebase(self):
        # The archive directory can predate the revised page's printed release date.
        def page(publication):
            return (f"<div>Release Date: {publication}</div><table>"
                    "<tr><th>COUNTRY</th><th>CURRENCY</th><th>Jun. 20</th><th>Jun. 21</th></tr>"
                    "<tr><th>1) BROAD</th><td>JAN06=100</td><td>101.4163</td><td>ND</td></tr>"
                    "<tr><th>4) BROAD - goods only</th><td>JAN97=100</td><td>133</td><td>132</td></tr></table>")
        with patch.object(broad_dollar, "cached", side_effect=[page("July 1, 2019"), page("June 24, 2019")]):
            row = broad_dollar.month_row(date(2019, 6, 30), ["20190628", "20190624"])
        self.assertEqual(row["broad_dollar_observed"], date(2019, 6, 20))
        self.assertEqual(row["broad_dollar_published"], date(2019, 6, 24))
        self.assertEqual(row["broad_dollar"], "100.00000000")

    def test_offline_csv_loader_uses_only_released_reports(self):
        market = sample_panel(130).drop(columns=["value_score", "momentum_12m_pct", "official_pct"])
        market["cpi"] = np.linspace(100, 150, len(market))
        market.index.name = "date"
        official = pd.DataFrame([{
            "period": "2008", "available_date": "2009-02-20", "cb_tonnes": -60,
            "mine_tonnes": 2400, "source": "test",
        }])
        with TemporaryDirectory() as directory:
            path = Path(directory)
            market.to_csv(path / "market.csv")
            official.to_csv(path / "official.csv", index=False)
            loaded = backtest.load_inputs(path / "market.csv", path / "official.csv")
        self.assertTrue(pd.isna(loaded.at[pd.Timestamp("2009-01-31"), "official_pct"]))
        self.assertEqual(loaded.at[pd.Timestamp("2009-02-28"), "official_pct"], -2.5)
        self.assertEqual(loaded["value_score"].first_valid_index(), market.index[120])

    def test_execution_and_cash_relative_to_tradable_instrument(self):
        market = sample_panel()
        label = backtest.targets(market, 6)
        etf = market["tradable_gold"]
        cash = market["cash_index"]
        expected = ((etf.iloc[7] / etf.iloc[1]) / (cash.iloc[7] / cash.iloc[1]) - 1) * 100
        self.assertAlmostEqual(label["target"].iloc[0], expected)
        self.assertEqual(label["matures"].iloc[0], market.index[7])
        market.loc[market.index[1], "tradable_gold"] = np.nan
        self.assertTrue(pd.isna(backtest.targets(market, 6)["target"].iloc[0]))

    def test_unmatured_returns_and_future_rows_cannot_change_forecast(self):
        market = sample_panel()
        panel = market.join(backtest.targets(market, 12))
        out = backtest.walk_forward(panel, backtest.MODELS, 24)
        date = out.index[9]
        # Include same-month maturities: those are intentionally excluded from training.
        panel.loc[panel["matures"] >= date, "target"] += 500
        panel.loc[panel.index > date, ["value_score", "tips", "official_pct"]] = 500
        changed = backtest.walk_forward(panel, backtest.MODELS, 24)
        for name in ["mean", *backtest.MODELS]:
            self.assertAlmostEqual(out.at[date, name], changed.at[date, name])

    def test_comparisons_use_common_valid_periods(self):
        market = sample_panel()
        market.iloc[:50, market.columns.get_loc("official_pct")] = np.nan
        panel = market.join(backtest.targets(market, 6))
        out = backtest.compare(panel, tuple(backtest.MODELS), 6, 20)
        pair = backtest.compare(panel, ("baseline", "tips"), 6, 20)
        # First 20 eligible train decisions are months 50..69. Month 69 matures at
        # 76. The first decision that can use all 20 training outcomes is month 77.
        self.assertEqual(out["start"], str(market.index[77].date()))
        self.assertLess(out["n"], pair["n"])
        self.assertEqual(set(out["models"]), {"mean", *backtest.MODELS})
        self.assertEqual(out["models"]["baseline"]["delta_rmse_pp"], 0)
        self.assertIn(0, out["models"]["baseline"]["delta_rmse_95pct_pp"])

    def test_short_or_rank_deficient_history_is_reported(self):
        market = sample_panel()
        market["tips"] = market["momentum_12m_pct"]
        panel = market.join(backtest.targets(market, 6))
        out = backtest.compare(panel, tuple(backtest.MODELS), 6, 20)
        self.assertEqual(out["status"], "insufficient_data")
        self.assertEqual(out["n"], 0)
        self.assertGreater(out["eligible_months_with_outcomes"], 0)

    def test_dollar_comparison_and_paired_differences(self):
        market = sample_panel(180)
        market["broad_dollar"] = np.random.default_rng(81).uniform(88, 130, len(market))
        market.loc[market.index[:60], "broad_dollar"] = np.nan
        # Missing official history must not shrink the dollar/TIPS comparison.
        market["official_pct"] = np.nan
        for horizon in (6, 12):
            panel = market.join(backtest.targets(market, horizon))
            result = backtest.compare(panel, tuple(backtest.DOLLAR_MODELS), horizon, 60)
            equal_dates = backtest.walk_forward(panel, backtest.DOLLAR_MODELS, 60)
            self.assertEqual(result["n"], len(equal_dates))
            self.assertEqual(result["start"], str(market.index[60 + 60 + horizon + 1].date()))
            models = result["models"]
            self.assertEqual(set(models), {"baseline", "tips", "dollar", "dollar_tips", "mean"})
            for key, single in (("dollar_given_tips", "tips"), ("tips_given_dollar", "dollar")):
                pair = result["contrasts"][key]
                for metric in ("rmse_pp", "mae_pp", "ic"):
                    self.assertAlmostEqual(pair[f"delta_{metric}"], models["dollar_tips"][metric] - models[single][metric])
                if horizon == 6:
                    blocks = backtest.bootstrap_blocks(equal_dates.index, horizon)
                    errors = equal_dates[["dollar_tips", single]].sub(equal_dates["target"], axis=0).to_numpy()
                    paired_rmse = np.sqrt((errors[blocks] ** 2).mean(axis=1))
                    band = np.quantile(paired_rmse[:, 0] - paired_rmse[:, 1], [0.025, 0.975])
                    np.testing.assert_allclose(pair["delta_rmse_95pct_pp"], band)
                else:
                    self.assertIsNone(pair["delta_rmse_95pct_pp"])

    def test_legacy_bridge_preserves_history_and_does_not_fill_missing_modern_months(self):
        prev = pd.Series([124., 126.1640], index=pd.to_datetime(["2018-12-31", "2019-01-31"]))
        modern = pd.Series([np.nan, 112.1594, np.nan, 113.5],
                           index=pd.date_range("2019-01-31", periods=4, freq="ME"))
        joined = backtest.linked_dollar(prev, modern)
        np.testing.assert_array_equal(joined.loc[prev.index], prev)
        self.assertAlmostEqual(joined.loc["2019-02-28"], 126.1640)
        self.assertTrue(pd.isna(joined.loc["2019-03-31"]))
        with self.assertRaises(ValueError):
            backtest.linked_dollar(prev, modern.fillna(110.))

    def test_dollar_vintages_are_available_and_not_forward_filled(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "dollar.csv"
            columns = "date,broad_dollar,broad_dollar_observed,broad_dollar_published\n"
            path.write_text(columns + "2019-02-28,103.4,2019-02-22,2019-02-25\n", encoding="utf-8")
            values = backtest.load_dollar(path).reindex(pd.date_range("2019-01-31", periods=3, freq="ME"))
            self.assertEqual(values.dropna().tolist(), [103.4])
            self.assertEqual(values.isna().tolist(), [True, False, True])
            for observed, published in (("2019-02-28", "2019-03-04"), ("2019-03-01", "2019-02-28"),
                                        ("2019-02-22", "")):
                path.write_text(columns + f"2019-02-28,103.4,{observed},{published}\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "观测日"):
                    backtest.load_dollar(path)


if __name__ == "__main__":
    unittest.main()
