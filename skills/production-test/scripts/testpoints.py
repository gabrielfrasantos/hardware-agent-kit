#!/usr/bin/env python3
"""testpoints.py: test access for production test, per fixture type (plan I1).

    testpoints.py check <board.kicad_pcb> --fixture bed-of-nails|flying-probe|programming [--side B]
                        [--report tp.md] [--json tp.json]

Test points are the pads of footprints whose reference starts with TP. Debug lands (Tag-Connect, pogo footprints)
count for the programming fixture. Nets with fewer than two pads are left out (a one-pad net has nothing to short).

bed-of-nails  [TC-ICT], probes on one side (--side, default B):
              coverage   signal net 1; power net 2 + pads/20 (at most 8); ground net 10 + pads/20
              size       TP pad below 0.030" (0.762 mm) error, below 0.035" (0.889 mm) warning
              spacing    centre to centre below 0.050" (1.27 mm) error, below 0.070" (1.778 mm) warning
              clearance  to the board outline 0.125" (3.175 mm); to another part's body 0.040" (1.016 mm, parts under
                         0.100" tall: heights are not in the board, so taller parts need 0.065" by review)
flying-probe  [TC-FP], probes on both sides, one side at a time:
              coverage   each net has a target: a TP pad, or an SMD or bare (connect) pad of at least 10 x 10 mil;
                         power and ground
                         nets have at least two targets on each side
              size       target below 10 mil (0.254 mm) is not probed; TP pad below 20 mil (0.5 mm) warning
              spacing    centre to centre below 16 mil (0.4 mm) error, below 33 mil (0.84 mm) warning
              clearance  3.05 mm free along the two longest edges (board clamps), warning; height keep-out
                         (0.015" + 0.268 x part height) needs part heights: by review
programming   debug nets (SWDIO, SWCLK, SWO, NRST, TMS, TCK, TDI, TDO, TRST, NRESET) on a TP pad or a debug land;
              every supply and ground net on a TP pad. No pad-size rule: use the probe or cable maker's land.
Power nets: a voltage from the net class `_<V>V` or the net name (pcb-design-rules nets.py). Exit 1 on an error.
"""
import argparse
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "pcb-design-rules", "scripts"))
import copper  # noqa: E402
import nets as N  # noqa: E402
import pcb_rules as PR  # noqa: E402
import silk  # noqa: E402

MIL = 0.0254
DEBUG = re.compile(r"^(?:SWDIO|SWCLK|SWO|NRST|TMS|TCK|TDI|TDO|TRST|JTMS|JTCK|MCU_RESET|NRESET)$", re.I)
DEBUG_LAND = re.compile(r"Tag-Connect|TC20[3-5]0|Pogo|ProgrammingHeader", re.I)
RULES = {
    "bed-of-nails": dict(size_err=30 * MIL, size_warn=35 * MIL, pitch_err=50 * MIL, pitch_warn=70 * MIL,
                         edge=125 * MIL, body=40 * MIL),
    "flying-probe": dict(size_err=10 * MIL, size_warn=20 * MIL, pitch_err=16 * MIL, pitch_warn=33 * MIL,
                         clamp=3.05),
    "programming": dict(),
}


def footprint_libs(text):
    out = {}
    for fp in PR.children(PR.parse_sexpr(text), "footprint"):
        ref = next((p[2] for p in PR.children(fp, "property") if len(p) > 2 and p[1] == "Reference"), "")
        out[ref] = fp[1]
    return out


def sides(pad):
    if pad["kind"] in ("thru_hole", "np_thru_hole"):
        return {"F", "B"}
    return {layer[0] for layer in pad["layers"] if layer in ("F.Cu", "B.Cu")}


def is_power(net, lookup):
    v = N.class_voltage(lookup(net))
    v = v if v is not None else N.name_voltage(net)
    return v is not None and v > 0


def box_gap(x, y, r, box):
    dx = max(box[0] - x, 0, x - box[2])
    dy = max(box[1] - y, 0, y - box[3])
    return math.hypot(dx, dy) - r


def check(board_path, fixture, side="B"):
    with open(board_path, encoding="utf-8") as f:
        text = f.read()
    board = PR.Board(text=text)
    fps, outline = silk.parse(text)
    libs = footprint_libs(text)
    lookup, _ = copper.class_resolver(os.path.splitext(board_path)[0] + ".kicad_pro")
    rules = RULES[fixture]
    errors, warnings, notes = [], [], []
    by_net = {}
    for p in board.pads:
        if p["net"] and not p["net"].startswith("unconnected-"):
            by_net.setdefault(p["net"], []).append(p)
    nets = {n: ps for n, ps in by_net.items() if len(ps) >= 2}
    tps = [p for p in board.pads if p["ref"].startswith("TP") and p["net"]]
    lands = [p for p in board.pads if DEBUG_LAND.search(libs.get(p["ref"], "")) and p["net"]]
    probe = (lambda p: side in sides(p)) if fixture == "bed-of-nails" else (lambda p: True)
    targets = [p for p in tps if probe(p)]

    if fixture == "bed-of-nails":
        for n, ps in sorted(nets.items()):
            have = sum(1 for p in targets if p["net"] == n)
            if N.is_ground(n):
                need = 10 + len(ps) // 20
            elif is_power(n, lookup):
                need = min(8, 2 + len(ps) // 20)
            else:
                need = 1
            if have < need:
                errors.append(f"coverage: {N.base(n)} has {have} test point(s) on side {side}, needs {need}")
    elif fixture == "flying-probe":
        for n, ps in sorted(nets.items()):
            cand = [p for p in ps if p["ref"].startswith("TP") or
                    (p["kind"] in ("smd", "connect") and min(p["w"], p["h"]) >= rules["size_err"] - 1e-9)]
            if not cand:
                errors.append(f"coverage: {N.base(n)} has no probe target (TP pad, or SMD or bare pad >= 10 x 10 mil)")
            elif N.is_ground(n) or is_power(n, lookup):
                for s in ("F", "B"):
                    k = sum(1 for p in cand if s in sides(p))
                    if k < 2:
                        warnings.append(f"coverage: {N.base(n)} has {k} target(s) on side {s}; power and ground "
                                        "need several on both sides")
    else:
        for n in sorted(nets):
            on_tp = any(p["net"] == n for p in tps)
            on_land = any(p["net"] == n for p in lands)
            if DEBUG.search(N.base(n)) and not (on_tp or on_land):
                errors.append(f"coverage: debug net {N.base(n)} is on no test point and no debug land")
            if (N.is_ground(n) or is_power(n, lookup)) and not on_tp:
                errors.append(f"coverage: supply net {N.base(n)} has no test point")
        notes.append("debug land(s): " + (", ".join(sorted({p['ref'] for p in lands})) or "none"))

    if fixture != "programming":
        for p in targets:
            d = min(p["w"], p["h"])
            if d < rules["size_err"] - 1e-9:
                errors.append(f"size: {p['ref']} {d:.3f} mm, below {rules['size_err']:.3f} mm")
            elif d < rules["size_warn"] - 1e-9:
                warnings.append(f"size: {p['ref']} {d:.3f} mm, below the recommended {rules['size_warn']:.3f} mm")
        for i, a in enumerate(targets):
            for b in targets[i + 1:]:
                if not (sides(a) & sides(b)):
                    continue
                c = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
                if c < rules["pitch_err"] - 1e-9:
                    errors.append(f"spacing: {a['ref']} / {b['ref']} {c:.2f} mm, below {rules['pitch_err']:.2f} mm")
                elif c < rules["pitch_warn"] - 1e-9:
                    warnings.append(f"spacing: {a['ref']} / {b['ref']} {c:.2f} mm, below {rules['pitch_warn']:.2f} mm")
    if fixture == "bed-of-nails" and outline:
        for p in targets:
            e = min(p["x"] - outline[0], outline[2] - p["x"], p["y"] - outline[1], outline[3] - p["y"]) - p["r"]
            if e < rules["edge"] - 1e-9:
                errors.append(f"clearance: {p['ref']} {e:.2f} mm from the board edge, needs {rules['edge']:.3f} mm")
            near = [f["ref"] for f in fps if f["ref"] != p["ref"] and not f["ref"].startswith("TP") and f["pads"]
                    and f["side"] in sides(p) and box_gap(p["x"], p["y"], p["r"], f["body"]) < rules["body"] - 1e-9]
            if near:
                errors.append(f"clearance: {p['ref']} closer than {rules['body']:.3f} mm to " + ", ".join(near[:5]))
        notes.append("parts taller than 0.100\" need 0.065\" (1.651 mm) from a test point: check by review")
    if fixture == "flying-probe" and outline:
        long_y = (outline[2] - outline[0]) >= (outline[3] - outline[1])
        for p in tps:
            e = min(p["y"] - outline[1], outline[3] - p["y"]) if long_y else min(p["x"] - outline[0], outline[2] - p["x"])
            if e - p["r"] < rules["clamp"]:
                warnings.append(f"clamp: {p['ref']} within {rules['clamp']} mm of a long edge (board clamps)")
        notes.append("height keep-out 0.015\" + 0.268 x part height around tall parts: check by review")
    return dict(fixture=fixture, side=side if fixture == "bed-of-nails" else "both", nets=len(nets),
                test_points=len(tps), debug_lands=len({p["ref"] for p in lands}), errors=errors, warnings=warnings,
                notes=notes)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["check"])
    ap.add_argument("board")
    ap.add_argument("--fixture", required=True, choices=sorted(RULES))
    ap.add_argument("--side", default="B", choices=["F", "B"], help="bed-of-nails probe side (default B)")
    ap.add_argument("--report")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    r = check(a.board, a.fixture, a.side)
    lines = [f"# Test access: {os.path.basename(a.board)} ({r['fixture']}, side {r['side']})", "",
             f"{r['nets']} nets with two or more pads, {r['test_points']} test-point pads, "
             f"{r['debug_lands']} debug land(s)", ""]
    lines += [f"- ERROR {e}" for e in r["errors"]] + [f"- warning {w}" for w in r["warnings"]]
    lines += [f"- note {n}" for n in r["notes"]]
    lines += ["", f"**{'FAIL' if r['errors'] else 'PASS'}**"]
    text = "\n".join(lines) + "\n"
    print(text)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(text)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(r, f, indent=2)
    return 1 if r["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
