#!/usr/bin/env python3
"""Grounded coplanar waveguide (GCPW): impedance of a line, or the width for a target impedance, on a fab stack-up.

    gcpw.py --fab jlcpcb --stackup JLC04161H-7628 [--ref l2|l3] --width 0.3 --gap 0.2
    gcpw.py --fab jlcpcb --stackup JLC04161H-7628 --z0 50 --gap 0.15
    gcpw.py --h 1.507 --er 4.4 --t 0.048 --width 0.45 --gap 0.1064
    gcpw.py --self-check

Lengths in mm. --ref l3: the reference is L3 (L2 cut out under the line, as some radio references do); the
dielectric is the prepreg and the core, er weighted by thickness. Without --width it prints a 50 ohm table
(--z0 sets the target) for common gaps. With --width it prints Z0, e_eff, the guided wavelength at --freq and
the fab-tolerance corners. Exit 1 when the self-check fails.

Model: conformal mapping for coplanar waveguide with a lower ground plane (B. C. Wadell, Transmission Line Design
Handbook, 1991, s3.4; R. N. Simons, Coplanar Waveguide Circuits, Components, and Systems, 2001, s2.4), with the
conductor-thickness correction of K. C. Gupta et al. (Microstrip Lines and Slotlines, 2nd ed., 1996, s7.3): the
strip widens and the gap narrows by delta = (1.25 t / pi) (1 + ln(4 pi w / t)), and the air part of the field grows
with t / gap. Solder mask is ignored (it lowers Z0 by about 1-2 ohm, rule of thumb). The microstrip width
(Hammerstad, Wheeler) is the limit as the gap grows: a GCPW gap much wider than h is a microstrip.

Self-check: ST's MLPF-WB55-01E3 output line (DS12804 Rev 2 Fig. 13: 450 um strip, 106.4 um gaps, on the Fig. 14
stack-up of 1507 um FR-4 and 48 um copper; er 4.4 ASSUMPTION) must come out within 3 ohm of 50.
Corners (ASSUMPTION, typical fab tolerances): width +/-0.03 mm, gap -/+0.03 mm, h -/+10 %, er +/-5 %.
Check the result with the fab's own calculator before ordering (rf-layout §2).
"""

import argparse
import math
import os
import sys

from scipy.optimize import brentq
from scipy.special import ellipk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "pcb-design-rules", "scripts"))
import pcb_rules as R  # noqa: E402

C0_MM_GHZ = 299.792458              # speed of light, mm x GHz
GAPS = (0.1, 0.127, 0.15, 0.175, 0.2, 0.25)
SELF_CHECK = {"width": 0.450, "gap": 0.1064, "h": 1.507, "t": 0.048, "er": 4.4, "z0": 50.0, "limit": 3.0}


def k_ratio(k):
    return ellipk(k * k) / ellipk(1.0 - k * k)


def gcpw(width, gap, h, t, er):
    """Z0 (ohm) and e_eff of a GCPW line."""
    if t > 0.0:
        delta = 1.25 * t / math.pi * (1.0 + math.log(4.0 * math.pi * width / t))
        w_e, s_e = width + delta, gap - delta / 2.0
    else:
        w_e, s_e = width, gap
    k1 = w_e / (w_e + 2.0 * s_e)
    k3 = math.tanh(math.pi * w_e / (4.0 * h)) / math.tanh(math.pi * (w_e + 2.0 * s_e) / (4.0 * h))
    if k3 >= 1.0:
        return float("nan"), float("nan")
    r1, r3 = k_ratio(k1), k_ratio(k3)
    e_eff = (r1 + er * r3) / (r1 + r3)
    if t > 0.0:
        e_eff -= (e_eff - 1.0) * (0.7 * t / gap) / (r1 + r3 + 0.7 * t / gap)
    return 60.0 * math.pi / math.sqrt(e_eff) / (r1 + r3), e_eff


def width_for(z0, gap, h, t, er, low=0.05, high=5.0):
    """The strip width for z0; ValueError when no width from low to high gives it."""
    while high > low and not math.isfinite(gcpw(high, gap, h, t, er)[0]):
        high *= 0.8             # a wide strip on a thin dielectric: k3 rounds to 1 and K(1) is infinite
    return brentq(lambda w: gcpw(w, gap, h, t, er)[0] - z0, low, high)


def microstrip_width(z0, h, er):
    """Hammerstad's synthesis for W / h < 2 (Wadell 1991, s3.5)."""
    a = z0 / 60.0 * math.sqrt((er + 1) / 2) + (er - 1) / (er + 1) * (0.23 + 0.11 / er)
    return h * 8.0 * math.exp(a) / (math.exp(2 * a) - 2.0)


def corners(width, gap, h, t, er):
    low = gcpw(width + 0.03, max(gap - 0.03, 0.01), h * 0.9, t, er * 1.05)[0]
    high = gcpw(max(width - 0.03, 0.01), gap + 0.03, h * 1.1, t, er * 0.95)[0]
    return low, high


def wavelength(e_eff, freq_ghz):
    return C0_MM_GHZ / freq_ghz / math.sqrt(e_eff)


def stack_from_profile(fab, name, ref="l2"):
    """h, t, er and a label from a fab profile's stack-up (pcb-design-rules profiles/<fab>.json)."""
    stackups = R.load_profile(fab).get("stackups", {})
    if name not in stackups:
        sys.exit(f"{fab}: no stack-up '{name}'; available: {', '.join(stackups) or 'none'}")
    s = stackups[name]
    if ref == "l2":
        return s["l1_l2_mm"], s["outer_cu_mm"], s["er_prepreg"], f"{name} L1 over L2"
    if s.get("layers", 2) < 4:
        sys.exit(f"{name}: --ref l3 needs four layers or more")
    h = s["l1_l2_mm"] + s["inner_cu_mm"] + s["core_mm"]
    er = (s["er_prepreg"] * s["l1_l2_mm"] + s["er_core"] * s["core_mm"]) / (s["l1_l2_mm"] + s["core_mm"])
    return h, s["outer_cu_mm"], er, f"{name} L1 over L3 (L2 cut out)"


def self_check():
    c = SELF_CHECK
    z0 = gcpw(c["width"], c["gap"], c["h"], c["t"], c["er"])[0]
    return z0, abs(z0 - c["z0"]) <= c["limit"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fab", help="fab profile, e.g. jlcpcb")
    ap.add_argument("--stackup", help="stack-up name in the profile, e.g. JLC04161H-7628")
    ap.add_argument("--ref", choices=("l2", "l3"), default="l2")
    ap.add_argument("--h", type=float, help="dielectric height to the reference plane, mm")
    ap.add_argument("--er", type=float)
    ap.add_argument("--t", type=float, default=0.035, help="outer copper thickness, mm")
    ap.add_argument("--width", type=float)
    ap.add_argument("--gap", type=float)
    ap.add_argument("--z0", type=float, default=50.0)
    ap.add_argument("--freq", type=float, default=2.45, help="GHz, for the guided wavelength")
    ap.add_argument("--self-check", action="store_true")
    a = ap.parse_args(argv)

    z_ref, ok = self_check()
    print(f"self-check, DS12804 Fig. 13 / 14: {SELF_CHECK['width']} / {SELF_CHECK['gap']} mm -> {z_ref:.1f} ohm "
          f"({'PASS' if ok else 'FAIL'}, limit {SELF_CHECK['limit']} ohm of {SELF_CHECK['z0']:g})")
    if a.self_check:
        return 0 if ok else 1

    if a.stackup:
        h, t, er, label = stack_from_profile(a.fab or "jlcpcb", a.stackup, a.ref)
    elif a.h and a.er:
        h, t, er, label = a.h, a.t, a.er, "given"
    else:
        ap.error("give --stackup (with --fab) or --h and --er")
    print(f"stack-up: {label}: h {h:.4f} mm, t {t} mm, er {er:.3f}")

    if a.width:
        if not a.gap:
            ap.error("--width needs --gap")
        z0, e_eff = gcpw(a.width, a.gap, h, t, er)
        low, high = corners(a.width, a.gap, h, t, er)
        gamma = max(abs(z - a.z0) / (z + a.z0) for z in (low, high))
        print(f"{a.width} / {a.gap} mm: Z0 {z0:.1f} ohm, e_eff {e_eff:.2f}, lambda_g {wavelength(e_eff, a.freq):.1f} mm "
              f"at {a.freq:g} GHz")
        print(f"corners {low:.1f}-{high:.1f} ohm, worst return loss against {a.z0:g} ohm "
              f"{-20 * math.log10(gamma) if gamma > 0 else float('inf'):.1f} dB")
    else:
        gaps = (a.gap,) if a.gap else GAPS
        print(f"{a.z0:g} ohm: {'gap mm':>7} {'width mm':>9} {'e_eff':>6} {'lambda_g mm':>11}")
        for gap in gaps:
            try:
                w = width_for(a.z0, gap, h, t, er)
            except ValueError:
                print(f"{'':>{len(f'{a.z0:g} ohm:')}} {gap:7.3f} {'none':>9}")
                continue
            e_eff = gcpw(w, gap, h, t, er)[1]
            print(f"{'':>{len(f'{a.z0:g} ohm:')}} {gap:7.3f} {w:9.3f} {e_eff:6.2f} {wavelength(e_eff, a.freq):11.1f}")
        print(f"microstrip limit (no coplanar ground): {microstrip_width(a.z0, h, er):.3f} mm")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
