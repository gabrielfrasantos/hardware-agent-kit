#!/usr/bin/env python3
"""Self-test for the board outline (pcb_rules.outline_rings / board_polygon, read through boardgeo): holes, notches
drawn with arcs and cut-outs inside footprints. Run: python3 test_outline.py (no KiCad needed)."""
import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boardgeo as G  # noqa: E402
import dfa  # noqa: E402
import placement_metrics as M  # noqa: E402

R = G.R
HEAD = '(kicad_pcb\n\t(version 20260206)\n\t(layers\n\t\t(0 "F.Cu" signal)\n\t\t(2 "B.Cu" signal)\n\t)\n'
RECT = '\t(gr_rect (start 0 0) (end 40 30) (layer "Edge.Cuts"))\n'


def part(ref, x, y, net="A"):
    """A one-pad part: the pad sits on the footprint's origin."""
    return (f'\t(footprint "R:R1"\n\t\t(layer "F.Cu")\n\t\t(at {x} {y})\n\t\t(property "Reference" "{ref}")\n'
            f'\t\t(pad "1" smd rect (at 0 0) (size 0.5 0.5) (layers "F.Cu") (net "{net}"))\n\t)\n')


def board(*items):
    path = os.path.join(tempfile.mkdtemp(), "b.kicad_pcb")
    with open(path, "w") as f:
        f.write(HEAD + "".join(items) + ")\n")
    return path


def off(path):
    return M.measure(G.Board(path))["detail"]["parts_off_board"]


class Arcs(unittest.TestCase):
    def test_chords_stay_within_tolerance(self):
        pts = R.arc_points((5, 0), (5 * math.cos(math.pi / 4), 5 * math.sin(math.pi / 4)), (0, 5))
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            self.assertLess(5 - math.hypot((x1 + x2) / 2, (y1 + y2) / 2), R.ARC_TOL + 1e-9)
        self.assertGreater(len(pts), 9, "a 5 mm, 90-degree arc needs more than 8 chords for 1 um")

    def test_mid_point_picks_the_direction(self):
        pts = R.arc_points((5, 0), (-5, 0), (0, 5))          # the long way round, through (-5, 0)
        self.assertTrue(any(x < -4.9 for x, _ in pts))


class Rings(unittest.TestCase):
    def test_lines_in_any_order_and_direction_close(self):
        lines = [((0, 0), (40, 0)), ((40, 30), (0, 30)), ((40, 0), (40, 30)), ((0, 0), (0, 30))]
        path = board(*(f'\t(gr_line (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (layer "Edge.Cuts"))\n'
                       for a, b in lines))
        rings, left = R.outline_rings(R.parse_sexpr(open(path).read()))
        self.assertEqual((len(rings), left), (1, 0))
        self.assertAlmostEqual(R.board_polygon(rings).area, 1200)

    def test_open_outline_is_counted(self):
        path = board('\t(gr_line (start 0 0) (end 40 0) (layer "Edge.Cuts"))\n')
        b = G.Board(path)
        self.assertEqual(b.outline_open, 1)


class OffBoard(unittest.TestCase):
    def test_pad_in_a_mounting_hole(self):
        # Before: a second loop made the outline fall back to its bounding box, so a pad in the hole was "on" it.
        path = board(RECT, '\t(gr_circle (center 20 15) (end 23 15) (layer "Edge.Cuts"))\n',
                     part("R1", 20, 15), part("R2", 5, 5))
        b = G.Board(path)
        self.assertEqual(off(path), ["R1"])
        self.assertEqual(len(b.outline), 4)
        self.assertAlmostEqual(b.shape.area, 1200 - math.pi * 9, delta=0.02)

    def test_pad_in_an_arc_notch(self):
        # A half-round notch, radius 5, in the top edge. (17, 3.5) is in the notch but outside the chord through
        # the arc's mid point, which is all the old 3-point arc saw.
        edges = ('\t(gr_line (start 0 0) (end 15 0) (layer "Edge.Cuts"))\n'
                 '\t(gr_arc (start 15 0) (mid 20 5) (end 25 0) (layer "Edge.Cuts"))\n'
                 '\t(gr_line (start 25 0) (end 40 0) (layer "Edge.Cuts"))\n'
                 '\t(gr_line (start 40 0) (end 40 30) (layer "Edge.Cuts"))\n'
                 '\t(gr_line (start 40 30) (end 0 30) (layer "Edge.Cuts"))\n'
                 '\t(gr_line (start 0 30) (end 0 0) (layer "Edge.Cuts"))\n')
        path = board(edges, part("R1", 17, 3.5), part("R2", 20, 8))
        self.assertEqual(off(path), ["R1"])

    def test_cut_out_drawn_in_a_rotated_footprint(self):
        # A slot drawn on Edge.Cuts inside a footprint at 90 degrees: local x +-1, y +-3 -> board x 7..13, y 19..21.
        slot = ('\t(footprint "Slot"\n\t\t(layer "F.Cu")\n\t\t(at 10 20 90)\n\t\t(property "Reference" "H1")\n'
                '\t\t(fp_rect (start -1 -3) (end 1 3) (layer "Edge.Cuts"))\n\t)\n')
        path = board(RECT, slot, part("R1", 12, 20), part("R2", 10, 22.5))
        self.assertEqual(off(path), ["R1"])

    def test_hole_edge_counts_for_edge_keepout(self):
        path = board(RECT, '\t(gr_circle (center 20 15) (end 23 15) (layer "Edge.Cuts"))\n')
        shape = G.Board(path).shape
        cap = dict(ref="C1", lib="Capacitor_SMD:C_0603_1608Metric", cls="0603", side="F", x=20, y=18.6,
                   pads=[dict(x=20, y=18.6, w=0.5, h=0.5, rot=0, num="1", net="A", kind="smd")])
        self.assertEqual([r for r, _ in dfa.edge_keepout([cap], shape, 1.0)], ["C1"])


if __name__ == "__main__":
    unittest.main()
