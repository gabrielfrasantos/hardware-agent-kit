#!/usr/bin/env python3
"""Which board features take a bare-PCB order at JLCPCB out of the cheapest standard options.

    pcb_cost.py hardware/b/b.kicad_pcb [--json out.json] [--strict]

Reads the board file only (KiCad 10, no kicad-cli). Reports, from ../profiles/jlcpcb_pcb.json:
  surcharge   vias below the no-surcharge sizes, holes below 0.15 mm, blind/buried/micro vias, heavy copper;
  option      order processes the board needs: via-in-pad below 6 layers, castellated holes;
  info        layer count (impedance control only from 4 layers), outline size (panel or not), finish, thickness.

JLCPCB publishes which features cost more, not the prices: this script names the drivers, the quote gives the
price. jlc_cost.py prices the assembly. Exit 1 with --strict when a surcharge or option is found.
"""

import argparse
import json
import math
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, os.path.join(HERE, "..", "..", "pcb-design-rules", "scripts"))
import pcb_rules as R  # noqa: E402

PROFILE = HERE.parent / "profiles" / "jlcpcb_pcb.json"
EPS = 1e-6


def load_profile(path=PROFILE):
    with open(path, encoding="utf-8") as f:
        return R.warn_if_stale(json.load(f), os.path.basename(str(path)))


def _num(node, key, default=None):
    c = R.child(node, key)
    if not c:
        return default
    for v in c[1:]:
        try:
            return float(v)
        except (TypeError, ValueError):
            continue
    return default


def vias(root):
    out = []
    for node in R.children(root, "via"):
        at = R.child(node, "at")
        lays = R.child(node, "layers") or []
        kind = node[1] if len(node) > 1 and isinstance(node[1], str) else "through"
        out.append(dict(x=float(at[1]), y=float(at[2]), d=_num(node, "size", 0.0), drill=_num(node, "drill", 0.0),
                        kind=kind, layers=list(lays[1:])))
    return out


def pad_holes(root):
    """(reference, pad, drill) of each drilled pad; the smaller axis of an oval hole."""
    out = []
    for fp in R.children(root, "footprint"):
        ref = next((p[2] for p in R.children(fp, "property") if len(p) > 2 and p[1] == "Reference"), "")
        for pad in R.children(fp, "pad"):
            dr = R.child(pad, "drill")
            if not dr:
                continue
            nums = [float(v) for v in dr[1:] if not isinstance(v, list) and v != "oval"]
            if nums:
                out.append((ref, pad[1], min(nums), pad[2]))
    return out


def castellated(root):
    refs = set()
    for fp in R.children(root, "footprint"):
        ref = next((p[2] for p in R.children(fp, "property") if len(p) > 2 and p[1] == "Reference"), "")
        for pad in R.children(fp, "pad"):
            prop = R.child(pad, "property")
            if prop and "pad_prop_castellated" in prop[1:]:
                refs.add(ref)
    return sorted(refs)


def _in_pad(p, x, y):
    """True when (x, y) lies on the copper of pad p (rectangle or circle bound, pad rotation applied)."""
    X, Y = x - p["x"], y - p["y"]
    c, s = math.cos(math.radians(p["rot"])), math.sin(math.radians(p["rot"]))
    dx, dy = X * c - Y * s, X * s + Y * c
    if p["shape"] == "circle":
        return math.hypot(dx, dy) < p["w"] / 2 - EPS
    return abs(dx) < p["w"] / 2 - EPS and abs(dy) < p["h"] / 2 - EPS


def via_in_pad(board, vs):
    hits = []
    for v in vs:
        ends = {l for l in v["layers"] if l in ("F.Cu", "B.Cu")} or {"F.Cu", "B.Cu"}
        for p in board.pads:
            if p["kind"] == "smd" and p["layers"] & ends and _in_pad(p, v["x"], v["y"]):
                hits.append(f'{p["ref"]}.{p["num"]}')
                break
    return sorted(set(hits))


def outline(root):
    """(width, height) of the Edge.Cuts bounding box from board-level graphics, or None."""
    pts = []
    for kind in ("gr_line", "gr_rect", "gr_arc", "gr_poly", "gr_circle"):
        for g in R.children(root, kind):
            lay = R.child(g, "layer")
            if not lay or lay[1] != "Edge.Cuts":
                continue
            if kind == "gr_circle":
                c, e = R.child(g, "center"), R.child(g, "end")
                r = math.hypot(float(e[1]) - float(c[1]), float(e[2]) - float(c[2]))
                pts += [(float(c[1]) - r, float(c[2]) - r), (float(c[1]) + r, float(c[2]) + r)]
            elif kind == "gr_poly":
                pts += [(float(p[1]), float(p[2])) for p in R.children(R.child(g, "pts") or [], "xy")]
            else:
                pts += [(float(n[1]), float(n[2])) for k in ("start", "mid", "end") if (n := R.child(g, k))]
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return round(max(xs) - min(xs), 3), round(max(ys) - min(ys), 3)


def stackup(root):
    """{'thickness', 'finish', 'outer_cu', 'inner_cu'} from the board's general and setup sections."""
    out = {"thickness": _num(R.child(root, "general") or [], "thickness"), "finish": None,
           "outer_cu": [], "inner_cu": []}
    st = R.child(R.child(root, "setup") or [], "stackup")
    if st:
        fin = R.child(st, "copper_finish")
        out["finish"] = fin[1] if fin else None
        for lay in R.children(st, "layer"):
            t = _num(lay, "thickness")
            if not lay[1].endswith(".Cu") or t is None:
                continue
            out["outer_cu" if lay[1] in ("F.Cu", "B.Cu") else "inner_cu"].append(t)
    return out


def report(path, profile):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    board = R.Board(text=text)
    root = board.root
    n_layers = len(board.copper_layers)
    vs = vias(root)
    found = []

    def add(key, detail):
        d = profile["drivers"][key]
        found.append({"driver": key, "class": d["class"], "detail": detail, "fix": d["fix"], "source": d["quote"]})

    tiny = [v for v in vs if v["drill"] < profile["via_drill_surcharge_below"] - EPS]
    small = [v for v in vs if v not in tiny and v["drill"] < profile["via_small_drill_below"] - EPS
             and v["d"] < profile["via_small_diameter_below"] - EPS]
    if tiny or small:
        sizes = sorted({(v["drill"], v["d"]) for v in tiny + small})
        add("via_surcharge", f"{len(tiny) + len(small)} via(s) at hole/diameter "
            + ", ".join(f"{h:g}/{d:g}" for h, d in sizes) + " mm")
    holes = [h for h in pad_holes(root) if h[2] < profile["standard_min_drill"] - EPS]
    holes += [("via", "", v["drill"], "via") for v in vs if v["drill"] < profile["standard_min_drill"] - EPS]
    if holes:
        add("small_drill", f"{len(holes)} hole(s) below {profile['standard_min_drill']} mm, smallest "
            f"{min(h[2] for h in holes):g} mm")
    adv = [v for v in vs if v["kind"] in ("blind", "buried", "micro")]
    if adv:
        kinds = sorted({v["kind"] for v in adv})
        add("advanced_vias", f"{len(adv)} {'/'.join(kinds)} via(s)")
    st = stackup(root)
    heavy = [t for t in st["outer_cu"] if t > profile["standard_outer_cu_mm"] + EPS]
    heavy_in = [t for t in st["inner_cu"] if t > profile["standard_inner_cu_mm"] + EPS]
    if heavy or heavy_in:
        add("heavy_copper", "copper thicker than 1 oz outer / 0.5 oz inner in the stack-up: "
            + ", ".join(f"{t:g} mm" for t in heavy + heavy_in))
    vip = via_in_pad(board, vs)
    if vip and n_layers < profile["via_in_pad_default_from_layers"]:
        add("via_in_pad", f"vias in SMD pads {', '.join(vip[:10])}{' ...' if len(vip) > 10 else ''} "
            f"on a {n_layers}-layer board")
    cast = castellated(root)
    if cast:
        add("castellated", f"castellated pads on {', '.join(cast)}")
    imp = n_layers >= profile["impedance_control_from_layers"]
    add("layers", f"{n_layers} copper layers; impedance control {'available' if imp else 'not offered'}")
    size = outline(root)
    if size:
        add("panel", f"outline {size[0]:g} x {size[1]:g} mm ({size[0] * size[1] / 100:.1f} cm2)")
        mw, mh = profile["castellated_min_board"] if cast else profile["min_board"]
        if min(size) < min(mw, mh) - EPS:
            found[-1]["class"] = "surcharge"
            found[-1]["detail"] += f": below the {mw} x {mh} mm minimum, order it in a panel"
    else:
        add("panel", "no Edge.Cuts outline found at board level")
    return {"board": str(path), "layers": n_layers, "stackup": st, "outline_mm": size, "vias": len(vs),
            "drivers": found}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("board")
    ap.add_argument("--profile", default=str(PROFILE))
    ap.add_argument("--json")
    ap.add_argument("--strict", action="store_true", help="exit 1 when a surcharge or an order option is found")
    a = ap.parse_args(argv)
    profile = load_profile(a.profile)
    rep = report(a.board, profile)
    print(f"bare-PCB cost drivers at JLCPCB, from {profile['sources'][0].split(' ')[0]} (fetched {profile['fetched']})")
    st = rep["stackup"]
    print(f"{rep['layers']} layers, {rep['vias']} vias, thickness {st['thickness'] or '?'} mm, "
          f"finish {st['finish'] or 'not set'}")
    order = {"surcharge": 0, "option": 1, "info": 2}
    for d in sorted(rep["drivers"], key=lambda d: order[d["class"]]):
        print(f"  [{d['class']:9}] {d['driver']}: {d['detail']}")
        if d["class"] != "info":
            print(f"              fix: {d['fix']}")
    print("Prices are on the quote; the page lists the drivers only. Assembly: jlc_cost.py.")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=2)
    costly = any(d["class"] in ("surcharge", "option") for d in rep["drivers"])
    return 1 if a.strict and costly else 0


if __name__ == "__main__":
    sys.exit(main())
