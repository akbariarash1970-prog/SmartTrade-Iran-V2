import unittest

from tsetmc import _market_item, _money_flow, _share_count, _number


class AnalyticsTests(unittest.TestCase):
    def test_money_flow_converts_rial_to_toman(self):
        self.assertEqual(
            _money_flow({"buy_I_Value": 250000, "sell_I_Value": 100000}),
            15000,
        )

    def test_money_flow_is_unknown_when_values_missing(self):
        self.assertIsNone(_money_flow({"buy_I_Volume": 100, "sell_I_Volume": 10}))

    def test_share_count_reads_total_shares(self):
        self.assertEqual(_share_count({"zTitad": 123456}), 123456)

    def test_share_count_reads_nested_instrument_info(self):
        self.assertEqual(
            _share_count({"instrument": {"totalShares": 789}}),
            789,
        )

    def test_number_ignores_invalid_values(self):
        self.assertEqual(_number({"a": "x", "b": "12.5"}, "a", "b"), 12.5)

    def test_market_watch_flat_row(self):
        row = {
            "insCode": "123",
            "lVal18AFC": "فولاد",
            "flow": 1,
            "pClosing": 980,
            "priceYesterday": 1000,
        }
        parsed = _market_item(row)
        self.assertEqual(parsed["symbol"], "فولاد")
        self.assertEqual(parsed["flow"], 1)
        self.assertAlmostEqual(parsed["change_pct"], -2.0)


if __name__ == "__main__":
    unittest.main()
