#!/usr/bin/env python3
"""Self-test for cleanup.py (pcb_rules.py cleanup). Run: python3 test_cleanup.py (no KiCad needed; needs shapely)."""
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cleanup  # noqa: E402
import pcb_rules  # noqa: E402
from test_copper import board_text, pad_fp, rect, seg, zone  # noqa: E402


def via(x, y, net, layers='"F.Cu" "B.Cu"', locked=False):
    lk = "(locked yes)" if locked else ""
    return (f'\t(via\n\t\t(at {x} {y})\n\t\t(size 0.6)\n\t\t(drill 0.3)\n\t\t(layers {layers})\n\t\t{lk}\n'
            f'\t\t(net "{net}")\n\t\t(uuid "v-{x}-{y}")\n\t)\n')


def lseg(x1, y1, x2, y2, net, layer="F.Cu", w=0.25):
    return f'\t(segment (start {x1} {y1}) (end {x2} {y2}) (width {w}) (layer "{layer}") (locked yes) (net "{net}"))\n'


def pads(*xy, net="A", layers='"F.Cu"'):
    return "".join(pad_fp(f"R{i}{net}", x, y, net, layers=layers) for i, (x, y) in enumerate(xy))


def clean(*items, skip=(), clearance=None):
    pro = None
    with tempfile.TemporaryDirectory() as d:
        if clearance is not None:
            pro = os.path.join(d, "b.kicad_pro")
            with open(pro, "w") as f:
                json.dump({"net_settings": {"classes": [{"name": "Default", "clearance": clearance}]}}, f)
        new, rep = cleanup.run(board_text(*items), pro, skip)
    return pcb_rules.Board(text=new), rep


def ends(b):
    return sorted(((t["x1"], t["y1"], t["x2"], t["y2"]) for t in b.segments))


class Dangling(unittest.TestCase):
    def test_stub_chain_deleted(self):
        b, rep = clean(pads((0, 0), (5, 0)), seg(0, 0, 5, 0, "A"), seg(0, 0, 0, 3, "A"), seg(0, 3, 1, 4, "A"))
        self.assertEqual(ends(b), [(0, 0, 5, 0)])
        self.assertEqual(len(rep["dangling_tracks"]), 2)

    def test_end_in_zone_fill_kept(self):
        b, _ = clean(pads((0, 0)), seg(0, 0, 0, 3, "A"), zone("A", "F.Cu", rect(-1, 2.9, 1, 5)))
        self.assertEqual(len(b.segments), 1)

    def test_end_in_teardrop_only_deleted(self):
        b, _ = clean(pads((0, 0)), seg(0, 0, 0, 3, "A"), zone("A", "F.Cu", rect(-1, 2.9, 1, 5), teardrop=True))
        self.assertEqual(len(b.segments), 0)

    def test_via_on_one_layer_deleted(self):
        b, rep = clean(pads((0, 0), (5, 0)), seg(0, 0, 5, 0, "A"), seg(5, 0, 8, 0, "A"), via(8, 0, "A"))
        self.assertEqual((len(b.vias), ends(b)), (0, [(0, 0, 5, 0)]))
        self.assertEqual(len(rep["dangling_vias"]), 1)

    def test_via_overlapping_a_track_kept(self):
        # the via touches the F.Cu track beside its centreline (KiCad: shapes collide), and goes on down on B.Cu
        b, rep = clean(pads((0, 0), (10, 0)), pad_fp("R9", 5, 5, "A", layers='"B.Cu"'),
                       seg(0, 0, 10, 0, "A"), via(5, 0.3, "A"), seg(5, 0.3, 5, 5, "A", layer="B.Cu"))
        self.assertEqual((len(b.vias), len(b.segments)), (1, 2), rep)

    def test_locked_kept(self):
        b, _ = clean(pads((0, 0)), lseg(0, 0, 0, 3, "A"), via(9, 9, "A", locked=True))
        self.assertEqual((len(b.segments), len(b.vias)), (1, 1))

    def test_duplicate_via_deleted(self):
        b, rep = clean(pad_fp("R1", 0, 0, "A"), pad_fp("R2", 5, 0, "A", layers='"B.Cu"'),
                       seg(0, 0, 3, 0, "A"), via(3, 0, "A"), via(3, 0, "A"), seg(3, 0, 5, 0, "A", layer="B.Cu"))
        self.assertEqual((len(b.vias), len(rep["duplicate_vias"])), (1, 1))


def arc(x1, y1, xm, ym, x2, y2, net, layer="F.Cu", w=0.25):
    return (f'\t(arc (start {x1} {y1}) (mid {xm} {ym}) (end {x2} {y2}) (width {w}) (layer "{layer}") '
            f'(net "{net}"))\n')


class Arcs(unittest.TestCase):
    def test_track_on_an_arc_kept(self):
        # pad, track, quarter arc, track, pad: nothing dangles, and the arc stays in the file
        items = (pads((0, 0), (7, 5)), seg(0, 0, 3, 0, "A"), arc(3, 0, 4.414214, 0.585786, 5, 2, "A"), seg(5, 2, 5, 5, "A"),
                 seg(5, 5, 7, 5, "A"))
        new, rep = cleanup.run(board_text(*items), None)
        self.assertNotIn("dangling_tracks", rep)
        self.assertIn("(arc (start 3 0)", new)
        self.assertEqual(len(pcb_rules.Board(text=new).segments), 3)

    def test_points(self):
        pts = cleanup._arc_points((3, 0), (4.414214, 0.585786), (5, 2))
        self.assertTrue(all(abs(math.dist(p, (3, 2)) - 2) < 1e-5 for p in pts))
        self.assertEqual((pts[0], pts[-1]), ((3, 0), (5, 2)))
        self.assertEqual(len(pts), 10)                  # 90 degrees in 10-degree steps


class Merge(unittest.TestCase):
    def test_collinear_merged(self):
        b, rep = clean(pads((0, 0), (10, 0)), seg(0, 0, 4, 0, "A"), seg(4, 0, 10, 0, "A"))
        self.assertEqual(ends(b), [(0, 0, 10, 0)])
        self.assertEqual(len(rep["merged"]), 1)

    def test_joint_on_a_via_kept(self):
        b, _ = clean(pads((0, 0), (10, 0)), pad_fp("R9", 4, 5, "A", layers='"B.Cu"'),
                     seg(0, 0, 4, 0, "A"), seg(4, 0, 10, 0, "A"), via(4, 0, "A"), seg(4, 0, 4, 5, "A", layer="B.Cu"))
        self.assertEqual(len([t for t in b.segments if t["layer"] == "F.Cu"]), 2)

    def test_other_width_kept(self):
        b, _ = clean(pads((0, 0), (10, 0)), seg(0, 0, 4, 0, "A"), seg(4, 0, 10, 0, "A", w=0.4))
        self.assertEqual(len(b.segments), 2)


class Jogs(unittest.TestCase):
    def test_jog_between_pads_straightened(self):
        b, rep = clean(pads((0, 0), (10, 0.2)), seg(0, 0, 5, 0, "A"), seg(5, 0, 5, 0.2, "A"), seg(5, 0.2, 10, 0.2, "A"))
        self.assertEqual(len(b.segments), 1, rep)
        t = b.segments[0]
        self.assertEqual(t["y1"], t["y2"])
        self.assertEqual(len(rep["jogs_fixed"]), 1)

    def test_corner_slides(self):
        # A run from the pad, a jog, and a run that turns 45 degrees into the second pad
        b, rep = clean(pads((0, 0), (10, 4.2)), seg(0, 0, 4, 0, "A"), seg(4, 0, 4, 0.2, "A"), seg(4, 0.2, 6, 0.2, "A"),
                       seg(6, 0.2, 10, 4.2, "A"))
        self.assertEqual(len(rep.get("jogs_fixed", [])), 1, rep)
        self.assertEqual(len(b.segments), 2)
        for t in b.segments:                          # still 0 or 45 degrees
            dx, dy = abs(t["x2"] - t["x1"]), abs(t["y2"] - t["y1"])
            self.assertTrue(dy < 1e-6 or abs(dx - dy) < 1e-6, t)

    def test_run_on_a_via_not_moved(self):
        b, rep = clean(pad_fp("R1", 0, 0, "A", layers='"B.Cu"'), pads((10, 0.2)), seg(0, 0, 0.5, 0, "A", layer="B.Cu"),
                       via(0.5, 0, "A"), seg(0.5, 0, 5, 0, "A"), seg(5, 0, 5, 0.2, "A"), seg(5, 0.2, 10, 0.2, "A"))
        f = [t for t in b.segments if t["layer"] == "F.Cu"]
        self.assertEqual(len(f), 1, rep)            # the far run moved onto the via's line, into its pad
        self.assertEqual((f[0]["y1"], f[0]["y2"]), (0, 0))

    def test_refused_when_it_closes_on_another_net(self):
        # each run would move 0.2 mm toward a net-B pad: closer than a 0.2 mm clearance, not than 0.1 mm
        items = (pads((0, 0), (10, 0.2)), pads((2, 1.0), net="B"), pads((6, -0.6), (12, -0.6), net="B"),
                 seg(0, 0, 5, 0, "A"), seg(5, 0, 5, 0.2, "A"), seg(5, 0.2, 10, 0.2, "A"), seg(6, -0.6, 12, -0.6, "B"))
        b, rep = clean(*items, clearance=0.2)
        self.assertEqual(len([t for t in b.segments if t["net"] == "A"]), 3, rep)
        self.assertEqual(len(rep["jogs_left"]), 1)
        b, rep = clean(*items, clearance=0.1)        # a smaller class clearance lets it move
        self.assertEqual(len([t for t in b.segments if t["net"] == "A"]), 1, rep)

    def test_skip(self):
        b, rep = clean(pads((0, 0), (10, 0.2)), seg(0, 0, 5, 0, "A"), seg(5, 0, 5, 0.2, "A"), seg(5, 0.2, 10, 0.2, "A"),
                       skip=("jogs",))
        self.assertEqual(len(b.segments), 3)
        self.assertNotIn("jogs_fixed", rep)


class Command(unittest.TestCase):
    def run_cmd(self, board, *args):
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pcb_rules.py")
        return subprocess.run([sys.executable, script, "cleanup", board, *args], capture_output=True, text=True)

    def test_check_then_write(self):
        with tempfile.TemporaryDirectory() as d:
            board = os.path.join(d, "b.kicad_pcb")
            text = board_text(pads((0, 0), (5, 0)), seg(0, 0, 5, 0, "A"), seg(0, 0, 0, 3, "A"))
            with open(board, "w") as f:
                f.write(text)
            r = self.run_cmd(board, "--check")
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("1 dangling tracks deleted", r.stdout)
            with open(board) as f:
                self.assertEqual(f.read(), text)    # --check writes nothing
            self.assertEqual(self.run_cmd(board).returncode, 0)
            self.assertEqual(self.run_cmd(board, "--check").returncode, 0)
            with open(board) as f:
                self.assertEqual(len(pcb_rules.Board(text=f.read()).segments), 1)

    def test_bad_skip(self):
        with tempfile.TemporaryDirectory() as d:
            board = os.path.join(d, "b.kicad_pcb")
            with open(board, "w") as f:
                f.write(board_text())
            r = self.run_cmd(board, "--skip", "pours")
            self.assertEqual(r.returncode, 2, r.stdout)


if __name__ == "__main__":
    unittest.main()
