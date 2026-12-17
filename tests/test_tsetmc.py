import unittest

from tsetmc import (
    _daily_rows,
    _latest_daily_row,
    _normalize_symbol,
    _rows_from_search,
)


class TSETMCParsingTests(unittest.TestCase):
    def test_normalizes_arabic_yah_and_kaf(self):
        self.assertEqual(_normalize_symbol("كيان "), "کیان")

    def test_extracts_search_rows_from_list(self):
        rows = [{"lVal18AFC": "فولاد"}]
        self.assertEqual(_rows_from_search(rows), rows)

    def test_extracts_nested_search_rows(self):
        rows = [{"lVal18AFC": "فولاد"}]
        self.assertEqual(
            _rows_from_search({"instrumentSearch": {"rows": rows}}),
            rows,
        )

    def test_extracts_daily_rows(self):
        rows = [{"dEven": 20261216}, {"dEven": 20261217}]
        self.assertEqual(_daily_rows({"closingPriceDaily": rows}), rows)

    def test_selects_latest_by_date_not_list_position(self):
        older = {"dEven": 20261216, "pClosing": 100}
        newer = {"dEven": 20261217, "pClosing": 110}
        self.assertEqual(_latest_daily_row([newer, older]), newer)

    def test_falls_back_to_last_row_when_dates_missing(self):
        first = {"pClosing": 100}
        last = {"pClosing": 110}
        self.assertEqual(_latest_daily_row([first, last]), last)


if __name__ == "__main__":
    unittest.main()
