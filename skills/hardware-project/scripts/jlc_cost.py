#!/usr/bin/env python3
"""What an assembled-board order costs at JLCPCB, and which part types drive the cost.

    jlc_cost.py bom/bom.csv --board hardware/b/b.kicad_pcb [--boards 3,5] [--option economic|standard]
                [--sides 1|2] [--attrition 0.1] [--hand bom/bom_hand.csv] [--preferred-pays] [--json out.json]
                [--pcb-quote 3=4.10,5=4.10] [--shipping 6.50]
    jlc_cost.py bom/bom.csv --smt-joints 600 [--manual-joints 0] ...

Inputs:
  bom.csv          stock-check format (export_bom.py): lcsc and qty per line, mpn optional. The parts JLCPCB places.
  --board          counts the solder joints, one per pin of each fitted part JLCPCB places: the plated holes of a
                   through-hole part are manual joints, every other pin an SMT joint. Parts soldered by hand
                   (Assembly = hand, D37), DNP, excluded from the BOM or board-only are left out (assembly.py).
  --smt-joints / --manual-joints   instead of --board.
  --hand           parts you buy and solder yourself, same format: priced, not assembled, no fee.
  --pcb-quote      the bare-PCB price of each order, boards=price, from JLCPCB's quote for this board (pcb_cost.py
                   names the features that raise it). One price for each count in --boards.
  --shipping       the shipping price of one order, from the same quote.

Prices: JLCPCB's parts API (jlc_stock.lookup), at the price tier for qty x boards x (1 + attrition).
Fees: ../profiles/jlcpcb_pcba.json, JLCPCB's fee table with its source, date and the rules of thumb it needs.
Bare PCBs and shipping come only from --pcb-quote and --shipping: JLCPCB publishes no price table (D47). Without
them the total leaves them out, and the report says so.

The report gives, per board count: parts, each fee, the total and the cost per board. Then the levers: each part
type that pays the loading fee, with fee, parts and joints, the most expensive first. Weigh a basic or preferred
part, or hand soldering, against each. Needs the network; the tests use a stub.
"""

import argparse
import csv
import json
import math
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, os.path.join(HERE, "..", "..", "pcb-design-rules", "scripts"))
import assembly  # noqa: E402
import jlc_stock  # noqa: E402
import pcb_rules as R  # noqa: E402

PROFILE = HERE.parent / "profiles" / "jlcpcb_pcba.json"
COPPER = ("F.Cu", "B.Cu", "*.Cu")


def load_profile(path=PROFILE):
    import pcb_rules
    with open(path, encoding="utf-8") as f:
        return pcb_rules.warn_if_stale(json.load(f), os.path.basename(str(path)))


def joints(pcb):
    """(smt, manual) solder joints of the fitted parts JLCPCB places (assembly.py decides which they are).

    One joint per pin: a named copper pad, pads that share a number counted once (an exposed pad split into
    windows, thermal-via pads numbered as the pad they cool). A pin is a manual joint when the part is
    through-hole (attr through_hole) and the pin has a plated hole; every other pin is an SMT joint.
    Rule of thumb: the fee table prices joints but does not define them; one joint per pin is the reading here."""
    parts = assembly.board_parts(pcb)
    with open(pcb, encoding="utf-8") as f:
        root = R.parse_sexpr(f.read())
    smt = manual = 0
    for fp in R.children(root, "footprint"):
        props = {p[1]: p[2] for p in R.children(fp, "property") if len(p) > 2 and isinstance(p[2], str)}
        state = parts.get(props.get("Reference", ""))
        if not state or not state["fitted"] or state["hand"]:
            continue
        tht_part = "through_hole" in (R.child(fp, "attr") or [])
        pins = {}
        for pad in R.children(fp, "pad"):
            layers = R.child(pad, "layers") or []
            if not pad[1] or not any(layer in COPPER for layer in layers[1:]) or pad[2] == "np_thru_hole":
                continue
            pins[pad[1]] = pins.get(pad[1], False) or (tht_part and pad[2] == "thru_hole")
        manual += sum(pins.values())
        smt += len(pins) - sum(pins.values())
    return smt, manual


def tier(table, n):
    """Rate for a count n from [[upper bound, rate], ...]: one rate for every unit (the fee table's tiers)."""
    for upper, rate in table:
        if n <= upper:
            return rate
    return table[-1][1]


def unit_price(item, n):
    """The API's price for buying n: the highest tier whose start is <= n."""
    tiers = sorted(item.get("componentPrices") or [], key=lambda t: t["startNumber"])
    if not tiers:
        return None
    price = tiers[0]["productPrice"]
    for t in tiers:
        if n >= t["startNumber"]:
            price = t["productPrice"]
    return price


def kind(item):
    if item is None:
        return "missing"
    if item.get("componentLibraryType") == "base":
        return "basic"
    return "preferred" if item.get("preferredComponentFlag") else "extended"


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [r for r in csv.DictReader(f) if (r.get("lcsc") or "").strip()]


def price_lines(rows, boards, attrition, find):
    out = []
    for row in rows:
        qty = int(row["qty"])
        need = math.ceil(qty * boards * (1 + attrition))
        item = find(row["lcsc"].strip())
        price = unit_price(item, need) if item else None
        out.append({"lcsc": row["lcsc"].strip(), "mpn": row.get("mpn", ""), "qty": qty, "need": need,
                    "kind": kind(item), "unit_price": price, "cost": (price or 0.0) * need})
    return out


def order_cost(lines, boards, smt_joints, manual_joints, fees, sides=1, preferred_pays=False, hand_lines=(),
               pcb=None, shipping=None):
    """Cost of one order of `boards` assembled boards. `lines` from price_lines for that board count.
    `pcb` and `shipping` are the quoted prices of the order; None leaves them out of the total."""
    payers = {"extended"} | ({"preferred"} if preferred_pays else set())
    if fees["feeder_loading_applies_to"] == "all":
        payers |= {"basic", "preferred"}
    loading = [line for line in lines if line["kind"] in payers]
    pick = (lambda v: v[str(sides)]) if isinstance(fees["setup"], dict) else (lambda v: v)
    smt_total, manual_total = smt_joints * boards, manual_joints * boards
    cost = {
        "boards": boards,
        "parts": sum(line["cost"] for line in lines),
        "setup": pick(fees["setup"]),
        "stencil": pick(fees["stencil"]),
        "loading_types": len(loading),
        "loading": fees["feeder_loading"] * len(loading),
        "smt_joints": smt_total,
        "smt": smt_total * tier(fees["smt_joint"], smt_total) if smt_total else 0.0,
        "manual_joints": manual_total,
        "manual": (manual_total * tier(fees["manual_joint"], manual_total) + fees["hand_soldering_labor"])
        if manual_total else 0.0,
        "hand_parts": sum(line["cost"] for line in hand_lines),
        "missing": [line["lcsc"] for line in list(lines) + list(hand_lines)
                    if line["kind"] == "missing" or line["unit_price"] is None],   # found with no price: not free
    }
    cost["assembled"] = sum(cost[k] for k in ("parts", "setup", "stencil", "loading", "smt", "manual"))
    cost["pcb"], cost["shipping"] = pcb, shipping
    cost["total"] = cost["assembled"] + cost["hand_parts"] + (pcb or 0.0) + (shipping or 0.0)
    cost["per_board"] = cost["total"] / boards
    return cost


def levers(lines, rows, fees, preferred_pays=False):
    """Part types that pay the loading fee, the most expensive first: fee + their parts."""
    by_lcsc = {r["lcsc"].strip(): r for r in rows}
    payers = {"extended"} | ({"preferred"} if preferred_pays else set())
    out = []
    for line in lines:
        if line["kind"] in payers:
            out.append({"lcsc": line["lcsc"], "mpn": line["mpn"] or by_lcsc.get(line["lcsc"], {}).get("mpn", ""),
                        "fee": fees["feeder_loading"], "parts": line["cost"],
                        "total": fees["feeder_loading"] + line["cost"]})
    return sorted(out, key=lambda x: -x["total"])


def parse_quote(text):
    """{boards: price} from "3=4.10,5=4.10"."""
    out = {}
    for item in (text or "").split(","):
        if item.strip():
            n, _, price = item.partition("=")
            out[int(n)] = float(price)
    return out


def main(argv=None, find=jlc_stock.lookup):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bom")
    ap.add_argument("--board")
    ap.add_argument("--smt-joints", type=int)
    ap.add_argument("--manual-joints", type=int, default=0)
    ap.add_argument("--boards", default="5", help="board counts, comma-separated (default 5)")
    ap.add_argument("--option", choices=("economic", "standard"), default="economic")
    ap.add_argument("--sides", type=int, choices=(1, 2), default=1, help="assembled sides (Standard PCBA fees)")
    ap.add_argument("--attrition", type=float, default=0.1)
    ap.add_argument("--hand")
    ap.add_argument("--preferred-pays", action="store_true", help="count the loading fee on preferred extended parts")
    ap.add_argument("--pcb-quote", help="bare-PCB price per order from JLCPCB's quote: boards=price,...")
    ap.add_argument("--shipping", type=float, help="shipping price of one order, from the quote")
    ap.add_argument("--profile", default=str(PROFILE))
    ap.add_argument("--json")
    a = ap.parse_args(argv)

    if a.board:
        smt, manual = joints(a.board)
    elif a.smt_joints is not None:
        smt, manual = a.smt_joints, a.manual_joints
    else:
        ap.error("give --board or --smt-joints")
    profile = load_profile(a.profile)
    fees = profile[a.option]
    rows = read_rows(a.bom)
    hand_rows = read_rows(a.hand) if a.hand else []
    counts = [int(n) for n in a.boards.split(",") if n.strip()]
    try:
        quote = parse_quote(a.pcb_quote)
    except ValueError:
        ap.error("--pcb-quote takes boards=price pairs, e.g. 3=4.10,5=4.10")
    if a.pcb_quote and set(counts) - set(quote):
        ap.error(f"--pcb-quote has no price for {sorted(set(counts) - set(quote))} boards")
    cache = {}

    def cached(lcsc):
        if lcsc not in cache:
            cache[lcsc] = find(lcsc)
        return cache[lcsc]

    orders = []
    for boards in counts:
        lines = price_lines(rows, boards, a.attrition, cached)
        hand_lines = price_lines(hand_rows, boards, 0.0, cached)
        orders.append((order_cost(lines, boards, smt, manual, fees, a.sides, a.preferred_pays, hand_lines,
                                  quote.get(boards), a.shipping), lines))

    kinds = {k: sum(1 for line in orders[0][1] if line["kind"] == k) for k in ("basic", "preferred", "extended", "missing")}
    print(f"{a.option} PCBA, fees from {profile['sources'][0]} (fetched {profile['fetched']})")
    print(f"{len(rows)} BOM lines: {kinds['basic']} basic, {kinds['preferred']} preferred, {kinds['extended']} extended"
          f"{', %d not found' % kinds['missing'] if kinds['missing'] else ''}; per board {smt} SMT joints, "
          f"{manual} manual joints; {len(hand_rows)} hand-soldered line(s)")
    print(f"{'boards':>6} {'parts':>8} {'setup':>6} {'stencil':>7} {'loading':>13} {'SMT':>7} {'manual':>7} "
          f"{'assembled':>9} {'hand':>7} {'pcb':>7} {'ship':>6} {'total':>8} {'/board':>7}")
    opt = lambda v, w: f"{v:{w}.2f}" if v is not None else f"{'-':>{w}}"   # noqa: E731
    for c, _ in orders:
        print(f"{c['boards']:6d} {c['parts']:8.2f} {c['setup']:6.2f} {c['stencil']:7.2f} "
              f"{c['loading']:7.2f} ({c['loading_types']:3d}) {c['smt']:7.2f} {c['manual']:7.2f} {c['assembled']:9.2f} "
              f"{c['hand_parts']:7.2f} {opt(c['pcb'], 7)} {opt(c['shipping'], 6)} {c['total']:8.2f} {c['per_board']:7.2f}")
    lv = levers(orders[-1][1], rows, fees, a.preferred_pays) if fees["feeder_loading_applies_to"] == "extended" else []
    if lv:
        print(f"\nPart types that pay the loading fee ({orders[-1][0]['boards']} boards), most expensive first:")
        for x in lv:
            print(f"  {x['lcsc']:>10} {x['mpn'][:28]:28} fee {x['fee']:5.2f} + parts {x['parts']:7.2f} = {x['total']:7.2f}")
    missing = sorted({m for c, _ in orders for m in c["missing"]})
    if missing:
        print("not found at JLCPCB, or found with no price (priced at 0, total too low):", ", ".join(missing))
    left_out = [name for name, given in (("bare PCBs (give --pcb-quote)", a.pcb_quote),
                                         ("shipping (give --shipping)", a.shipping is not None)) if not given]
    print(f"Not included: {', '.join(left_out + ['taxes'])}. Rules of thumb: see the profile's notes.")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"option": a.option, "fetched": profile["fetched"], "smt_joints": smt, "manual_joints": manual,
                       "orders": [c for c, _ in orders], "levers": lv}, f, indent=2)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
