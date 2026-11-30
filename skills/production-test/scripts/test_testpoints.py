#!/usr/bin/env python3
"""Self-test for testpoints.py. Run: python3 test_testpoints.py (no KiCad needed)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testpoints as T  # noqa: E402

HEAD = ('(kicad_pcb\n\t(version 20260206)\n\t(generator "pcbnew")\n\t(layers\n\t\t(0 "F.Cu" signal)\n'
        '\t\t(2 "B.Cu" signal)\n\t\t(25 "Edge.Cuts" user)\n\t)\n'
        '\t(gr_rect (start 0 0) (end 60 40) (layer "Edge.Cuts"))\n')


def tp(ref, x, y, net, side="B", d=1.0):
    return (f'\t(footprint "TestPoint:TestPoint_Pad_D{d}mm"\n\t\t(layer "{side}.Cu")\n\t\t(at {x} {y})\n'
            f'\t\t(property "Reference" "{ref}")\n\t\t(pad "1" smd circle (at 0 0) (size {d} {d}) '
            f'(layers "{side}.Cu" "{side}.Mask") (net "{net}"))\n\t)\n')


def part(ref, x, y, n1, n2, lib="Resistor_SMD:R_0603", kind="smd", size=0.8):
    return (f'\t(footprint "{lib}"\n\t\t(layer "F.Cu")\n\t\t(at {x} {y})\n\t\t(property "Reference" "{ref}")\n'
            f'\t\t(pad "1" {kind} rect (at -0.8 0) (size {size} {size}) (layers "F.Cu") (net "{n1}"))\n'
            f'\t\t(pad "2" {kind} rect (at 0.8 0) (size {size} {size}) (layers "F.Cu") (net "{n2}"))\n'
            '\t\t(fp_line (start -1.5 -0.8) (end 1.5 0.8) (stroke (width 0.05) (type solid)) (layer "F.CrtYd"))\n\t)\n')


class TestPoints(unittest.TestCase):
    def board(self, *items):
        path = os.path.join(tempfile.mkdtemp(), "b.kicad_pcb")
        with open(path, "w") as f:
            f.write(HEAD + "".join(items) + ")\n")
        return path

    def test_bed_of_nails_coverage_size_spacing_clearance(self):
        parts = [part("R1", 20, 20, "SIG", "+3V3"), part("R2", 30, 20, "SIG", "GND"), part("R3", 40, 20, "+3V3", "GND")]
        tps = [tp("TP1", 10, 10, "SIG"), tp("TP2", 15, 10, "+3V3"), tp("TP3", 20, 10, "+3V3")]
        tps += [tp(f"TP{10 + i}", 10 + 4 * i, 30, "GND") for i in range(10)]
        r = T.check(self.board(*parts, *tps), "bed-of-nails")
        self.assertEqual(r["errors"], [], r["errors"])
        r = T.check(self.board(*parts, *tps[1:]), "bed-of-nails")
        self.assertTrue(any("SIG has 0" in e for e in r["errors"]), r["errors"])
        r = T.check(self.board(*parts, *tps[:1], *tps[2:]), "bed-of-nails")
        self.assertTrue(any("+3V3 has 1" in e and "needs 2" in e for e in r["errors"]), "a power net needs two")
        small = self.board(*parts, tp("TP1", 10, 10, "SIG", d=0.7), *tps[1:])
        self.assertTrue(any(e.startswith("size: TP1") for e in T.check(small, "bed-of-nails")["errors"]))
        close = self.board(*parts, tp("TP1", 10, 10, "SIG"), tp("TP2", 11, 10, "+3V3"), *tps[2:])
        self.assertTrue(any(e.startswith("spacing") for e in T.check(close, "bed-of-nails")["errors"]))
        edge = self.board(*parts, tp("TP1", 1.5, 10, "SIG"), *tps[1:])
        self.assertTrue(any("board edge" in e for e in T.check(edge, "bed-of-nails")["errors"]))
        top = self.board(*parts, tp("TP1", 10, 10, "SIG", side="F"), *tps[1:])
        self.assertTrue(any("SIG has 0 test point(s) on side B" in e for e in T.check(top, "bed-of-nails")["errors"]))

    def test_flying_probe_uses_component_pads(self):
        b = self.board(part("R1", 20, 20, "SIG", "+3V3"), part("R2", 30, 20, "SIG", "+3V3"))
        r = T.check(b, "flying-probe")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["warnings"], "power and ground want targets on both sides")
        tiny = self.board(part("U1", 20, 20, "RF", "GND", size=0.2), part("U2", 30, 20, "RF", "GND", size=0.2))
        self.assertTrue(any("RF has no probe target" in e for e in T.check(tiny, "flying-probe")["errors"]))

    def test_programming_needs_debug_access_and_supply_test_points(self):
        land = part("J1", 20, 30, "SWDIO", "SWCLK", lib="Connector:Tag-Connect_TC2030-IDC-NL_2x03_P1.27mm_Vertical",
                    kind="connect")
        mcu = part("U1", 20, 20, "SWDIO", "SWCLK")
        b = self.board(land, mcu, part("R1", 40, 20, "+3V3", "GND"), part("R2", 45, 20, "+3V3", "GND"),
                       tp("TP1", 10, 10, "+3V3"), tp("TP2", 15, 10, "GND"))
        r = T.check(b, "programming")
        self.assertEqual(r["errors"], [])
        self.assertIn("J1", r["notes"][0])
        no_land = self.board(mcu, part("U2", 30, 20, "SWDIO", "SWCLK"), part("R1", 40, 20, "+3V3", "GND"),
                             part("R2", 45, 20, "+3V3", "GND"), tp("TP1", 10, 10, "+3V3"))
        errs = T.check(no_land, "programming")["errors"]
        self.assertTrue(any("debug net SWDIO" in e for e in errs) and any("supply net GND" in e for e in errs), errs)

    def test_cli_exit_status(self):
        b = self.board(part("R1", 20, 20, "SIG", "X"), part("R2", 30, 20, "SIG", "X"))
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(T.main(["check", b, "--fixture", "bed-of-nails"]), 1)
            self.assertEqual(T.main(["check", b, "--fixture", "flying-probe"]), 0)


if __name__ == "__main__":
    unittest.main()
