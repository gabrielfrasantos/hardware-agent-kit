"""cleanup.py: track and via clean-up on the board file, for pcb_rules.py cleanup (KiCad 10+). Needs shapely.

KiCad 10 has Tools > Cleanup Tracks & Vias in the GUI only; kicad-cli has no clean-up. This does the same on the
.kicad_pcb text, and it also straightens the jogs that pcb_rules.py check counts:
  null segments     zero-length tracks
  duplicate vias    vias of one net at one point: all but one
  dangling tracks   a track end that touches no copper of its net on its layer (track, via, pad or zone fill)
                    within half the track's width, as KiCad's TestTrackEndpointDangling; repeated until none is left
  dangling vias     a via connected on fewer than two copper layers (KiCad's rule)
  collinear merge   two tracks of one net, layer and width that meet end to end in a straight line, with no pad,
                    via or third track at the joint
  jogs              a short interior track (< JOG_MM) between two parallel runs. One run moves sideways onto the
                    other's line, and the three tracks become one. The moved run's far end stays inside its pad,
                    or its corner slides along the corner's other track, so every angle stays as it was. A run
                    that ends on a via does not move. A move is refused if it brings copper closer to another net
                    than the larger net-class clearance of the two, unless that copper was already as close.
Locked tracks and vias, and arcs, are never changed; arcs count as copper. A zone with no fill on a layer counts as
copper over its whole outline there, so a via that waits for a refill is kept. Teardrops count as no copper: a refill
draws them again from the tracks and pads, so they add no connection of their own, and a stale one would keep a dead
stub. Zone fills are not recomputed: refill afterwards (B in KiCad, or kicad-cli pcb drc --refill-zones
--save-board) and run DRC.
"""
import math
import re
from collections import defaultdict

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

import copper
from pcb_rules import JOG_MM, Board, child, children, is_locked, parse_sexpr

EPS = 1e-4          # mm; contact tolerance
CELL = 1.0          # mm; grid of the spatial index
MIN_SLIDE = 0.05    # mm; a corner track shorter than this after a slide is not made
KINDS = ("tracks", "vias", "merge", "jogs")


def _num(v):
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _d_pt_seg(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _unit(v):
    n = math.hypot(*v)
    return (v[0] / n, v[1] / n) if n > 0 else (0.0, 0.0)


def _arc_points(a, m, b, step=math.radians(10)):
    """Points along the arc from a through m to b, at most step apart in angle."""
    d = 2 * (a[0] * (m[1] - b[1]) + m[0] * (b[1] - a[1]) + b[0] * (a[1] - m[1]))
    if abs(d) < 1e-12:
        return [a, b]
    sq = [p[0] ** 2 + p[1] ** 2 for p in (a, m, b)]
    cx = (sq[0] * (m[1] - b[1]) + sq[1] * (b[1] - a[1]) + sq[2] * (a[1] - m[1])) / d
    cy = (sq[0] * (b[0] - m[0]) + sq[1] * (a[0] - b[0]) + sq[2] * (m[0] - a[0])) / d
    r = math.dist(a, (cx, cy))
    ang = [math.atan2(p[1] - cy, p[0] - cx) for p in (a, m, b)]
    sweep = (ang[2] - ang[0]) % (2 * math.pi)
    if (ang[1] - ang[0]) % (2 * math.pi) > sweep:      # the arc goes the other way round
        sweep -= 2 * math.pi
    n = max(2, math.ceil(abs(sweep) / step - 1e-3))
    pts = [(cx + r * math.cos(ang[0] + sweep * i / n), cy + r * math.sin(ang[0] + sweep * i / n)) for i in range(n + 1)]
    pts[0], pts[-1] = a, b
    return pts


def _key(x, y):
    return (round(x * 1000), round(y * 1000))


def _pad_geom(p):
    """copper.pad_geom, with a custom pad's primitives added."""
    g = copper.pad_geom(p)
    if not p.get("prims"):
        return g
    c, s = math.cos(math.radians(p["rot"])), math.sin(math.radians(p["rot"]))
    tf = lambda q: (p["x"] + q[0] * c + q[1] * s, p["y"] - q[0] * s + q[1] * c)
    parts = [g]
    for kind, pts, width in p["prims"]:
        if kind == "rect":
            (x0, y0), (x1, y1) = pts
            pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        pts = [tf(q) for q in pts]
        if kind == "poly" and len(pts) >= 3:
            parts.append(Polygon(pts).buffer(width / 2 if width else 0))
        elif kind == "rect":
            parts.append(Polygon(pts).buffer(width / 2))
        elif kind == "circle":
            parts.append(Point(pts[0]).buffer(math.dist(*pts) + width / 2, 16))
        elif kind in ("line", "arc"):
            parts.append(LineString(pts).buffer(max(width, 1e-3) / 2, 8))
    return unary_union(parts)


class Model:
    """The board's tracks and vias (with their text spans), pads, zone copper and net-class clearances."""

    def __init__(self, text, pro_path=None):
        self.text = text
        b = Board(text=text)
        self.layers = b.copper_layers
        self.segs, self.vias = [], []
        fills, outlines = defaultdict(list), defaultdict(list)
        for kind, s, e in copper._blocks(text, 0, len(text)):
            if kind not in ("segment", "arc", "via", "zone"):
                continue
            n = parse_sexpr(text[s:e])
            if kind == "segment":
                st, en = child(n, "start"), child(n, "end")
                self.segs.append(dict(x1=float(st[1]), y1=float(st[2]), x2=float(en[1]), y2=float(en[2]),
                                      w=float(child(n, "width")[1]), layer=child(n, "layer")[1], net=b._net(n),
                                      locked=is_locked(n), span=(s, e), alive=True, moved=False))
            elif kind == "arc":     # fixed copper: locked pieces along the arc, never written
                pts = _arc_points(*(tuple(map(float, child(n, k)[1:3])) for k in ("start", "mid", "end")))
                for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                    self.segs.append(dict(x1=x1, y1=y1, x2=x2, y2=y2, w=float(child(n, "width")[1]),
                                          layer=child(n, "layer")[1], net=b._net(n), locked=True, arc=True,
                                          span=(s, e), alive=True, moved=False))
            elif kind == "via":
                at, lays = child(n, "at"), child(n, "layers")
                self.vias.append(dict(x=float(at[1]), y=float(at[2]), d=float(child(n, "size")[1]), net=b._net(n),
                                      layers=b._span(lays[1:] if lays else ["F.Cu", "B.Cu"]), locked=is_locked(n),
                                      span=(s, e), alive=True))
            elif not child(n, "keepout") and not (child(n, "attr") and child(child(n, "attr"), "teardrop")):
                net = b._net(n)
                lay = child(n, "layers") or child(n, "layer")
                filled = set()
                for fp in children(n, "filled_polygon"):
                    pts = child(fp, "pts")
                    if pts:
                        layer = child(fp, "layer")[1]
                        fills[(net, layer)].append(Polygon(copper._pts(pts, child, children)).buffer(0))
                        filled.add(layer)
                poly = child(n, "polygon")
                pts = child(poly, "pts") if poly else None
                for layer in (lay[1:] if lay else []):
                    if pts and layer not in filled and layer in self.layers:   # unfilled: its whole outline
                        outlines[(net, layer)].append(Polygon(copper._pts(pts, child, children)).buffer(0))
        self.zone = {k: unary_union(fills[k] + outlines[k]) for k in set(fills) | set(outlines)}
        self.pads = [dict(p, geom=_pad_geom(p)) for p in b.pads if p["layers"] and p["kind"] != "np_thru_hole"]
        lookup, classes = copper.class_resolver(pro_path)
        default = (classes.get("Default") or {}).get("clearance") or 0.0
        self.clearance = lambda net: (classes.get(lookup(net)) or {}).get("clearance") or default
        self.index()

    # ------------------------------------------------------------------ spatial index
    def index(self):
        self.gs, self.gv, self.gp = defaultdict(list), defaultdict(list), defaultdict(list)
        for s in self.segs:
            if s["alive"]:
                self._put(self.gs, s, min(s["x1"], s["x2"]) - s["w"] / 2, min(s["y1"], s["y2"]) - s["w"] / 2,
                          max(s["x1"], s["x2"]) + s["w"] / 2, max(s["y1"], s["y2"]) + s["w"] / 2)
        for v in self.vias:
            if v["alive"]:
                self._put(self.gv, v, v["x"] - v["d"] / 2, v["y"] - v["d"] / 2, v["x"] + v["d"] / 2, v["y"] + v["d"] / 2)
        for p in self.pads:
            self._put(self.gp, p, *p["geom"].bounds)

    @staticmethod
    def _put(grid, item, x0, y0, x1, y1):
        for gx in range(math.floor(x0 / CELL), math.floor(x1 / CELL) + 1):
            for gy in range(math.floor(y0 / CELL), math.floor(y1 / CELL) + 1):
                grid[(gx, gy)].append(item)

    @staticmethod
    def _near(grid, x0, y0, x1, y1):
        seen, out = set(), []
        for gx in range(math.floor(x0 / CELL), math.floor(x1 / CELL) + 1):
            for gy in range(math.floor(y0 / CELL), math.floor(y1 / CELL) + 1):
                for it in grid.get((gx, gy), ()):
                    if id(it) not in seen and it.get("alive", True):
                        seen.add(id(it))
                        out.append(it)
        return out

    def segs_near(self, x, y, r):
        return self._near(self.gs, x - r, y - r, x + r, y + r)

    def vias_near(self, x, y, r):
        return self._near(self.gv, x - r, y - r, x + r, y + r)

    def pads_near(self, x, y, r):
        return self._near(self.gp, x - r, y - r, x + r, y + r)

    # ------------------------------------------------------------------ connectivity (KiCad's rules)
    def track_dangling(self, s):
        """True when one end of track s touches no copper of its net on its layer (KiCad: TestTrackEndpointDangling)."""
        a, b, w2, net, layer = (s["x1"], s["y1"]), (s["x2"], s["y2"]), s["w"] / 2, s["net"], s["layer"]
        hits = []    # (hit start, hit end, start's and end's distance to the item, as KiCad's getMinDist) per item
        box = (min(a[0], b[0]) - w2 - 0.1, min(a[1], b[1]) - w2 - 0.1, max(a[0], b[0]) + w2 + 0.1, max(a[1], b[1]) + w2 + 0.1)
        for o in self._near(self.gs, *box):
            if o is not s and o["net"] == net and o["layer"] == layer:
                da = _d_pt_seg(*a, o["x1"], o["y1"], o["x2"], o["y2"]) - o["w"] / 2
                db = _d_pt_seg(*b, o["x1"], o["y1"], o["x2"], o["y2"]) - o["w"] / 2
                ends = ((o["x1"], o["y1"]), (o["x2"], o["y2"]))
                hits.append((da <= w2 + EPS, db <= w2 + EPS, min(math.dist(a, q) for q in ends),
                             min(math.dist(b, q) for q in ends), False))
        for v in self._near(self.gv, *box):
            if v["net"] == net and layer in v["layers"]:
                da, db = math.dist(a, (v["x"], v["y"])), math.dist(b, (v["x"], v["y"]))
                hits.append((da <= v["d"] / 2 + w2 + EPS, db <= v["d"] / 2 + w2 + EPS, da, db, False))
        for p in self._near(self.gp, *box):
            if p["net"] == net and layer in p["layers"]:
                ha, hb = p["geom"].distance(Point(a)) <= w2 + EPS, p["geom"].distance(Point(b)) <= w2 + EPS
                hits.append((ha, hb, math.dist(a, (p["x"], p["y"])), math.dist(b, (p["x"], p["y"])), False))
        z = self.zone.get((net, layer))
        if z is not None:
            da, db = z.distance(Point(a)), z.distance(Point(b))
            hits.append((da <= w2 + EPS, db <= w2 + EPS, da, db, True))
        start = end = 0
        for hs, he, da, db, is_zone in hits:
            if hs and he:
                if is_zone:
                    return False          # both ends in a zone: redundant maybe, not dangling
                if da < db:
                    start += 1
                else:
                    end += 1
            elif hs:
                start += 1
            elif he:
                end += 1
            if start and end:
                return False
        return True

    def via_layers(self, v):
        """The copper layers on which via v touches copper of its net."""
        got, r, net = set(), v["d"] / 2, v["net"]
        for o in self.segs_near(v["x"], v["y"], r + 0.1):     # KiCad 10 connects copper shapes that overlap
            if o["net"] == net and o["layer"] in v["layers"]:
                if _d_pt_seg(v["x"], v["y"], o["x1"], o["y1"], o["x2"], o["y2"]) <= o["w"] / 2 + r + EPS:
                    got.add(o["layer"])
        for p in self.pads_near(v["x"], v["y"], r + 0.1):
            if p["net"] == net and p["layers"] & v["layers"] and p["geom"].distance(Point(v["x"], v["y"])) <= r + EPS:
                got |= p["layers"] & v["layers"]
        for layer in v["layers"]:
            z = self.zone.get((net, layer))
            if z is not None and z.distance(Point(v["x"], v["y"])) <= r + EPS:
                got.add(layer)
        return got

    # ------------------------------------------------------------------ geometry
    def ends_at(self, x, y, layer, net, but=()):
        """Track ends of one net and layer at a point: [(track, 0 = start | 1 = end)]."""
        k = _key(x, y)
        out = []
        for o in self.segs_near(x, y, 0.01):
            if o["net"] != net or o["layer"] != layer or any(o is b for b in but):
                continue
            if _key(o["x1"], o["y1"]) == k:
                out.append((o, 0))
            elif _key(o["x2"], o["y2"]) == k:
                out.append((o, 1))
        return out

    def via_at(self, x, y, net=None):
        return [v for v in self.vias_near(x, y, 1) if (net is None or v["net"] == net)
                and math.hypot(v["x"] - x, v["y"] - y) <= v["d"] / 2 + EPS]

    def pads_at(self, x, y, layer, net=None):
        return [p for p in self.pads_near(x, y, 0.01) if layer in p["layers"] and (net is None or p["net"] == net)
                and p["geom"].distance(Point(x, y)) <= EPS]

    def node_busy(self, x, y, layer, net, pair):
        """True when anything but the two tracks in pair connects at (x, y): a via, a pad or another track."""
        if self.via_at(x, y, net) or self.pads_at(x, y, layer, net):
            return True
        for o in self.segs_near(x, y, 2):
            if o["net"] == net and o["layer"] == layer and not any(o is p for p in pair):
                if _d_pt_seg(x, y, o["x1"], o["y1"], o["x2"], o["y2"]) <= (o["w"] + pair[0]["w"]) / 2 + EPS:
                    return True
        return False

    # ------------------------------------------------------------------ clearance
    def _others(self, layer, net, x0, y0, x1, y1):
        m = 2.0
        for o in self._near(self.gs, x0 - m, y0 - m, x1 + m, y1 + m):
            if o["layer"] == layer and o["net"] != net:
                yield o["net"], LineString([(o["x1"], o["y1"]), (o["x2"], o["y2"])]), o["w"] / 2
        for v in self._near(self.gv, x0 - m, y0 - m, x1 + m, y1 + m):
            if layer in v["layers"] and v["net"] != net:
                yield v["net"], Point(v["x"], v["y"]), v["d"] / 2
        for p in self._near(self.gp, x0 - m, y0 - m, x1 + m, y1 + m):
            if layer in p["layers"] and p["net"] != net:
                yield p["net"], p["geom"], 0.0

    def no_worse(self, layer, net, old, new):
        """old, new: [(x1, y1, x2, y2, w)] of one net on one layer. True when no other-net copper comes closer
        to new than the clearance, unless old was already at least as close to it."""
        lines = lambda ss: [(LineString([(a, b), (c, d)]) if (a, b) != (c, d) else Point(a, b), w / 2) for a, b, c, d, w in ss]
        o_l, n_l = lines(old), lines(new)
        xs = [v for s in old + new for v in (s[0], s[2])]
        ys = [v for s in old + new for v in (s[1], s[3])]
        for onet, g, r in self._others(layer, net, min(xs), min(ys), max(xs), max(ys)):
            need = max(self.clearance(net), self.clearance(onet))
            gap_new = min(g.distance(ln) - r - w for ln, w in n_l)
            if gap_new >= need - EPS:
                continue
            gap_old = min(g.distance(ln) - r - w for ln, w in o_l)
            if gap_new < gap_old - EPS:
                return False
        return True


# ================================================================================================ steps
def null_segments(m, rep):
    for s in m.segs:
        if s["alive"] and not s["locked"] and math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"]) <= 1e-6:
            s["alive"] = False
            rep["null_segments"].append((s["net"], s["layer"], s["x1"], s["y1"]))


def duplicate_vias(m, rep):
    seen = {}
    for v in sorted(m.vias, key=lambda v: not v["locked"]):
        if not v["alive"]:
            continue
        k = (v["net"], _key(v["x"], v["y"]))
        if k in seen and not v["locked"]:
            v["alive"] = False
            rep["duplicate_vias"].append((v["net"], v["x"], v["y"]))
        else:
            seen.setdefault(k, v)


def dangling(m, rep, tracks=True, vias=True):
    while True:
        m.index()
        gone = []
        if tracks:
            gone += [s for s in m.segs if s["alive"] and not s["locked"] and m.track_dangling(s)]
        if vias:
            gone += [v for v in m.vias if v["alive"] and not v["locked"] and v["net"] and len(m.via_layers(v)) < 2]
        if not gone:
            return
        for it in gone:
            it["alive"] = False
            if "x1" in it:
                rep["dangling_tracks"].append((it["net"], it["layer"], it["x1"], it["y1"], it["x2"], it["y2"]))
            else:
                rep["dangling_vias"].append((it["net"], it["x"], it["y"]))


def merge(m, rep):
    while True:
        m.index()
        done = 0
        for s in m.segs:
            if not s["alive"] or s["locked"]:
                continue
            for end in (0, 1):
                x, y = (s["x1"], s["y1"]) if end == 0 else (s["x2"], s["y2"])
                at = m.ends_at(x, y, s["layer"], s["net"], but=(s,))
                if len(at) != 1:
                    continue
                o, oe = at[0]
                if o["locked"] or abs(o["w"] - s["w"]) > 1e-9 or m.node_busy(x, y, s["layer"], s["net"], (s, o)):
                    continue
                far_s = (s["x2"], s["y2"]) if end == 0 else (s["x1"], s["y1"])
                far_o = (o["x2"], o["y2"]) if oe == 0 else (o["x1"], o["y1"])
                a, b = (far_s[0] - x, far_s[1] - y), (far_o[0] - x, far_o[1] - y)
                if abs(_cross(_unit(a), _unit(b))) > 1e-6 or a[0] * b[0] + a[1] * b[1] >= 0:
                    continue
                s.update(x1=far_s[0], y1=far_s[1], x2=far_o[0], y2=far_o[1], moved=True)
                o["alive"] = False
                rep["merged"].append((s["net"], s["layer"], x, y))
                done += 1
                break
            if done:
                break               # the index is stale: rebuild it
        if not done:
            return


def _jogs(m):
    """Tracks the check gate counts as jogs: interior, shorter than JOG_MM, one track on each end, and those two
    parallel and pointing away from each other (a Z-step)."""
    out = []
    for j in m.segs:
        if not j["alive"] or j.get("arc"):
            continue
        L = math.hypot(j["x2"] - j["x1"], j["y2"] - j["y1"])
        if L <= 1e-6 or L >= JOG_MM:
            continue
        ends = [(j["x1"], j["y1"]), (j["x2"], j["y2"])]
        if any(m.via_at(x, y) or m.pads_at(x, y, j["layer"]) for x, y in ends):
            continue
        nb = [m.ends_at(x, y, j["layer"], j["net"], but=(j,)) for x, y in ends]
        if any(len(n) != 1 for n in nb):
            continue
        dirs = []
        for (o, oe), (x, y) in zip((nb[0][0], nb[1][0]), ends):
            far = (o["x2"], o["y2"]) if oe == 0 else (o["x1"], o["y1"])
            dirs.append(_unit((far[0] - x, far[1] - y)))
        if abs(_cross(*dirs)) <= 1e-3 and dirs[0][0] * dirs[1][0] + dirs[0][1] * dirs[1][1] < 0:
            out.append((j, nb[0][0], nb[1][0]))
    return out


def _straighten(m, j, a, b):
    """Move run a (one neighbour of jog j) onto the line of run b (the other). Returns (changes, kind) or a
    reason string."""
    (oa, ea), (ob, eb) = a, b
    if j["locked"] or oa["locked"] or ob["locked"]:
        return "locked"
    if abs(oa["w"] - ob["w"]) > 1e-9:
        return "widths differ"
    ja = (oa["x1"], oa["y1"]) if ea == 0 else (oa["x2"], oa["y2"])
    jb = (ob["x1"], ob["y1"]) if eb == 0 else (ob["x2"], ob["y2"])
    pa = (oa["x2"], oa["y2"]) if ea == 0 else (oa["x1"], oa["y1"])
    pb = (ob["x2"], ob["y2"]) if eb == 0 else (ob["x1"], ob["y1"])
    u = _unit((pb[0] - jb[0], pb[1] - jb[1]))
    t = (jb[0] - ja[0]) * u[0] + (jb[1] - ja[1]) * u[1]
    delta = (jb[0] - ja[0] - t * u[0], jb[1] - ja[1] - t * u[1])
    layer, net = oa["layer"], oa["net"]
    corner = None
    if m.via_at(*pa, net):
        return "run ends on a via"
    pads = m.pads_at(*pa, layer, net)
    if pads:
        new_pa = (pa[0] + delta[0], pa[1] + delta[1])
        if not any(p["geom"].distance(Point(new_pa)) <= EPS for p in pads):
            return "the run's end would leave its pad"
        kind = "pad"
    else:
        others = m.ends_at(*pa, layer, net, but=(oa,))
        if not others:
            new_pa, kind = (pa[0] + delta[0], pa[1] + delta[1]), "free"
        elif len(others) == 1 and not others[0][0]["locked"]:
            oc, ec = others[0]
            pc = (oc["x2"], oc["y2"]) if ec == 0 else (oc["x1"], oc["y1"])
            v = _unit((pa[0] - pc[0], pa[1] - pc[1]))
            den = _cross(v, u)
            if abs(den) < 1e-9:
                return "corner is straight"
            q = (pa[0] + delta[0] - pc[0], pa[1] + delta[1] - pc[1])
            tt = _cross(q, u) / den
            far_pc_terminal = m.via_at(*pc, net) or m.pads_at(*pc, layer, net)
            if tt < (MIN_SLIDE if far_pc_terminal else JOG_MM):
                return "the corner track would get too short"
            new_pa, kind = (pc[0] + tt * v[0], pc[1] + tt * v[1]), "corner"
            corner = (oc, ec, pc, new_pa)
        else:
            return "the run's end is a junction"
    if (pb[0] - new_pa[0]) * u[0] + (pb[1] - new_pa[1]) * u[1] <= JOG_MM:
        return "the runs overlap"
    old = [(oa["x1"], oa["y1"], oa["x2"], oa["y2"], oa["w"]), (j["x1"], j["y1"], j["x2"], j["y2"], j["w"]),
           (ob["x1"], ob["y1"], ob["x2"], ob["y2"], ob["w"])]
    new = [(new_pa[0], new_pa[1], pb[0], pb[1], oa["w"])]
    if corner:
        oc, ec, pc, x = corner
        old.append((oc["x1"], oc["y1"], oc["x2"], oc["y2"], oc["w"]))
        new.append((pc[0], pc[1], x[0], x[1], oc["w"]))
    if not m.no_worse(layer, net, old, new):
        return "clearance"
    return (oa, new_pa, pb, ob, corner), kind


def jogs(m, rep):
    rank = {"corner": 0, "free": 1, "pad": 2}
    failed, tried = {}, set()
    for _ in range(len(m.segs) + 1):
        m.index()
        fixed = False
        for j, a, b in _jogs(m):
            key = tuple(round(v, 6) for s in (j, a[0], b[0]) for v in (s["x1"], s["y1"], s["x2"], s["y2"]))
            if key in tried:
                continue
            tries, why = [], []
            for x, y in ((a, b), (b, a)):
                r = _straighten(m, j, x, y)
                if isinstance(r, str):
                    why.append(r)
                else:
                    moved = math.hypot(x[0]["x2"] - x[0]["x1"], x[0]["y2"] - x[0]["y1"])
                    tries.append((rank[r[1]], moved, r))
            if not tries:
                failed[id(j)] = (j["net"], j["layer"], j["x1"], j["y1"], "; ".join(sorted(set(why))))
                tried.add(key)
                continue
            (oa, new_pa, pb, ob, corner), kind = min(tries, key=lambda t: t[:2])[2]
            oa.update(x1=new_pa[0], y1=new_pa[1], x2=pb[0], y2=pb[1], moved=True)
            ob["alive"] = j["alive"] = False
            if corner:
                oc, ec, pc, x = corner
                oc.update(x1=pc[0], y1=pc[1], x2=x[0], y2=x[1], moved=True)
            rep["jogs_fixed"].append((j["net"], j["layer"], j["x1"], j["y1"], kind))
            failed.pop(id(j), None)
            fixed = True
            break                   # the index and the node map are stale: start again
        if not fixed:
            break
    rep["jogs_left"] = list(failed.values())


# ================================================================================================ write
def _write(m):
    edits = []
    for s in m.segs:
        a, e = s["span"]
        if not s["alive"]:
            edits.append(_delete(m.text, a, e))
        elif s["moved"]:
            node = m.text[a:e]
            node = re.sub(r"\(start [^()]*\)", f"(start {_num(s['x1'])} {_num(s['y1'])})", node, count=1)
            node = re.sub(r"\(end [^()]*\)", f"(end {_num(s['x2'])} {_num(s['y2'])})", node, count=1)
            edits.append((a, e, node))
    for v in m.vias:
        if not v["alive"]:
            edits.append(_delete(m.text, *v["span"]))
    text = m.text
    for a, e, new in sorted(edits, reverse=True):
        text = text[:a] + new + text[e:]
    return text


def _delete(text, a, e):
    """The whole lines of a block, when it stands on lines of its own; else just the block."""
    ls = text.rfind("\n", 0, a) + 1
    le = text.find("\n", e)
    le = len(text) if le < 0 else le + 1
    if text[ls:a].strip() == "" and text[e:le].strip() == "":
        return (ls, le, "")
    return (a, e, "")


def run(text, pro_path=None, skip=()):
    """(new text, report) after the clean-up; skip: names from KINDS."""
    m = Model(text, pro_path)
    rep = defaultdict(list)
    if "tracks" not in skip:
        null_segments(m, rep)
    if "vias" not in skip:
        duplicate_vias(m, rep)
    if "tracks" not in skip or "vias" not in skip:
        dangling(m, rep, tracks="tracks" not in skip, vias="vias" not in skip)
    if "merge" not in skip:
        merge(m, rep)
    if "jogs" not in skip:
        jogs(m, rep)
        if "merge" not in skip:
            merge(m, rep)
    return _write(m), dict(rep)


def changes(rep):
    return sum(len(v) for k, v in rep.items() if k != "jogs_left")


def summary(rep, limit=10):
    lines = []
    names = [("null_segments", "zero-length tracks deleted"), ("duplicate_vias", "duplicate vias deleted"),
             ("dangling_tracks", "dangling tracks deleted"), ("dangling_vias", "dangling vias deleted"),
             ("merged", "collinear joints merged"), ("jogs_fixed", "jogs straightened"),
             ("jogs_left", "jogs left as they are")]
    for k, title in names:
        rows = rep.get(k, [])
        if not rows:
            continue
        lines.append(f"{len(rows)} {title}")
        for r in rows[:limit]:
            lines.append("    " + ", ".join(f"{v:.3f}" if isinstance(v, float) else str(v) for v in r))
        if len(rows) > limit:
            lines.append(f"    ... {len(rows) - limit} more")
    return lines or ["nothing to clean up"]
