#!/usr/bin/env python3
"""board_id.py: size a hardware-revision ID divider on one ADC pin, and prove each code reads as itself.

    board_id.py --codes 8 [--bits 12] [--tue 4] [--tol 1] [--tcr 100] [--dt 85] [--total 100k] [--json out.json]

Method (mcu-circuit-design §11, [AN1775]): N codes share the ADC's full range in equal windows. Code k is a divider
R_top / R_bot from the rail that is also the ADC reference (ratiometric: the reference's own error cancels), aimed
at the centre of window k. Each code's worst case (derived):

  e        = tol + tcr * dt          resistor error: tolerance plus temperature drift, the two resistors opposite
  ratio_lo = Rb(1-e) / (Rt(1+e) + Rb(1-e)),  ratio_hi = Rb(1+e) / (Rt(1-e) + Rb(1+e))
  code     = ratio * 2^bits, widened by the ADC's total unadjusted error (TUE, LSB, from the MCU datasheet)

Every code's [lo - TUE, hi + TUE] must lie inside its window [k, k+1) * 2^bits / N. Exit 1 when one does not.
Firmware decodes:  code = adc * N // 2^bits.  Values are E96. The divider's Thevenin resistance (Rt || Rb) must not
exceed the source resistance the ADC datasheet allows for the sampling time firmware uses: the table prints it.
"""
import argparse
import json
import sys

E96 = [round(10 ** (i / 96), 2) for i in range(96)]


def e96_values(lo=10.0, hi=1e7):
    out, decade = [], 1.0
    while decade <= hi:
        out += [round(v * decade, 6) for v in E96 if lo <= v * decade <= hi]
        decade *= 10
    return out


def parse_ohms(text):
    t = str(text).strip().lower().replace("ω", "").replace("ohm", "")
    mult = {"k": 1e3, "m": 1e6}.get(t[-1:], 1.0)
    return float(t[:-1] if t[-1:] in "km" else t) * mult


def pick(target, total, values):
    """(R_top, R_bot) from the E96 list, sum near total, ratio R_bot/(R_top+R_bot) nearest target."""
    best = None
    for rb in values:
        rt_ideal = rb * (1 - target) / target
        for rt in (max((v for v in values if v <= rt_ideal), default=values[0]),
                   min((v for v in values if v >= rt_ideal), default=values[-1])):
            ratio = rb / (rt + rb)
            score = (abs(ratio - target), abs(rt + rb - total) / total)
            if best is None or score < best[0]:
                best = (score, rt, rb)
    return best[1], best[2]


def worst(rt, rb, e):
    lo = rb * (1 - e) / (rt * (1 + e) + rb * (1 - e))
    hi = rb * (1 + e) / (rt * (1 - e) + rb * (1 + e))
    return lo, hi


def size(codes, bits=12, tue=4.0, tol=0.01, tcr=100e-6, dt=85.0, total=100e3):
    full = 2 ** bits
    e = tol + tcr * dt
    values = e96_values()
    rows, ok = [], True
    for k in range(codes):
        target = (k + 0.5) / codes
        rt, rb = pick(target, total, [v for v in values if total / 100 <= v <= total * 100])
        lo, hi = worst(rt, rb, e)
        c_lo, c_hi = lo * full - tue, hi * full + tue
        w_lo, w_hi = k * full / codes, (k + 1) * full / codes
        margin = min(c_lo - w_lo, w_hi - c_hi)
        fits = c_lo >= w_lo and c_hi < w_hi
        ok &= fits
        rows.append(dict(code=k, r_top=rt, r_bot=rb, ratio=round(rb / (rt + rb), 5), adc_min=round(c_lo, 1),
                         adc_max=round(c_hi, 1), window=[round(w_lo, 1), round(w_hi, 1)], margin_lsb=round(margin, 1),
                         source_ohms=round(rt * rb / (rt + rb)), fits=fits))
    return dict(codes=codes, bits=bits, tue_lsb=tue, resistor_error=round(e, 5), rows=rows, ok=ok)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--codes", type=int, required=True, help="number of revisions to tell apart")
    ap.add_argument("--bits", type=int, default=12, help="ADC resolution")
    ap.add_argument("--tue", type=float, default=4.0, help="ADC total unadjusted error, LSB (MCU datasheet)")
    ap.add_argument("--tol", type=float, default=1.0, help="resistor tolerance, %%")
    ap.add_argument("--tcr", type=float, default=100.0, help="resistor temperature coefficient, ppm/K")
    ap.add_argument("--dt", type=float, default=85.0, help="temperature span from the 25 C rating, K")
    ap.add_argument("--total", default="100k", help="target R_top + R_bot")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    r = size(a.codes, a.bits, a.tue, a.tol / 100, a.tcr * 1e-6, a.dt, parse_ohms(a.total))
    print(f"{a.codes} codes, {a.bits}-bit ADC, TUE {a.tue} LSB, resistor error {r['resistor_error'] * 100:.2f} % "
          f"({a.tol} % + {a.tcr} ppm/K x {a.dt} K)")
    print(f"{'code':>4} {'R_top':>9} {'R_bot':>9} {'ADC min':>8} {'ADC max':>8} {'window':>15} {'margin':>7} {'R_src':>8}")
    for x in r["rows"]:
        w = f"{x['window'][0]:.0f}-{x['window'][1]:.0f}"
        print(f"{x['code']:>4} {x['r_top']:>9g} {x['r_bot']:>9g} {x['adc_min']:>8} {x['adc_max']:>8} {w:>15} "
              f"{x['margin_lsb']:>7} {x['source_ohms']:>8}" + ("" if x["fits"] else "  OVERLAP"))
    print(f"firmware: code = adc * {a.codes} // {2 ** a.bits}")
    print("PASS" if r["ok"] else "FAIL: a code leaves its window; use fewer codes, tighter resistors or a better ADC")
    if a.json:
        with open(a.json, "w") as f:
            json.dump(r, f, indent=2)
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
