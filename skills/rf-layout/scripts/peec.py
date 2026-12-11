#!/usr/bin/env python3
"""A partial-element (PEEC) filament solver for flat copper: R + j w L of a printed coil with copper round it.

Use it to see what pours, planes, a battery or a metal part near a printed coil (NFC, wireless charging) do to the
coil's inductance and Q, before layout or a respin. It makes the same model as FastHenry: magnetoquasistatic, every
conductor a set of straight bars, every bar a set of filaments with uniform current, the filaments tied by Kirchhoff's
laws. A copper sheet is a grid of bars along x and along y. Nothing is grounded: a floating body gets its own loops.
No capacitance: valid while the copper is much shorter than a wavelength (13.56 MHz: 22 m in air).

    net = peec.Network()
    nodes = [net.node(("coil", k)) for k in range(len(points))]
    net.track(points, z=0.0, width=0.4, thickness=0.035, nodes=nodes, shares=(1, 2, 1))
    net.port(nodes[0], nodes[-1])
    net.sheet(mask, cell=1.0, z=-1.5, thickness=0.035, name="plane")    # a boolean raster of a pour
    z = net.solve(13.56e6)                                              # port impedance matrix, ohm
    L, R = z[0, 0].imag / (2 * pi * f), z[0, 0].real

Partial inductances, L in H with lengths in mm:

- Parallel bars closer than NEAR times their size: the closed form for two zero-thickness tapes in parallel planes
  (A. E. Ruehli, IBM J. Res. Develop. 16(5), 1972; C. Hoer and C. Love, J. Res. NBS 69C(2), 1965):
  L = mu0 / (4 pi w1 w2) * sum of +/- f(a, b, z) over the four differences a of the tapes' edges across and the four
  differences b of their ends along, f = (b2 - z2) / 2 * a * asinh(a / sqrt(b2 + z2)) + (a2 - z2) / 2 * b *
  asinh(b / sqrt(a2 + z2)) - (a2 + b2 - 2 z2) * r / 6 - a b z atan(a b / (r z)), r2 = a2 + b2 + z2.
  A bar's own inductance takes the width w + t: a w x t rectangle and a tape of that width have the same geometric
  mean distance, 0.2235 (w + t) (F. W. Grover, Inductance Calculations, 1946, ch. 3). So do two bars in one line: a
  straight bar cut in two keeps its inductance.
- Every other pair, at any angle: the Neumann integral of the two centre lines, mu0 / (4 pi) * cos(angle) *
  integral over the shorter line of ln((Ra + Rb + l) / (Ra + Rb - l)), Ra and Rb the distances to the longer one's
  ends (the inner integral in closed form, the outer one by Gauss-Legendre, more points for closer pairs). Lines at
  right angles have none. Where one bar carries on from the last at a bend of under 30 degrees, the centre lines touch
  and overstate the value; the difference between two tapes and two lines in the straightened position is added.
- Bars of sheets on one lattice: a table by the bars' offsets in cells, from the tape formula.

Network: loop analysis. A breadth-first spanning forest gives one loop per branch that is not in it. Each port is a
voltage source in a loop of its own. Zm = M (R + j w L) M', the ports' admittance comes from one solve, Z is its
inverse. An open port carries no current, so Z[0, 0] is the first port's impedance with the others open.

A track is split across its width into strips that share their end nodes: the current crosses between the strips at
every node for nothing. This is right where the strips run alike from node to node (Network.track).

The known-answer tests are in test_rf.py: coaxial rings (Maxwell), a ring's self-inductance, a shorted ring, a
ring over a plane (its image) and a rectangle (Rosa 1908).
"""

import collections
import math

import numpy as np
from scipy import sparse

MU0 = 4e-7 * math.pi
SIGMA_CU = 5.8e7
NEAR = 15.0
GAUSS = ((6.0, 2), (2.5, 4), (1.2, 8), (0.0, 24))
CHUNK = 1_500_000
PARALLEL = 1e-9
JOINT_SIN = 0.5
JOINT_GAP = 1.5
THIN = 1e-4
IN_LINE = 1e-6
BEND = 30.0
TINY = 1e-12


def _f(a, b, z):
    r = np.sqrt(a * a + b * b + z * z)
    pa, pb = np.sqrt(a * a + z * z), np.sqrt(b * b + z * z)
    with np.errstate(divide="ignore", invalid="ignore"):
        first = np.where(pb > 0, (b * b - z * z) / 2 * a * np.arcsinh(a / pb), 0.0)
        second = np.where(pa > 0, (a * a - z * z) / 2 * b * np.arcsinh(b / pa), 0.0)
        last = np.where(z != 0, a * b * z * np.arctan(a * b / (r * z)), 0.0)
    return first + second - (a * a + b * b - 2 * z * z) * r / 6 - last


def tape(across, along, l1, l2, w1, w2, z):
    """Mutual partial inductance, H, of two parallel tapes (mm): the second one's centre line is `across` beside the
    first one's and starts `along` past its start; z is the distance between their planes."""
    across, along, l1, l2, w1, w2, z = (np.asarray(v, dtype=np.longdouble) for v in (across, along, l1, l2, w1, w2, z))
    total = 0.0
    for a, sa in ((w1 / 2 - across + w2 / 2, 1), (w1 / 2 - across - w2 / 2, -1),
                  (-w1 / 2 - across + w2 / 2, -1), (-w1 / 2 - across - w2 / 2, 1)):
        for b, sb in ((l1 - along, 1), (l1 - along - l2, -1), (-along, -1), (-along - l2, 1)):
            total = total + sa * sb * _f(a, b, z)
    return np.asarray(MU0 / (4 * math.pi) * total / (w1 * w2) * 1e-3, dtype=float)


def lines(p0, u, length, a, b, l2, dz, cos, points):
    """Mutual partial inductance, H, of centre lines (mm): the first from p0 along u, the second from a to b."""
    nodes, weights = np.polynomial.legendre.leggauss(points)
    total = np.zeros(len(length))
    dz2 = dz * dz
    for x, w in zip(nodes, weights):
        s = length * (1 + x) / 2
        px, py = p0[:, 0] + s * u[:, 0], p0[:, 1] + s * u[:, 1]
        ra = np.sqrt((px - a[:, 0]) ** 2 + (py - a[:, 1]) ** 2 + dz2)
        rb = np.sqrt((px - b[:, 0]) ** 2 + (py - b[:, 1]) ** 2 + dz2)
        total += w * np.log((ra + rb + l2) / np.maximum(ra + rb - l2, TINY))
    return MU0 / (4 * math.pi) * cos * total * length / 2 * 1e-3


class Network:
    """Bars, sheets, lumped branches and ports. Lengths in mm, conductivity in S/m."""

    def __init__(self):
        self.keys = {}
        self.bars = []
        self.sheets = []
        self.lumped = []
        self.ports = []

    def node(self, key):
        return self.keys.setdefault(key, len(self.keys))

    def bar(self, start, end, z, width, thickness, n0, n1, sigma=SIGMA_CU):
        self.bars.append((start[0], start[1], end[0], end[1], z, width, thickness, sigma, n0, n1))

    def track(self, points, z, width, thickness, nodes, shares=(1.0,), sigma=SIGMA_CU):
        """A polyline of bars, each split across its width into strips of the given shares.

        At a bend of under BEND degrees the strips are mitred: the strips of an arc's chords are concentric, the inner
        ones shorter, as in the copper. At a sharper corner each piece's strips end square. Mitred there, they would
        be insulated strands of unequal length from node to node, and the current would follow the short one; in solid
        copper the current crosses between the strips within a track width of the corner."""
        points = np.asarray(points, dtype=float)
        step = np.diff(points, axis=0)
        unit = step / np.linalg.norm(step, axis=1)[:, None]
        normal = np.stack([-unit[:, 1], unit[:, 0]], axis=1)
        first, last = normal.copy(), normal.copy()
        dot = np.sum(normal[:-1] * normal[1:], axis=1)
        gentle = dot > math.cos(math.radians(BEND))
        mitre = (normal[:-1] + normal[1:]) / (1 + np.where(gentle, dot, 1.0))[:, None]
        last[:-1][gentle] = mitre[gentle]
        first[1:][gentle] = mitre[gentle]
        shares = np.asarray(shares, dtype=float) / sum(shares)
        edges = np.concatenate([[0.0], np.cumsum(shares)]) - 0.5
        for share, low, high in zip(shares, edges[:-1], edges[1:]):
            offset = (low + high) / 2 * width
            for k in range(len(step)):
                self.bar(points[k] + offset * first[k], points[k + 1] + offset * last[k], z, share * width, thickness,
                         nodes[k], nodes[k + 1], sigma)

    def sheet(self, mask, cell, z, thickness, name, sigma=SIGMA_CU):
        """A copper sheet as a grid of bars one cell wide: mask[iy, ix] says which lattice points (ix, iy) * cell
        are copper. Points that no loop can pass through are dropped. Returns the number of bars."""
        mask = np.array(mask, dtype=bool)
        while True:
            pad = np.pad(mask, 1)
            degree = (pad[1:-1, :-2].astype(int) + pad[1:-1, 2:] + pad[:-2, 1:-1] + pad[2:, 1:-1]) * mask
            loose = mask & (degree < 2)
            if not loose.any():
                break
            mask &= ~loose
        first = len(self.bars)
        iy, ix = np.nonzero(mask[:, :-1] & mask[:, 1:])
        jy, jx = np.nonzero(mask[:-1, :] & mask[1:, :])
        for y, x in zip(iy, ix):
            self.bar((x * cell, y * cell), ((x + 1) * cell, y * cell), z, cell, thickness,
                     self.node((name, x, y)), self.node((name, x + 1, y)), sigma)
        for y, x in zip(jy, jx):
            self.bar((x * cell, y * cell), (x * cell, (y + 1) * cell), z, cell, thickness,
                     self.node((name, x, y)), self.node((name, x, y + 1)), sigma)
        count = len(self.bars) - first
        if count:
            index = np.arange(first, first + count)
            self.sheets.append({"cell": cell, "z": z, "t": thickness, "x": index[:len(ix)], "y": index[len(ix):],
                                "xi": np.stack([ix, iy], axis=1), "yi": np.stack([jy, jx], axis=1)})
        return count

    def branch(self, n0, n1, resistance, inductance):
        self.lumped.append((n0, n1, resistance, inductance))

    def port(self, plus, minus):
        self.ports.append((minus, plus))

    def _arrays(self):
        bars = np.array(self.bars, dtype=float).reshape(-1, 10)
        self.p0, self.p1, self.z = bars[:, 0:2], bars[:, 2:4], bars[:, 4]
        self.w, self.t, self.sigma = bars[:, 5], bars[:, 6], bars[:, 7]
        step = self.p1 - self.p0
        self.span = np.linalg.norm(step, axis=1)
        self.u = step / self.span[:, None]
        self.mid = (self.p0 + self.p1) / 2
        return bars[:, 8].astype(int), bars[:, 9].astype(int)

    def _block(self, rows, cols):
        """Partial inductances of bars `rows` against bars `cols`, by the formulas."""
        out = np.zeros((len(rows), len(cols)))
        step = max(1, CHUNK // max(1, len(cols)))
        for start in range(0, len(rows), step):
            out[start:start + step] = self._chunk(rows[start:start + step], cols)
        return out

    def _chunk(self, rows, cols):
        u, v = self.u[rows], self.u[cols]
        cos = u[:, None, 0] * v[None, :, 0] + u[:, None, 1] * v[None, :, 1]
        sin = u[:, None, 0] * v[None, :, 1] - u[:, None, 1] * v[None, :, 0]
        dx = self.mid[cols, 0][None, :] - self.mid[rows, 0][:, None]
        dy = self.mid[cols, 1][None, :] - self.mid[rows, 1][:, None]
        dz = self.z[cols][None, :] - self.z[rows][:, None]
        distance = np.sqrt(dx * dx + dy * dy + dz * dz)
        length = np.maximum(self.span[rows][:, None], self.span[cols][None, :])
        size = np.maximum(length, np.maximum(self.w[rows][:, None], self.w[cols][None, :]))
        close = (np.abs(sin) < PARALLEL) & (distance < NEAR * size)
        out = np.zeros(cos.shape)
        r, c = np.nonzero(close)
        if len(r):
            i, j = rows[r], cols[c]
            across = dx[r, c] * -self.u[i, 1] + dy[r, c] * self.u[i, 0]
            ends = [np.sum((p[j] - self.p0[i]) * self.u[i], axis=1) for p in (self.p0, self.p1)]
            in_line = (np.abs(across) < IN_LINE) & (dz[r, c] == 0)
            w1, w2 = self.w[i] + in_line * self.t[i], self.w[j] + in_line * self.t[j]
            value = tape(across, np.minimum(*ends), self.span[i], self.span[j], w1, w2, dz[r, c])
            out[r, c] = np.sign(cos[r, c]) * value
        rest = ~close & (np.abs(cos) > 1e-12)
        swap = self.span[rows][:, None] > self.span[cols][None, :]
        ratio = self._reach(rows, cols, swap, dz) / np.minimum(self.span[rows][:, None], self.span[cols][None, :])
        high = np.inf
        for low, points in GAUSS:
            r, c = np.nonzero(rest & (ratio >= low) & (ratio < high))
            high = low
            if len(r):
                i, j = np.where(swap[r, c], cols[c], rows[r]), np.where(swap[r, c], rows[r], cols[c])
                out[r, c] = lines(self.p0[i], self.u[i], self.span[i], self.p0[j], self.p1[j], self.span[j], dz[r, c],
                                  cos[r, c], points)
        r, c = np.nonzero(rest & (ratio < GAUSS[-2][0]) & (dz == 0) & (np.abs(sin) < JOINT_SIN))
        if len(r):
            out[r, c] += cos[r, c] * self._joint(rows[r], cols[c])
        return out

    def _reach(self, rows, cols, swap, dz):
        """From the middle of each pair's shorter bar to the nearest point of its longer bar."""
        out = np.empty(swap.shape)
        for short, long, flip in ((rows, cols, False), (cols, rows, True)):
            mid = self.mid[short][:, None, :] if not flip else self.mid[short][None, :, :]
            start = self.p0[long][None, :, :] if not flip else self.p0[long][:, None, :]
            unit = self.u[long][None, :, :] if not flip else self.u[long][:, None, :]
            span = self.span[long][None, :] if not flip else self.span[long][:, None]
            along = np.clip(np.sum((mid - start) * unit, axis=2), 0.0, span)
            gap = np.sqrt(np.sum((mid - start - along[..., None] * unit) ** 2, axis=2) + dz * dz)
            out = np.where(swap == flip, gap, out)
        return out

    def _joint(self, i, j):
        """What the width takes off the centre-line value where bar j carries on from bar i, end to end."""
        gaps = np.stack([np.linalg.norm(a - b, axis=1) for a in (self.p0[i], self.p1[i])
                         for b in (self.p0[j], self.p1[j])])
        nearest = np.argmin(gaps, axis=0)
        gap = gaps[nearest, np.arange(len(i))]
        from_end = nearest >= 2
        rel = np.where((nearest % 2 == 0)[:, None], self.p0[j], self.p1[j]) - self.p0[i]
        along = np.sum(rel * self.u[i], axis=1)
        across = rel[:, 1] * self.u[i, 0] - rel[:, 0] * self.u[i, 1]
        centre = np.sum((self.mid[j] - self.p0[i]) * self.u[i], axis=1)
        beyond = np.where(from_end, centre > self.span[i], centre < 0)
        use = beyond & (gap < JOINT_GAP * np.maximum(self.w[i], self.w[j]))
        touch = gap < 1e-6
        start = np.where(from_end, along, along - self.span[j])
        w1, w2 = self.w[i] + touch * self.t[i], self.w[j] + touch * self.t[j]
        wide = tape(across, start, self.span[i], self.span[j], w1, w2, 0.0)
        thin = tape(across, start, self.span[i], self.span[j], THIN, THIN, 0.0)
        return np.where(use, wide - thin, 0.0)

    def _table(self, first, second):
        """Partial inductances between the bars of two sheets on one lattice, by offsets in cells."""
        cell, dz = first["cell"], second["z"] - first["z"]
        own = first is second
        for way, other in (("x", "y"), ("y", "x")):
            a, b = first[way + "i"], second[way + "i"]
            if not len(a) or not len(b):
                continue
            along = np.abs(a[:, None, 0] - b[None, :, 0])
            across = np.abs(a[:, None, 1] - b[None, :, 1])
            na, nb = along.max() + 1, across.max() + 1
            grid_b, grid_a = np.meshgrid(np.arange(nb), np.arange(na))
            table = tape(grid_b * cell, grid_a * cell, cell, cell, cell, cell, dz)
            if own:
                table[0, 0] = tape(0.0, 0.0, cell, cell, cell + first["t"], cell + first["t"], 0.0)
            self.L[np.ix_(first[way], second[way])] = table[along, across]
            if not own:
                self.L[np.ix_(second[way], first[way])] = table[along, across].T

    def inductances(self):
        """The partial-inductance matrix of all bars, H."""
        count = len(self.bars)
        self.L = np.zeros((count, count))
        in_sheet = np.zeros(count, dtype=bool)
        for sheet in self.sheets:
            in_sheet[sheet["x"]] = in_sheet[sheet["y"]] = True
        free = np.nonzero(~in_sheet)[0]
        if len(free):
            self.L[np.ix_(free, free)] = self._block(free, free)
        for n, first in enumerate(self.sheets):
            mine = np.concatenate([first["x"], first["y"]])
            if len(free):
                block = self._block(free, mine)
                self.L[np.ix_(free, mine)] = block
                self.L[np.ix_(mine, free)] = block.T
            for second in self.sheets[n:]:
                if second["cell"] == first["cell"]:
                    self._table(first, second)
                elif second is not first:
                    theirs = np.concatenate([second["x"], second["y"]])
                    block = self._block(mine, theirs)
                    self.L[np.ix_(mine, theirs)] = block
                    self.L[np.ix_(theirs, mine)] = block.T
        self.L = (self.L + self.L.T) / 2
        return self.L

    def _loops(self, tails, heads, sources):
        """The loop matrix (loops x branches) from a breadth-first spanning forest that holds no source."""
        nodes, branches = len(self.keys), len(tails)
        usable = np.nonzero(~sources)[0]
        ends = np.concatenate([tails[usable], heads[usable]])
        others = np.concatenate([heads[usable], tails[usable]])
        ids = np.concatenate([usable, usable])
        order = np.argsort(ends, kind="stable")
        others, ids = others[order], ids[order]
        starts = np.searchsorted(ends[order], np.arange(nodes + 1))
        parent = np.full(nodes, -1)
        via = np.full(nodes, -1)
        depth = np.zeros(nodes, dtype=int)
        seen = np.zeros(nodes, dtype=bool)
        in_tree = np.zeros(branches, dtype=bool)
        for root in range(nodes):
            if seen[root]:
                continue
            seen[root] = True
            queue = collections.deque([root])
            while queue:
                here = queue.popleft()
                for k in range(starts[here], starts[here + 1]):
                    there = others[k]
                    if not seen[there]:
                        seen[there] = True
                        parent[there], via[there], depth[there] = here, ids[k], depth[here] + 1
                        in_tree[ids[k]] = True
                        queue.append(there)
        row, col, value, loop_of = [], [], [], {}
        parent, via, depth, tails, heads = (v.tolist() for v in (parent, via, depth, tails, heads))
        for chord in np.nonzero(~in_tree)[0].tolist():
            n = len(loop_of)
            loop_of[chord] = n
            row.append(n), col.append(chord), value.append(1.0)
            up, down = heads[chord], tails[chord]
            while up != down:
                if depth[up] >= depth[down]:
                    if parent[up] < 0:
                        raise ValueError("a port's two nodes are not joined by copper")
                    row.append(n), col.append(via[up]), value.append(1.0 if tails[via[up]] == up else -1.0)
                    up = parent[up]
                else:
                    if parent[down] < 0:
                        raise ValueError("a port's two nodes are not joined by copper")
                    row.append(n), col.append(via[down]), value.append(1.0 if heads[via[down]] == down else -1.0)
                    down = parent[down]
        matrix = sparse.csr_matrix((value, (row, col)), shape=(len(loop_of), branches))
        return matrix, loop_of

    def solve(self, frequency):
        """The ports' impedance matrix, ohm, at `frequency`; also keeps the counts in self.size."""
        n0, n1 = self._arrays()
        bars, lumped, ports = len(self.bars), len(self.lumped), len(self.ports)
        tails = np.concatenate([n0, [b[0] for b in self.lumped], [p[0] for p in self.ports]]).astype(int)
        heads = np.concatenate([n1, [b[1] for b in self.lumped], [p[1] for p in self.ports]]).astype(int)
        sources = np.zeros(len(tails), dtype=bool)
        sources[bars + lumped:] = True
        loops, loop_of = self._loops(tails, heads, sources)
        omega = 2 * math.pi * frequency
        resistance = np.concatenate([self.span * 1e-3 / (self.sigma * self.w * 1e-3 * self.t * 1e-3),
                                     [b[2] for b in self.lumped], np.zeros(ports)])
        own = np.concatenate([np.zeros(bars), [b[3] for b in self.lumped], np.zeros(ports)])
        inductance = self.inductances()
        on_bars = loops[:, :bars]
        mutual = on_bars @ inductance
        del self.L, inductance
        mutual = (on_bars @ mutual.T).T
        zm = (loops @ sparse.diags(resistance + 1j * omega * own) @ loops.T).toarray() + 1j * omega * mutual
        del mutual
        drive = np.zeros((zm.shape[0], ports), dtype=complex)
        for k in range(ports):
            drive[loop_of[bars + lumped + k], k] = 1.0
        current = np.linalg.solve(zm, drive)
        admittance = np.array([[current[loop_of[bars + lumped + q], p] for p in range(ports)] for q in range(ports)])
        self.size = {"bars": bars, "nodes": len(self.keys), "loops": zm.shape[0]}
        self.currents = loops.T @ current
        return np.linalg.inv(admittance)
