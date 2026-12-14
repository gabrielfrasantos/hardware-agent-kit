#!/usr/bin/env python3
"""Self-test for kicad_values.py and spice.py. No KiCad needed; the ngspice case is skipped without ngspice."""
import math
import pathlib
import shutil
import sys
import tempfile
import unittest

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kicad_values as KV  # noqa: E402
import spice  # noqa: E402

SHEET = """(kicad_sch (version 20250114) (generator "test")
  (lib_symbols)
  (symbol (lib_id "Device:R") (at 10 10 0) (unit 1)
    (property "Reference" "R1" (at 0 0 0)) (property "Value" "4k7" (at 0 0 0))
    (instances (project "b" (path "/aaa" (reference "R1") (unit 1)))))
  (symbol (lib_id "Device:C") (at 20 10 0) (unit 1) (dnp yes)
    (property "Reference" "C1" (at 0 0 0)) (property "Value" "2.2u 50V" (at 0 0 0)) (property "MPN" "X" (at 0 0 0))
    (instances (project "b" (path "/aaa" (reference "C1") (unit 1)))))
  (symbol (lib_id "Device:R") (at 30 10 0) (unit 1)
    (property "Reference" "R5" (at 0 0 0)) (property "Value" "15m 1%" (at 0 0 0))
    (instances (project "b" (path "/aaa/s1" (reference "R5") (unit 1)) (path "/aaa/s2" (reference "R6") (unit 1)))))
  (symbol (lib_id "power:GND") (at 40 10 0) (unit 1)
    (property "Reference" "#PWR01" (at 0 0 0)) (property "Value" "GND" (at 0 0 0)))
  (symbol (lib_id "MCU:STM32") (at 50 10 0) (unit 1)
    (property "Reference" "U1" (at 0 0 0)) (property "Value" "STM32WB55" (at 0 0 0)))
)
"""


class Values(unittest.TestCase):
    def test_parse_value(self):
        cases = {"10k": 1e4, "4k7": 4700, "2R2": 2.2, "0R": 0.0, "0": 0.0, "1M": 1e6, "2Meg": 2e6, "15m 1%": 0.015,
                 "2.2u 50V": 2.2e-6, "100nF": 1e-7, "4.7µF": 4.7e-6, "1.2p": 1.2e-12, "10 1%": 10.0, "33": 33.0}
        for text, value in cases.items():
            self.assertTrue(math.isclose(KV.parse_value(text), value, rel_tol=1e-12), text)
        for text in ("STM32WB55", "", "GND", "1.5k7"):
            self.assertIsNone(KV.parse_value(text), text)

    def test_schematic_table_dnp_instances_and_proposed(self):
        d = pathlib.Path(tempfile.mkdtemp())
        (d / "b.kicad_sch").write_text(SHEET, encoding="utf-8")
        table = KV.values(d)
        self.assertEqual(sorted(table), ["C1", "R1", "R5", "R6", "U1"])       # power symbol left out
        self.assertEqual(table["R1"]["value"], 4700)
        self.assertTrue(table["C1"]["dnp"])
        self.assertEqual(table["C1"]["fields"]["MPN"], "X")
        self.assertEqual(table["R6"]["value"], 0.015)                          # second instance of a reused sheet
        design = KV.Design(d, proposed={"R1": 5600})
        self.assertEqual(design.get("R1"), 5600)
        self.assertEqual(design.get("R1", drawn=True), 4700)
        self.assertEqual(design.raw("R5"), "15m 1%")
        with self.assertRaises(ValueError):
            design.get("C1")                                                   # DNP
        with self.assertRaises(ValueError):
            design.get("U1")                                                   # not a number


class Margins(unittest.TestCase):
    f = np.logspace(0, 7, 4001)

    def test_integrator_with_one_pole(self):
        f0, fp = 1e3, 3e3                                  # T = f0 / (j f) / (1 + j f / fp)
        loop = f0 / (1j * self.f) / (1 + 1j * self.f / fp)
        m = spice.margins(self.f, loop)
        # |T| = 1: (f0 / fc)^2 = 1 + (fc / fp)^2 -> fc^2 = fp^2 (sqrt(1 + 4 f0^2 / fp^2) - 1) / 2 (derived)
        fc = math.sqrt(fp ** 2 * (math.sqrt(1 + 4 * f0 ** 2 / fp ** 2) - 1) / 2)
        self.assertAlmostEqual(m["crossover_hz"] / fc, 1.0, places=3)
        self.assertAlmostEqual(m["phase_margin_deg"], 90 - math.degrees(math.atan(fc / fp)), places=1)
        self.assertIsNone(m["gain_margin_db"])             # the phase never reaches -180 deg

    def test_three_equal_poles(self):
        k, f1 = 4.0, 1e3                                   # -180 deg at f1 sqrt(3), where |T| = k / 8 (derived)
        loop = k / (1 + 1j * self.f / f1) ** 3
        m = spice.margins(self.f, loop)
        self.assertAlmostEqual(m["phase_crossover_hz"] / (f1 * math.sqrt(3)), 1.0, places=3)
        self.assertAlmostEqual(m["gain_margin_db"], 20 * math.log10(8 / k), places=2)


class Wrdata(unittest.TestCase):
    def test_real_and_complex_columns(self):
        text = " time v(a) v(b)\n 0 1 2\n 1e-3 3 4\n"
        out = spice.read_wrdata(text)
        self.assertEqual(list(out["v(b)"]), [2.0, 4.0])
        ac = spice.read_wrdata(" frequency v(a) v(a) v(b) v(b)\n 10 1 0.5 2 -1\n", complex_vectors=True)
        self.assertEqual(ac["v(a)"][0], 1 + 0.5j)
        self.assertEqual(ac["v(b)"][0], 2 - 1j)

    def test_include(self):
        self.assertEqual(spice.include("m", "a.lib"), '.include "m/a.lib"\n')

    @unittest.skipUnless(shutil.which("ngspice"), "ngspice not installed")
    def test_divider_operating_point(self):
        work = tempfile.mkdtemp()
        net = "V1 in 0 DC 10\nR1 in out 4.7k\nR2 out 0 4.7k\n"
        out = spice.run("divider", net, ["v(out)"], "op", work=work)
        self.assertAlmostEqual(float(out["v(out)"][0]), 5.0, places=6)

    @unittest.skipUnless(shutil.which("ngspice"), "ngspice not installed")
    def test_rc_low_pass_ac(self):
        work = tempfile.mkdtemp()                          # 1k, 159.155n: corner 1000 Hz (derived, 1 / (2 pi R C))
        net = "V1 in 0 DC 0 AC 1\nR1 in out 1k\nC1 out 0 159.155n\n"
        out = spice.run("rc", net, ["v(out)"], "ac dec 20 10 100k", work=work)
        i = int(np.argmin(abs(out["x"] - 1000)))
        self.assertAlmostEqual(abs(out["v(out)"][i]), 1 / math.sqrt(2), places=3)
        self.assertAlmostEqual(math.degrees(np.angle(out["v(out)"][i])), -45, places=1)


class NgspiceFailures(unittest.TestCase):
    """A fake ngspice writes part of the output and then fails in one of the ways the real one does."""

    def run_fake(self, code, log):
        import os
        from unittest import mock
        work = tempfile.mkdtemp()

        def fake(cmd, cwd, **kw):
            data = next(l.split()[1] for l in (pathlib.Path(cwd) / "circuit.cir").read_text().splitlines()
                        if l.startswith("wrdata"))
            pathlib.Path(data).write_text("time v(out)\n0 0\n1e-9 0.5\n")
            (pathlib.Path(cwd) / "run.log").write_text(log)
            return mock.Mock(returncode=code, stderr="")

        with mock.patch.object(spice.subprocess, "run", fake):
            return spice.run("t", "R1 out 0 1k\n", ["v(out)"], "tran 1n 10n", work=os.path.join(work, "w"))

    def test_clean_run_returns_data(self):
        out = self.run_fake(0, "Circuit: * t\nNo. of Data Rows : 2\n")
        self.assertEqual(len(out["v(out)"]), 2)

    def test_aborted_analysis_with_exit_0_raises(self):
        with self.assertRaisesRegex(RuntimeError, "aborted"):
            self.run_fake(0, "doAnalyses: TRAN:  Timestep too small; time = 1e-09\nrun simulation(s) aborted\n")

    def test_error_line_raises(self):
        with self.assertRaisesRegex(RuntimeError, "Error"):
            self.run_fake(0, "Error: no such vector v(out2)\n")

    def test_nonzero_exit_raises_even_with_data(self):
        with self.assertRaisesRegex(RuntimeError, "exit 1"):
            self.run_fake(1, "Circuit: * t\n")


if __name__ == "__main__":
    unittest.main()
