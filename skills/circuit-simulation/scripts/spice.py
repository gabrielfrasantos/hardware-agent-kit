#!/usr/bin/env python3
"""ngspice batch driver and loop-gain helpers for a simulation suite (§2).

    import spice
    out = spice.run("divider", netlist, ["v(out)"], "op", work="simulation/work")
    out = spice.run("loop", netlist, ["v(a)", "v(b)"], "ac dec 50 10 10meg", work="simulation/work",
                    models="simulation/models", pspice=True)
    m = spice.margins(out["x"], loop_gain)  # crossover Hz, phase margin deg, gain margin dB

run() writes <work>/<name>/circuit.cir with a .control block (wrdata of the vectors), runs `ngspice -b` there and
returns {"x": scale, vector: array}. AC vectors come back complex. With models=<folder>, every *.lib in
it is included. pspice=True writes a .spiceinit with
`set ngbehavior=ps` for PSpice vendor models (SKILL.md §4, [NG §12.11]). include() writes .include lines for
model files. read_wrdata() parses the file alone. margins() reads a loop gain sampled over frequency.
"""

import re
import subprocess
from pathlib import Path

import numpy as np


def include(models, *names):
    return "".join(f'.include "{Path(models) / n}"\n' for n in names)


def read_wrdata(text, complex_vectors=False):
    """{x, vector: array} from wrdata output written with wr_singlescale and wr_vecnames. With complex vectors
    (AC), each vector is two columns (real, imaginary), its name written over both (checked on ngspice 42)."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    header = lines[0].split()
    table = np.loadtxt(lines[1:], ndmin=2)
    out = {"x": table[:, 0]}
    names = header[1:]
    if complex_vectors:
        for i, name in enumerate(names[::2]):
            out[name] = table[:, 1 + 2 * i] + 1j * table[:, 2 + 2 * i]
    else:
        for i, name in enumerate(names, start=1):
            out[name] = table[:, i]
    return out


ABORT = re.compile(r"simulation\(s\) aborted|timestep too small|^\s*error\b.*$", re.I | re.M)


def run(name, netlist, vectors, analysis, work="simulation/work", models=None, pspice=False, timeout=600):
    folder = Path(work) / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ".spiceinit").write_text("set ngbehavior=ps\n" if pspice else "\n", encoding="utf-8")
    data = folder / "out.txt"
    data.unlink(missing_ok=True)
    head = include(models, *sorted(p.name for p in Path(models).glob("*.lib"))) if models else ""
    control = ("\n.control\nset wr_singlescale\nset wr_vecnames\noption numdgt=7\n"
               f"{analysis}\nwrdata {data.resolve()} {' '.join(vectors)}\nquit\n.endc\n.end\n")
    (folder / "circuit.cir").write_text(f"* {name}\n{head}{netlist}{control}", encoding="utf-8")
    result = subprocess.run(["ngspice", "-b", "-o", "run.log", "circuit.cir"], cwd=folder,
                            capture_output=True, text=True, timeout=timeout)
    log = (folder / "run.log").read_text(errors="replace") if (folder / "run.log").exists() else ""
    # ngspice can write part of a transient and still exit 0 after an aborted analysis (and exits 0 on a netlist
    # error too), so the log decides as well as the exit code: partial data is never returned as a result.
    aborted = ABORT.search(log)
    if result.returncode != 0 or aborted or not data.exists():
        why = (f"exit {result.returncode}" if result.returncode else
               f"'{aborted.group(0).strip()}' in run.log" if aborted else "no output written")
        raise RuntimeError(f"ngspice failed for {name} ({why}):\n{log[-3000:]}\n{result.stderr[-1000:]}")
    is_ac = analysis.strip().lower().startswith("ac")
    return read_wrdata(data.read_text(), complex_vectors=is_ac)


def _cross(f, y, level):
    """Frequencies where y crosses level (log-frequency interpolation)."""
    out = []
    for i in range(len(f) - 1):
        a, b = y[i] - level, y[i + 1] - level
        if a == 0:
            out.append(f[i])
        elif a * b < 0:
            t = a / (a - b)
            out.append(10 ** (np.log10(f[i]) + t * (np.log10(f[i + 1]) - np.log10(f[i]))))
    return out


def margins(f, loop):
    """Stability margins of a loop gain T(f) (complex, the return ratio; the loop is stable with T's phase
    above -180 deg at |T| = 1). Phase margin = 180 + phase at the first |T| = 1 crossing; gain margin = -|T| dB at
    the first -180 deg crossing. None where there is no crossing in the sweep."""
    f = np.asarray(f, dtype=float)
    loop = np.asarray(loop, dtype=complex)
    mag_db = 20 * np.log10(np.abs(loop))
    phase = np.degrees(np.unwrap(np.angle(loop)))
    fc = _cross(f, mag_db, 0.0)
    f180 = _cross(f, phase, -180.0)
    out = {"crossover_hz": fc[0] if fc else None, "phase_margin_deg": None,
           "phase_crossover_hz": f180[0] if f180 else None, "gain_margin_db": None}
    if fc:
        out["phase_margin_deg"] = 180.0 + float(np.interp(np.log10(fc[0]), np.log10(f), phase))
    if f180:
        out["gain_margin_db"] = -float(np.interp(np.log10(f180[0]), np.log10(f), mag_db))
    return out
