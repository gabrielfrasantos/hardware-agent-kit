"""Tests for peec.py, coil.py and gcpw.py: known answers, no KiCad needed (kicad-cli, when present, parses the footprint)."""

import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "pcb-design-rules", "scripts"))
import coil  # noqa: E402
import gcpw  # noqa: E402
import pcb_rules as R  # noqa: E402
import peec  # noqa: E402

FREQUENCY = 13.56e6
OMEGA = 2 * math.pi * FREQUENCY
T = coil.COPPER_T


def ring(net, name, radius, z, width, sides, port=True):
    """A ring as a polygon of the circle's area, centred on (50, 50) mm; closed on itself when it has no port."""
    step = 2 * math.pi / sides
    out = radius * math.sqrt(step / math.sin(step))
    points = [(50 + out * math.cos(k * step), 50 + out * math.sin(k * step)) for k in range(sides + 1)]
    nodes = [net.node((name, k)) for k in range(sides)] + [net.node((name, sides if port else 0))]
    net.track(points, z, width, T, nodes)
    if port:
        net.port(nodes[0], nodes[-1])


class Peec(unittest.TestCase):
    """The solver against closed-form answers (limits: 1 %, 3 % for the finite plane against an endless one)."""

    def test_coaxial_rings(self):
        net = peec.Network()
        ring(net, "a", 12.9, 0.0, 0.05, 96)
        ring(net, "b", 12.1, -1.551, 0.05, 96)
        z = net.solve(FREQUENCY)
        self.assertAlmostEqual(z[0, 1].imag / OMEGA / coil.ring_mutual(12.9e-3, 12.1e-3, 1.551e-3), 1.0, delta=0.01)
        self.assertAlmostEqual(z[0, 0].imag / OMEGA / coil.ring_self(12.9, 0.05), 1.0, delta=0.01)

    def test_shorted_ring(self):
        inner, outer = 10.5, 14.0
        net = peec.Network()
        ring(net, "inner", inner, 0.0, 0.4, 96)
        ring(net, "outer", outer, 0.0, 0.4, 96, port=False)
        value = net.solve(FREQUENCY)[0, 0].imag / OMEGA
        l1, l2 = coil.ring_self(inner, 0.4), coil.ring_self(outer, 0.4)
        m = coil.ring_mutual(inner * 1e-3, outer * 1e-3, 0.0)
        r2 = 2 * math.pi * outer * 1e-3 / (peec.SIGMA_CU * 0.4e-3 * T * 1e-3)
        reference = (1j * OMEGA * l1 + (OMEGA * m) ** 2 / (r2 + 1j * OMEGA * l2)).imag / OMEGA
        self.assertAlmostEqual(value / reference, 1.0, delta=0.01)
        net = peec.Network()                       # the same with the outer ring cut and loaded by its own port
        ring(net, "inner", inner, 0.0, 0.4, 96)
        ring(net, "outer", outer, 0.0, 0.4, 96)
        z = net.solve(FREQUENCY)
        self.assertAlmostEqual(value / ((z[0, 0] - z[0, 1] * z[1, 0] / z[1, 1]).imag / OMEGA), 1.0, delta=0.01)

    def test_ring_over_plane(self):
        net = peec.Network()
        ring(net, "ring", 6.0, 0.0, 0.4, 64)
        alone = net.solve(FREQUENCY)[0, 0].imag / OMEGA
        net = peec.Network()
        ring(net, "ring", 6.0, 0.0, 0.4, 64)
        half, lift = 24, 4.0
        mask = np.zeros((50 + half + 1, 50 + half + 1), dtype=bool)
        mask[50 - half:, 50 - half:] = True
        net.sheet(mask, 1.0, -lift, T, "plane")
        change = net.solve(FREQUENCY)[0, 0].imag / OMEGA - alone
        self.assertAlmostEqual(change / -coil.ring_mutual(6e-3, 6e-3, 2 * lift * 1e-3), 1.0, delta=0.03)

    def test_rectangle(self):
        side_a, side_b, width = 31.0, 30.0, 0.6
        net = peec.Network()
        nodes = [net.node(("rectangle", k)) for k in range(5)]
        net.track([(0.0, 0.0), (side_a, 0.0), (side_a, side_b), (0.0, side_b), (0.0, 0.0)], 0.0, width, T, nodes)
        net.port(nodes[0], nodes[-1])
        value = net.solve(FREQUENCY)[0, 0].imag / OMEGA
        self.assertAlmostEqual(value / coil.rectangle_self(side_a, side_b, width), 1.0, delta=0.01)


class Coil(unittest.TestCase):

    def test_elliptic(self):
        # Abramowitz and Stegun, Table 17.1: K(0.5) = 1.85407 46773, E(0.5) = 1.35064 38810
        self.assertAlmostEqual(coil.elliptic(0.0)[0], math.pi / 2, places=12)
        k, e = coil.elliptic(0.5)
        self.assertAlmostEqual(k, 1.8540746773, places=9)
        self.assertAlmostEqual(e, 1.3506438810, places=9)

    def test_round_methods_agree(self):
        rings = coil.round_rings(26.6, 4, 0.4, 0.4)
        sheet = coil.round_current_sheet(26.6, 4, 0.4, 0.4)
        self.assertLess(abs(rings / sheet - 1), 0.05)
        two = coil.round_rings(26.6, 4, 0.4, 0.4, layers=2, distance=1.55)
        self.assertGreater(two, 2 * rings)          # the layers' fields add
        self.assertLess(two, 4 * rings)             # and are not fully coupled

    def test_rect_methods_agree(self):
        green = coil.rect_greenhouse(4, 31, 30, 0.6, 0.4)
        self.assertLess(abs(green / coil.rect_wheeler(4, 31, 30, 0.6, 0.4) - 1), 0.05)
        self.assertGreater(coil.rect_greenhouse(4, 31, 30, 0.6, 0.4, layers=2, distance=1.55), 2 * green)

    def test_one_turn_greenhouse_vs_rosa(self):
        segments = [((0, 0), (31, 0), 0.0), ((31, 0), (31, 30), 0.0), ((31, 30), (0, 30), 0.0), ((0, 30), (0, 0), 0.0)]
        self.assertAlmostEqual(coil.greenhouse(segments, 0.6) / coil.rectangle_self(31, 30, 0.6), 1.0, delta=0.02)

    def test_resonance(self):
        self.assertAlmostEqual(coil.f0(2.3e-6, coil.c_for(2.3e-6, FREQUENCY)), FREQUENCY, delta=1.0)
        self.assertAlmostEqual(coil.farads("48.5p"), 48.5e-12)

    def test_spiral_is_regular(self):
        segments = coil.rect_spiral(3, 20, 10, 0.5, 0.5)
        for (a, b), (c, _) in zip(segments, segments[1:]):
            self.assertEqual(b, c)
            self.assertTrue(a[0] == b[0] or a[1] == b[1])

    def test_footprint(self):
        text = coil.round_footprint("Coil_Test", 26.6, 4, 0.4, 0.4)
        node = R.parse_sexpr(text)
        self.assertEqual(len(R.children(node, "fp_arc")), 16)
        pads = R.children(node, "pad")
        self.assertEqual([p[1] for p in pads], ["1", "2", "2"])
        self.assertEqual(R.child(node, "net_tie_pad_groups")[1], "1,2")
        self.assertEqual(coil.gap_problems(26.6, 4, 0.4, 0.4), [])
        self.assertTrue(coil.gap_problems(26.6, 4, 0.4, 0.1))

    @unittest.skipUnless(shutil.which("kicad-cli"), "kicad-cli not installed")
    def test_footprint_loads_in_kicad(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "in.pretty")
            os.mkdir(src)
            with open(os.path.join(src, "Coil_Test.kicad_mod"), "w", encoding="utf-8") as f:
                f.write(coil.round_footprint("Coil_Test", 26.6, 4, 0.4, 0.4))
            out = os.path.join(tmp, "out.pretty")
            subprocess.run(["kicad-cli", "fp", "upgrade", src, "-o", out], check=True, capture_output=True)
            with open(os.path.join(out, "Coil_Test.kicad_mod"), encoding="utf-8") as f:
                node = R.parse_sexpr(f.read())
        self.assertEqual(len(R.children(node, "fp_arc")), 16)
        self.assertEqual(len(R.children(node, "pad")), 3)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "Coil_Cli.kicad_mod")
            argv = ["round", "--outer", "26.6", "--turns", "4", "--track", "0.4", "--gap", "0.4", "--layers", "2",
                    "--distance", "1.55", "--footprint", path]
            self.assertEqual(coil.main(argv), 0)
            self.assertTrue(os.path.exists(path))
            self.assertEqual(coil.main(argv[:-2] + ["--gap", "0.1", "--footprint", path + "2"]), 1)
            self.assertFalse(os.path.exists(path + "2"))


class Gcpw(unittest.TestCase):

    def test_self_check(self):
        z0, ok = gcpw.self_check()
        self.assertTrue(ok, z0)

    def test_width_round_trip(self):
        h, t, er, _ = gcpw.stack_from_profile("jlcpcb", "JLC04161H-7628")
        w = gcpw.width_for(50.0, 0.2, h, t, er)
        self.assertAlmostEqual(gcpw.gcpw(w, 0.2, h, t, er)[0], 50.0, places=6)
        low, high = gcpw.corners(w, 0.2, h, t, er)
        self.assertLess(low, 50.0)
        self.assertGreater(high, 50.0)

    def test_wider_gap_wider_strip(self):
        widths = [gcpw.width_for(50.0, gap, 1.6, 0.035, 4.5) for gap in gcpw.GAPS]
        self.assertEqual(widths, sorted(widths))
        self.assertLess(widths[-1], gcpw.microstrip_width(50.0, 1.6, 4.5))

    def test_l3_reference(self):
        h2, _, er2, _ = gcpw.stack_from_profile("jlcpcb", "JLC04161H-7628", "l2")
        h3, _, er3, _ = gcpw.stack_from_profile("jlcpcb", "JLC04161H-7628", "l3")
        self.assertAlmostEqual(h3, 0.2104 + 0.0152 + 1.065)
        self.assertTrue(4.4 < er3 < 4.6)
        self.assertGreater(gcpw.gcpw(0.3, 0.2, h3, 0.035, er3)[0], gcpw.gcpw(0.3, 0.2, h2, 0.035, er2)[0])

    def test_cli(self):
        self.assertEqual(gcpw.main(["--fab", "jlcpcb", "--stackup", "JLC04161H-7628", "--width", "0.3", "--gap", "0.2"]),
                         0)
        self.assertEqual(gcpw.main(["--h", "1.6", "--er", "4.5"]), 0)


if __name__ == "__main__":
    unittest.main()
