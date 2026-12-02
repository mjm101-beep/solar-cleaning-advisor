"""Laptop tests for the cleaning-decision math (run: python3 -m unittest discover tests)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "firmware"))
import solar_decision as sd  # noqa: E402


class TestPercentLoss(unittest.TestCase):
    def test_basic(self):
        self.assertAlmostEqual(sd.percent_loss(1.00, 0.97), 3.0)

    def test_dirty_higher_is_zero(self):
        self.assertEqual(sd.percent_loss(1.0, 1.1), 0.0)

    def test_dark_clean_panel(self):
        self.assertEqual(sd.percent_loss(0.0, 0.0), 0.0)

    def test_match_factor(self):
        # dirty panel naturally makes 2% less; with factor 1/0.98 identical-light readings show 0 loss
        self.assertAlmostEqual(sd.percent_loss(1.0, 0.98, 1 / 0.98), 0.0, places=9)


class TestEvaluate(unittest.TestCase):
    ANNUAL = 600000
    PRICE = 0.1374
    COST = sd.cleaning_cost(25.0, 24, 150.0)  # $750

    def test_cleaning_cost(self):
        self.assertEqual(self.COST, 750.0)

    def test_worked_example_clean(self):
        # 3% loss: 18,000 kWh lost * $0.1374 = $2,473.20 > $750 -> CLEAN
        r = sd.evaluate(1.00, 0.97, 0.5, self.ANNUAL, self.PRICE, self.COST)
        self.assertAlmostEqual(r["loss_percent"], 3.0)
        self.assertAlmostEqual(r["kwh_lost"], 18000.0)
        self.assertAlmostEqual(r["dollars_lost"], 2473.2)
        self.assertEqual(r["decision"], sd.CLEAN)
        self.assertAlmostEqual(r["net_savings"], 1723.2)

    def test_break_even(self):
        r = sd.evaluate(1.0, 0.99, 0.5, self.ANNUAL, self.PRICE, self.COST)
        self.assertAlmostEqual(r["break_even_loss_percent"], 750 / (600000 * 0.1374) * 100)

    def test_small_loss_not_worth_it(self):
        # 0.8% is below the 1% threshold -> do not clean
        r = sd.evaluate(1.0, 0.992, 0.5, self.ANNUAL, self.PRICE, self.COST)
        self.assertEqual(r["decision"], sd.DO_NOT_CLEAN)

    def test_loss_above_threshold_but_cheaper_than_cleaning(self):
        # 1.5% of a small 20,000 kWh field = 300 kWh = $41 < $750
        r = sd.evaluate(1.0, 0.985, 0.5, 20000, self.PRICE, self.COST)
        self.assertEqual(r["decision"], sd.DO_NOT_CLEAN)
        self.assertAlmostEqual(r["dollars_lost"], 41.22)

    def test_too_dark(self):
        r = sd.evaluate(0.0001, 0.0, 0.001, self.ANNUAL, self.PRICE, self.COST)
        self.assertEqual(r["decision"], sd.INSUFFICIENT_LIGHT)

    def test_upside_down_panel(self):
        # demo setup: one panel face-down makes ~0 W -> ~100% loss -> CLEAN
        r = sd.evaluate(0.05, 0.0, 0.3, self.ANNUAL, self.PRICE, self.COST)
        self.assertAlmostEqual(r["loss_percent"], 100.0)
        self.assertEqual(r["decision"], sd.CLEAN)

    def test_report_text(self):
        r = sd.evaluate(1.00, 0.97, 0.5, self.ANNUAL, self.PRICE, self.COST)
        text = sd.format_report(r, 0.5, 0.485, self.PRICE, "EIA", self.ANNUAL, 60)
        self.assertIn("DECISION: CLEAN THE PANELS", text)
        self.assertIn("Money lost per day     : $     6.78", text)   # $2,473.20 / 365
        self.assertIn("Cleaning pays off in   :      111 days", text)

    def test_per_day_and_payback(self):
        # 3% of 600,000 kWh/yr = 49.3 kWh/day = $6.78/day -> $750 pays back in ~111 days
        r = sd.evaluate(1.00, 0.97, 0.5, self.ANNUAL, self.PRICE, self.COST)
        self.assertAlmostEqual(r["kwh_lost_per_day"], 18000 / 365)
        self.assertAlmostEqual(r["dollars_lost_per_day"], 2473.2 / 365)
        self.assertAlmostEqual(r["payback_days"], 750 / (2473.2 / 365))
        self.assertIn("$6.78/day", r["reason"])

    def test_payback_over_a_year_means_do_not_clean(self):
        r = sd.evaluate(1.0, 0.985, 0.5, 20000, self.PRICE, self.COST)
        self.assertGreater(r["payback_days"], 365)
        self.assertEqual(r["decision"], sd.DO_NOT_CLEAN)


if __name__ == "__main__":
    unittest.main()
