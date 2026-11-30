#!/usr/bin/env python3
"""Self-test for board_id.py. Run: python3 test_board_id.py."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import board_id as B  # noqa: E402


class BoardId(unittest.TestCase):
    def test_e96_series(self):
        self.assertEqual(len(B.E96), 96)
        self.assertEqual(B.E96[:8], [1.0, 1.02, 1.05, 1.07, 1.1, 1.13, 1.15, 1.18])
        self.assertEqual(B.E96[-1], 9.76)

    def test_worst_case_arithmetic(self):
        lo, hi = B.worst(10e3, 10e3, 0.01)
        self.assertAlmostEqual(lo, 0.99 / (1.01 + 0.99))
        self.assertAlmostEqual(hi, 1.01 / (0.99 + 1.01))

    def test_eight_codes_fit_and_decode(self):
        r = B.size(8, bits=12, tue=4, tol=0.01, tcr=100e-6, dt=85)
        self.assertTrue(r["ok"])
        for x in r["rows"]:
            for adc in (x["adc_min"], x["adc_max"]):
                self.assertEqual(int(adc) * 8 // 4096, x["code"], "firmware's decode returns the code")
            self.assertIn(x["r_top"] / 10 ** int(f"{x['r_top']:e}".split("e")[1]), B.E96)

    def test_too_many_codes_fail(self):
        self.assertFalse(B.size(32, bits=12, tue=4, tol=0.05, tcr=200e-6, dt=85)["ok"])
        self.assertEqual(B.main(["--codes", "32", "--tol", "5", "--tcr", "200"]), 1)

    def test_ohms(self):
        self.assertEqual(B.parse_ohms("100k"), 100e3)
        self.assertEqual(B.parse_ohms("4.7k"), 4700.0)
        self.assertEqual(B.parse_ohms("1M"), 1e6)


if __name__ == "__main__":
    unittest.main()
