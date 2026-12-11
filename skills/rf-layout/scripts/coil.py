#!/usr/bin/env python3
"""Printed coil (NFC 13.56 MHz, wireless charging): inductance by two methods, resonance, a round-coil footprint.

    coil.py round --outer 26.6 --turns 4 --track 0.4 --gap 0.4 [--layers 2 --distance 1.55] [--c 48.5p]
                  [--f 13.56e6] [--footprint Coil_Round.kicad_mod]
    coil.py rect --width 31 --height 30 --turns 4 --track 0.6 --gap 0.4 [--layers 2 --distance 1.55] [--c 48.5p]

Lengths in mm. --distance: centre to centre of the two copper layers. --c: the whole tuning capacitance across the
coil (the tag's internal C plus external and pad capacitance). Without --c it prints the C that tunes to --f.
Exit 1 when the two methods differ by more than --check (default 5 %): then neither number is trusted.

Round coil: each turn spirals in as two half circles, one about the centre and one about a point PITCH / 2 beside
it (arcs only, no splines for the fab). A second layer spirals out the same way round, so the fields add.
  - Rings: every turn a ring of its mean radius. L = sum of mu0 a (ln(8 a / R) - 2), R = 0.2235 (w + t) the
    rectangle's geometric mean distance, plus twice each pair's mutual inductance, mu0 sqrt(a b) ((2 / k - k) K - 2 E / k),
    k^2 = 4 a b / ((a + b)^2 + d^2) (Maxwell; F. W. Grover, Inductance Calculations, 1946, ch. 11 and 16).
  - Check, one layer: the current-sheet formula for a circular spiral (S. S. Mohan et al., IEEE JSSC 34(10), 1999,
    Table II: c1 1.00, c2 2.46, c3 0.00, c4 0.20).
Rectangular coil (a regular spiral of the outline):
  - Greenhouse (IEEE Trans. PHP-10(2), 1974): segment self-inductances, 0.002 l [ln(2 l / (w + t)) + 0.50049 +
    (w + t) / (3 l)] uH (l in cm), plus the mutual inductance of every parallel pair (Neumann, parallel filaments).
  - Check, one layer: the modified Wheeler formula (Mohan 1999, Table I, square: K1 2.34, K2 2.75) on the square of
    equal area. Valid for near-square outlines.
Resonance: f0 = 1 / (2 pi sqrt(L C)).

The footprint (round, two layers) is a net tie (pads 1 and 2, net_tie_pad_groups) of arcs on F.Cu and B.Cu: pad 1
(SMD) at the F.Cu spiral's outer end, pad 2 a plated hole where the B.Cu spiral's outer end comes up, and a plated
hole that joins the two inner ends. Excluded from the BOM and position files. Check it in KiCad's DRC.
"""

import argparse
import math
import sys

MU0 = 4e-7 * math.pi
GMD = 0.2235                       # x (w + t): geometric mean distance of a rectangle's section (Grover 1946, ch. 3)
COPPER_T = 0.035                   # 1 oz


# ----- round coils -----------------------------------------------------------------------------------------------


def elliptic(m):
    """K(m) and E(m) by the arithmetic-geometric mean (Abramowitz and Stegun 17.6)."""
    a, b, total, power = 1.0, math.sqrt(1.0 - m), m / 2.0, 1.0
    while abs(a - b) > 1e-15:
        a, b, c = (a + b) / 2.0, math.sqrt(a * b), (a - b) / 2.0
        total += power * c * c
        power *= 2.0
    k = math.pi / (2.0 * a)
    return k, k * (1.0 - total)


def ring_mutual(a, b, d):
    """Mutual inductance, H, of two coaxial circles of radii a and b, d apart (m) (Maxwell)."""
    k2 = 4 * a * b / ((a + b) ** 2 + d ** 2)
    k = math.sqrt(k2)
    big_k, big_e = elliptic(k2)
    return MU0 * math.sqrt(a * b) * ((2 / k - k) * big_k - (2 / k) * big_e)


def ring_self(radius, width, thickness=COPPER_T):
    """Self-inductance, H, of a ring of track (mm): mu0 a (ln(8 a / R) - 2)."""
    return MU0 * radius * 1e-3 * (math.log(8 * radius / (GMD * (width + thickness))) - 2)


def round_radii(outer, turns, track, gap):
    """Each turn's mean radius, mm: half a turn about the centre, half about the point PITCH / 2 beside it."""
    pitch, r0 = track + gap, outer / 2 - track / 2
    return [r0 - pitch / 4 - i * pitch for i in range(turns)]


def round_rings(outer, turns, track, gap, layers=1, distance=0.0, thickness=COPPER_T):
    loops = [(a * 1e-3, n * distance * 1e-3) for n in range(layers) for a in round_radii(outer, turns, track, gap)]
    total = sum(ring_self(a * 1e3, track, thickness) for a, _ in loops)
    for i, (a, za) in enumerate(loops):
        for b, zb in loops[i + 1:]:
            total += 2 * ring_mutual(a, b, abs(za - zb))
    return total


def round_current_sheet(outer, turns, track, gap):
    """One layer, Mohan's current sheet for a circular spiral, H."""
    radii = round_radii(outer, turns, track, gap)
    d_out, d_in = 2 * (radii[0] + track / 2), 2 * (radii[-1] - track / 2)
    fill = (d_out - d_in) / (d_out + d_in)
    return MU0 * turns ** 2 * (d_out + d_in) / 4 * 1e-3 * (math.log(2.46 / fill) + 0.2 * fill ** 2)


# ----- rectangular coils -----------------------------------------------------------------------------------------


def bar_self(length, width, thickness=COPPER_T):
    l_cm, wt_cm = length / 10.0, (width + thickness) / 10.0
    return 0.002 * l_cm * (math.log(2 * l_cm / wt_cm) + 0.50049 + wt_cm / (3 * l_cm)) * 1e-6


def _g(u, d):
    return u * math.asinh(u / d) - math.hypot(u, d)


def parallel_mutual(seg_a, seg_b):
    """Mutual inductance, H, of two axis-parallel segments ((x, y), (x, y), z) in mm, signed by their directions."""
    (a0, a1, za), (b0, b1, zb) = seg_a, seg_b
    if abs(a0[1] - a1[1]) < 1e-9 and abs(b0[1] - b1[1]) < 1e-9:
        axis, fixed = 0, 1
    elif abs(a0[0] - a1[0]) < 1e-9 and abs(b0[0] - b1[0]) < 1e-9:
        axis, fixed = 1, 0
    else:
        return 0.0
    d = math.hypot(a0[fixed] - b0[fixed], za - zb) * 1e-3
    if d == 0.0:
        return 0.0
    da, db = math.copysign(1, a1[axis] - a0[axis]), math.copysign(1, b1[axis] - b0[axis])
    p1, p2 = sorted((a0[axis] * 1e-3, a1[axis] * 1e-3))
    q1, q2 = sorted((b0[axis] * 1e-3, b1[axis] * 1e-3))
    return da * db * MU0 / (4 * math.pi) * (_g(p2 - q1, d) - _g(p1 - q1, d) - _g(p2 - q2, d) + _g(p1 - q2, d))


def rect_spiral(turns, width, height, track, gap):
    """A regular rectangular spiral (copper outline width x height, mm), in current order: [(a, b), ...]."""
    pitch, w, h = track + gap, width - track, height - track
    points = [(0.0, 0.0)]
    for i in range(turns):
        left, right, top, bottom = i * pitch, w - i * pitch, i * pitch, h - i * pitch
        end = (i + 1) * pitch if i + 1 < turns else h / 2
        points += [(right, top), (right, bottom), (left, bottom), (left, end)]
    return [(points[i], points[i + 1]) for i in range(len(points) - 1)]


def greenhouse(segments, width, thickness=COPPER_T):
    """segments: [((x, y), (x, y), z)] in current order, mm."""
    total = sum(bar_self(math.dist(a, b), width, thickness) for a, b, _ in segments)
    for i in range(len(segments)):
        for j in range(i + 1, len(segments)):
            total += 2.0 * parallel_mutual(segments[i], segments[j])
    return total


def rect_greenhouse(turns, width, height, track, gap, layers=1, distance=0.0, thickness=COPPER_T):
    first = [(a, b, 0.0) for a, b in rect_spiral(turns, width, height, track, gap)]
    segments = list(first)
    if layers == 2:     # the second layer: the spiral mirrored and walked outward, so it turns the same way round
        w = width - track
        segments += [((w - b[0], b[1]), (w - a[0], a[1]), -distance) for a, b, _ in reversed(first)]
    return greenhouse(segments, track, thickness)


def rect_wheeler(turns, width, height, track, gap):
    """One layer, Mohan's modified Wheeler on the square of equal area, H."""
    side = math.sqrt(width * height)
    d_in = side - 2 * (turns * track + (turns - 1) * gap)
    d_avg, rho = (side + d_in) / 2, (side - d_in) / (side + d_in)
    return 2.34 * MU0 * turns ** 2 * d_avg * 1e-3 / (1 + 2.75 * rho)


def rectangle_self(side_a, side_b, width, thickness=COPPER_T):
    """One rectangular turn (mm): its sides as straight filaments at the track's geometric mean distance
    (E. B. Rosa, Bull. Bureau of Standards 4(2), 1908)."""
    gmd = GMD * (width + thickness)
    return MU0 / math.pi * 1e-3 * (
        side_a * math.log(2 * side_a / gmd) + side_b * math.log(2 * side_b / gmd) - side_a * math.asinh(side_a / side_b)
        - side_b * math.asinh(side_b / side_a) + 2 * math.hypot(side_a, side_b) - 2 * (side_a + side_b))


# ----- resonance -------------------------------------------------------------------------------------------------


def f0(inductance, capacitance):
    return 1.0 / (2 * math.pi * math.sqrt(inductance * capacitance))


def c_for(inductance, frequency):
    return 1.0 / ((2 * math.pi * frequency) ** 2 * inductance)


# ----- round footprint -------------------------------------------------------------------------------------------


def round_geometry(outer, turns, track, gap, step=1.5, stub=0.5, out=1.0):
    """Arcs (start, mid, end, layer), lines (start, end, layer), holes and pad 1, in mm, y up, seam along +x."""
    pitch, r0 = track + gap, outer / 2 - track / 2

    def seam(j):
        return (-1) ** j * (r0 - (j // 2) * pitch)

    arcs, lines, last, short = [], [], 2 * turns, step / r0
    for layer, side in (("F.Cu", 1), ("B.Cu", -1)):
        for k in range(last):
            centre, radius = (seam(k) + seam(k + 1)) / 2, abs(seam(k) - seam(k + 1)) / 2
            start, mid = (seam(k), 0.0), (centre, side * (-1) ** k * radius)
            if layer == "B.Cu" and k == 0:              # stop short of F.Cu's start: room for the rise
                start = (r0 * math.cos(short), -r0 * math.sin(short))
                half = (short + math.pi) / 2
                mid = (r0 * math.cos(half), -r0 * math.sin(half))
            arcs.append((start, mid, (seam(k + 1), 0.0), layer))
        lines.append(((seam(last), 0.0), (seam(last) - stub, 0.0), layer))
    rise = ((r0 + out) * math.cos(short), -(r0 + out) * math.sin(short))
    lines.append((arcs[last][0], rise, "B.Cu"))
    return arcs, lines, [(seam(last) - stub, 0.0), rise], (r0, 0.0)


def gap_problems(outer, turns, track, gap, hole=(0.6, 0.3), clear=0.2, step=1.5, stub=0.5, out=1.0):
    """The copper's narrowest gaps against `clear`, as text (empty when clean)."""
    _, _, holes, pad1 = round_geometry(outer, turns, track, gap, step, stub, out)
    pitch, r0, ring, half = track + gap, outer / 2 - track / 2, hole[0] / 2, track / 2
    inner_turn = r0 - (turns - 1) * pitch
    found = []
    checks = (("turn to turn", gap),
              ("inner hole to the next turn", math.dist(holes[0], (inner_turn, 0.0)) - ring - half),
              ("outer hole to the outer turn", math.hypot(*holes[1]) - ring - (r0 + half)),
              ("outer hole to pad 1", math.dist(holes[1], pad1) - ring - half))
    for name, value in checks:
        if value < clear - 1e-6:
            found.append(f"{name}: {value:.3f} mm, under {clear} mm")
    return found


def _xy(p):
    return f"{round(p[0], 4) + 0.0:g} {round(-p[1], 4) + 0.0:g}"


def round_footprint(name, outer, turns, track, gap, hole=(0.6, 0.3), pad=None, courtyard=0.25, step=1.5, stub=0.5,
                    out=1.0, description=""):
    """KiCad 10 footprint text of a two-layer round coil (y down in the file)."""
    arcs, lines, holes, pad1 = round_geometry(outer, turns, track, gap, step, stub, out)
    pad = pad or track
    stroke = f"(stroke (width {track:g}) (type solid))"
    radius = outer / 2
    rows = [f'(footprint "{name}"', '  (version 20241229)', '  (generator "hardware-agent-kit coil.py")',
            '  (layer "F.Cu")',
            f'  (descr "{description or f"Printed coil, round, {outer:g} mm, {turns} + {turns} turns, {track:g} / {gap:g} mm"}")',
            f'  (property "Reference" "L**" (at 0 {-radius - 1.5:g} 0) (layer "F.SilkS") (hide yes) '
            '(effects (font (size 1 1) (thickness 0.15))))',
            f'  (property "Value" "{name}" (at 0 {radius + 1.5:g} 0) (layer "F.Fab") '
            '(effects (font (size 1 1) (thickness 0.15))))',
            '  (attr smd exclude_from_pos_files exclude_from_bom)', '  (net_tie_pad_groups "1,2")']
    for start, mid, end, layer in arcs:
        rows.append(f'  (fp_arc (start {_xy(start)}) (mid {_xy(mid)}) (end {_xy(end)}) {stroke} (layer "{layer}"))')
    for start, end, layer in lines:
        rows.append(f'  (fp_line (start {_xy(start)}) (end {_xy(end)}) {stroke} (layer "{layer}"))')
    for layer, r, width in (("F.Fab", radius, 0.1), ("F.CrtYd", radius + courtyard, 0.05)):
        rows.append(f'  (fp_circle (center 0 0) (end {r:g} 0) (stroke (width {width:g}) (type solid)) (fill no) '
                    f'(layer "{layer}"))')
    rows.append(f'  (pad "1" smd circle (at {_xy(pad1)}) (size {pad:g} {pad:g}) (layers "F.Cu"))')
    for point in holes:
        rows.append(f'  (pad "2" thru_hole circle (at {_xy(point)}) (size {hole[0]:g} {hole[0]:g}) (drill {hole[1]:g}) '
                    '(layers "*.Cu"))')
    rows.append(")")
    return "\n".join(rows) + "\n"


# ----- command line ----------------------------------------------------------------------------------------------


def farads(text):
    scale = {"p": 1e-12, "n": 1e-9, "u": 1e-6}
    return float(text[:-1]) * scale[text[-1]] if text[-1] in scale else float(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shape", choices=("round", "rect"))
    ap.add_argument("--outer", type=float, help="round: outer diameter, mm")
    ap.add_argument("--width", type=float, help="rect: outline width, mm")
    ap.add_argument("--height", type=float, help="rect: outline height, mm")
    ap.add_argument("--turns", type=int, required=True, help="turns per layer")
    ap.add_argument("--track", type=float, required=True)
    ap.add_argument("--gap", type=float, required=True)
    ap.add_argument("--thickness", type=float, default=COPPER_T)
    ap.add_argument("--layers", type=int, choices=(1, 2), default=1)
    ap.add_argument("--distance", type=float, default=0.0, help="copper centre to centre, mm (two layers)")
    ap.add_argument("--c", help="tuning capacitance across the coil, e.g. 48.5p")
    ap.add_argument("--f", type=float, default=13.56e6)
    ap.add_argument("--check", type=float, default=0.05)
    ap.add_argument("--footprint", help="round, two layers: write this .kicad_mod")
    ap.add_argument("--hole", default="0.6/0.3", help="plated holes, diameter/drill mm")
    ap.add_argument("--clear", type=float, default=0.2, help="smallest copper gap for the footprint, mm")
    a = ap.parse_args(argv)
    if a.layers == 2 and a.distance <= 0:
        ap.error("--layers 2 needs --distance")

    if a.shape == "round":
        if not a.outer:
            ap.error("round needs --outer")
        one = round_rings(a.outer, a.turns, a.track, a.gap, 1, 0.0, a.thickness)
        check = round_current_sheet(a.outer, a.turns, a.track, a.gap)
        total = round_rings(a.outer, a.turns, a.track, a.gap, a.layers, a.distance, a.thickness)
        names = ("rings", "Mohan current sheet")
    else:
        if not (a.width and a.height):
            ap.error("rect needs --width and --height")
        one = rect_greenhouse(a.turns, a.width, a.height, a.track, a.gap, 1, 0.0, a.thickness)
        check = rect_wheeler(a.turns, a.width, a.height, a.track, a.gap)
        total = rect_greenhouse(a.turns, a.width, a.height, a.track, a.gap, a.layers, a.distance, a.thickness)
        names = ("Greenhouse", "modified Wheeler")
    agreement = one / check - 1
    print(f"one layer: {names[0]} {one * 1e6:.3f} uH, {names[1]} {check * 1e6:.3f} uH ({agreement * 100:+.1f} %)")
    print(f"L ({a.layers} layer{'s' if a.layers == 2 else ''}): {total * 1e6:.3f} uH")
    if a.c:
        print(f"f0 with {a.c}F: {f0(total, farads(a.c)) / 1e6:.3f} MHz")
    else:
        print(f"C for {a.f / 1e6:g} MHz: {c_for(total, a.f) * 1e12:.1f} pF across the coil")
    ok = abs(agreement) <= a.check
    if a.footprint:
        hole = tuple(float(v) for v in a.hole.split("/"))
        if a.shape != "round" or a.layers != 2:
            ap.error("--footprint: round coils on two layers only")
        problems = gap_problems(a.outer, a.turns, a.track, a.gap, hole, a.clear)
        for p in problems:
            print("geometry:", p)
        if problems:
            ok = False
        else:
            name = a.footprint.rsplit("/", 1)[-1].removesuffix(".kicad_mod")
            with open(a.footprint, "w", encoding="utf-8") as f:
                f.write(round_footprint(name, a.outer, a.turns, a.track, a.gap, hole))
            print(f"wrote {a.footprint}")
    print("PASS" if ok else "FAIL", f"methods {agreement * 100:+.1f} % (limit {a.check * 100:.0f} %)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
