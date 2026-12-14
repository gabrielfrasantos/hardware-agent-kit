#!/usr/bin/env python3
"""Self-test for pcb_cost.py. No KiCad or network needed: synthetic KiCad 10 boards."""
import contextlib
import io
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pcb_cost  # noqa: E402

L2 = '(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))'
L4 = '(layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))'


def board(*items, layers=L2, w=50, h=40, setup=""):
    edge = f'(gr_rect (start 0 0) (end {w} {h}) (layer "Edge.Cuts"))' if w else ""
    return (f'(kicad_pcb (version 20260206) (general (thickness 1.6)) {layers} {setup} {edge}\n'
            + "\n".join(items) + ")\n")


def via(x, y, size=0.6, drill=0.3, kind=""):
    return f'(via {kind} (at {x} {y}) (size {size}) (drill {drill}) (layers "F.Cu" "B.Cu") (net "GND"))'


def qfn(ref="U1", x=10, y=10, rot=0, castellated=False):
    prop = "(property pad_prop_castellated)" if castellated else ""
    return (f'(footprint "Q" (layer "F.Cu") (at {x} {y} {rot}) (property "Reference" "{ref}")'
            f'(pad "9" smd rect (at 0 0 {rot}) (size 3 1) (layers "F.Cu" "F.Paste" "F.Mask") (net "GND") {prop})'
            f'(pad "1" thru_hole circle (at 5 0) (size 0.5 0.5) (drill 0.1) (layers "*.Cu") (net "A")))')


def run(text, strict=False):
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / "b.kicad_pcb"
        p.write_text(text)
        rep = pcb_cost.report(p, pcb_cost.load_profile())
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = pcb_cost.main([str(p)] + (["--strict"] if strict else []))
    return {d["driver"]: d for d in rep["drivers"]}, code, out.getvalue()


class Drivers(unittest.TestCase):
    def test_clean_two_layer(self):
        found, code, out = run(board(via(20, 20)), strict=True)
        self.assertEqual(code, 0)
        self.assertEqual({k for k, d in found.items() if d["class"] != "info"}, set())
        self.assertIn("not offered", found["layers"]["detail"])
        self.assertIn("50 x 40 mm", found["panel"]["detail"])
        self.assertIn("[info     ] layers", out)

    def test_via_sizes(self):
        self.assertIn("via_surcharge", run(board(via(20, 20, 0.4, 0.2)))[0])       # 0.20 hole under 0.45 dia
        self.assertNotIn("via_surcharge", run(board(via(20, 20, 0.45, 0.25)))[0])  # 0.25 at 0.45: no surcharge
        found = run(board(via(20, 20, 0.35, 0.15)))[0]                              # 0.15 at any diameter
        self.assertIn("via_surcharge", found)
        self.assertNotIn("small_drill", found)                                      # 0.15 is the standard minimum
        found = run(board(via(20, 20, 0.2, 0.1)))[0]
        self.assertIn("small_drill", found)

    def test_via_in_pad_by_layers(self):
        vip = board(qfn(), via(10.8, 10.2))                             # inside the 3 x 1 pad
        found = run(vip)[0]
        self.assertIn("U1.9", found["via_in_pad"]["detail"])
        self.assertIn("small_drill", found)                             # the 0.1 mm pad hole of U1.1
        self.assertNotIn("via_in_pad", run(board(qfn(), via(10, 11))))  # beside it
        six = '(layers (0 "F.Cu" signal) ' + " ".join(f'({4 + 2 * i} "In{i + 1}.Cu" signal)' for i in range(4)) + \
              ' (2 "B.Cu" signal) (25 "Edge.Cuts" user))'
        self.assertNotIn("via_in_pad", run(board(qfn(), via(10.8, 10.2), layers=six))[0])  # the default process

    def test_rotated_pad(self):
        self.assertIn("via_in_pad", run(board(qfn(rot=90), via(10.2, 10.8)))[0])
        self.assertNotIn("via_in_pad", run(board(qfn(rot=90), via(10.8, 10.2)))[0])

    def test_advanced_heavy_castellated_small(self):
        setup = ('(setup (stackup (layer "F.Cu" (type "copper") (thickness 0.07)) (layer "In1.Cu" (type "copper") '
                 '(thickness 0.0152)) (copper_finish "ENIG")))')
        found, code, _ = run(board(via(20, 20, kind="blind"), qfn(castellated=True), layers=L4, w=8, h=8,
                                   setup=setup), strict=True)
        self.assertEqual(code, 1)
        self.assertIn("blind", found["advanced_vias"]["detail"])
        self.assertIn("0.07", found["heavy_copper"]["detail"])
        self.assertIn("U1", found["castellated"]["detail"])
        self.assertEqual(found["panel"]["class"], "surcharge")         # 8 x 8 mm, castellated minimum 10 x 10
        self.assertIn("available", found["layers"]["detail"])

    def test_no_outline(self):
        self.assertIn("no Edge.Cuts", run(board(w=0))[0]["panel"]["detail"])


if __name__ == "__main__":
    unittest.main()
