#!/usr/bin/env python3
"""Write the routed fixture boards for tests/test_fault_fixture.py, then let KiCad 10 save them.

    python3 tests/fixtures/faults/make_boards.py [--kicad-cli PATH]

clean.kicad_pcb   four 0603 resistors on nets A-D, routed on F.Cu with no fault.
faults.kicad_pcb  the same board with three planted faults:
                  - short: net D runs 0.1 mm beside net C (0.25 mm tracks overlap), and crosses it;
                  - clearance: a net B jog 0.05 mm from net A (below every fab profile's minimum);
                  - dangling: a 3 mm stub on net A that ends nowhere.

erc/erc_silenced.kicad_sch  one resistor with both pins unconnected (2 ERC errors), in a project
                  (erc_silenced.kicad_pro) that sets pin_not_connected to "ignore", so plain ERC reports nothing.

The files are written as text, then `kicad-cli pcb upgrade --force` (`sch upgrade`) loads and saves each one, so the
committed files are KiCad-saved KiCad 10 files, not hand-written ones. Re-run after a KiCad format change.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def footprint(ref, x, y, n1, n2):
    def pad(num, dx, net):
        return (f'\t\t(pad "{num}" smd roundrect (at {dx} 0) (size 0.8 0.95) (layers "F.Cu" "F.Mask" "F.Paste")'
                f' (roundrect_rratio 0.25) (net "{net}") (uuid "{ref}-p{num}-0000-0000-000000000000"))\n')
    return (f'\t(footprint "Resistor_SMD:R_0603_1608Metric" (layer "F.Cu") (uuid "{ref}-fp00-0000-0000-000000000000")'
            f' (at {x} {y})\n'
            f'\t\t(property "Reference" "{ref}" (at 0 -1.5 0) (layer "F.SilkS") (uuid "{ref}-rf00-0000-0000-000000000000")'
            ' (effects (font (size 1 1) (thickness 0.15))))\n'
            f'\t\t(property "Value" "10k" (at 0 1.5 0) (layer "F.Fab") (uuid "{ref}-vl00-0000-0000-000000000000")'
            ' (effects (font (size 1 1) (thickness 0.15))))\n'
            '\t\t(attr smd)\n' + pad(1, -0.8, n1) + pad(2, 0.8, n2) + '\t)\n')


def board(faults):
    segs = []

    def route(net, *pts):
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            segs.append(f'\t(segment (start {x1} {y1}) (end {x2} {y2}) (width 0.25) (layer "F.Cu") (net "{net}")'
                        f' (uuid "s{len(segs):03d}-0000-0000-0000-000000000000"))\n')

    route("A", (9.2, 8), (9.2, 5), (29.2, 5), (29.2, 8))
    route("C", (9.2, 20), (9.2, 25), (29.2, 25), (29.2, 20))
    if faults:
        route("B", (10.8, 8), (10.8, 5.3), (12, 5.3), (12, 11), (30.8, 11), (30.8, 8))   # 0.05 mm from net A
        route("D", (10.8, 20), (10.8, 25.1), (30.8, 25.1), (30.8, 20))                 # overlaps net C: short
        route("A", (15, 5), (15, 2))                                                   # dangling stub
    else:
        route("B", (10.8, 8), (10.8, 11), (30.8, 11), (30.8, 8))
        route("D", (10.8, 20), (10.8, 17), (30.8, 17), (30.8, 20))
    return ('(kicad_pcb (version 20260206) (generator "pcbnew") (generator_version "10.0")\n'
            '\t(general (thickness 1.6) (legacy_teardrops no))\n\t(paper "A4")\n'
            '\t(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (9 "F.Adhes" user "F.Adhesive") (11 "B.Adhes" user "B.Adhesive")\n'
            '\t\t(13 "F.Paste" user) (15 "B.Paste" user) (5 "F.SilkS" user "F.Silkscreen") (7 "B.SilkS" user "B.Silkscreen")\n'
            '\t\t(1 "F.Mask" user) (3 "B.Mask" user) (25 "Edge.Cuts" user) (31 "F.CrtYd" user "F.Courtyard")\n'
            '\t\t(29 "B.CrtYd" user "B.Courtyard") (35 "F.Fab" user) (33 "B.Fab" user))\n'
            '\t(setup (pad_to_mask_clearance 0))\n'
            '\t(gr_rect (start 0 0) (end 40 30) (stroke (width 0.1) (type default)) (fill no) (layer "Edge.Cuts")'
            ' (uuid "edge-000-0000-0000-000000000000"))\n'
            + footprint("R1", 10, 8, "A", "B") + footprint("R2", 30, 8, "A", "B")
            + footprint("R3", 10, 20, "C", "D") + footprint("R4", 30, 20, "C", "D")
            + "".join(segs) + ")\n")


SCH_UUID = "e5c00000-0000-4000-8000-000000000001"


def schematic():
    pin = ('(pin passive line (at 0 {y} {a}) (length 1.27) (name "~" (effects (font (size 1.27 1.27))))'
           ' (number "{n}" (effects (font (size 1.27 1.27)))))')
    prop = '(property "{k}" "{v}" (at {x} {y} 0) (effects (font (size 1.27 1.27)){h}))'
    return ('(kicad_sch (version 20250114) (generator "eeschema") (generator_version "9.0")\n'
            f'\t(uuid "{SCH_UUID}") (paper "A4")\n'
            '\t(lib_symbols (symbol "Device:R" (pin_numbers (hide yes)) (pin_names (offset 0)) (exclude_from_sim no)'
            ' (in_bom yes) (on_board yes)\n'
            + "".join("\t\t" + prop.format(k=k, v=v, x=0, y=0, h=" (hide yes)" if k != "Reference" else "") + "\n"
                      for k, v in (("Reference", "R"), ("Value", "R"), ("Footprint", ""), ("Datasheet", "~")))
            + '\t\t(symbol "R_0_1" (rectangle (start -1.016 -2.54) (end 1.016 2.54) (stroke (width 0.254)'
            ' (type default)) (fill (type none))))\n'
            '\t\t(symbol "R_1_1" ' + pin.format(y=3.81, a=270, n=1) + " " + pin.format(y=-3.81, a=90, n=2) + ")))\n"
            '\t(symbol (lib_id "Device:R") (at 101.6 76.2 0) (unit 1) (exclude_from_sim no) (in_bom yes)'
            ' (on_board yes) (dnp no)\n\t\t(uuid "e5c00000-0000-4000-8000-000000000002")\n'
            + "".join("\t\t" + prop.format(k=k, v=v, x=101.6, y=76.2, h=" (hide yes)" if k != "Reference" else "")
                      + "\n" for k, v in (("Reference", "R1"), ("Value", "10k"), ("Footprint", ""),
                                          ("Datasheet", "~")))
            + '\t\t(pin "1" (uuid "e5c00000-0000-4000-8000-000000000003"))'
            ' (pin "2" (uuid "e5c00000-0000-4000-8000-000000000004"))\n'
            f'\t\t(instances (project "erc_silenced" (path "/{SCH_UUID}" (reference "R1") (unit 1)))))\n'
            '\t(sheet_instances (path "/" (page "1"))))\n')


def write_erc(cli):
    d = os.path.join(HERE, "erc")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "erc_silenced.kicad_pro"), "w", encoding="utf-8") as f:
        json.dump({"erc": {"rule_severities": {"pin_not_connected": "ignore"}},
                   "meta": {"filename": "erc_silenced.kicad_pro", "version": 3}}, f, indent=2)
        f.write("\n")
    path = os.path.join(d, "erc_silenced.kicad_sch")
    with open(path, "w", encoding="utf-8") as f:
        f.write(schematic())
    subprocess.run([cli, "sch", "upgrade", "--force", path], check=True)
    for junk in ("erc_silenced.kicad_prl", "~erc_silenced.kicad_pro.lck", "~erc_silenced.kicad_sch.lck"):
        if os.path.exists(os.path.join(d, junk)):
            os.unlink(os.path.join(d, junk))
    print("saved by KiCad:", os.path.relpath(path))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kicad-cli", default=os.environ.get("KICAD_CLI") or shutil.which("kicad-cli"))
    a = ap.parse_args()
    if not a.kicad_cli:
        sys.exit("kicad-cli not found: the fixtures must be saved by KiCad 10")
    for name, faults in (("clean", False), ("faults", True)):
        path = os.path.join(HERE, f"{name}.kicad_pcb")
        with open(path, "w", encoding="utf-8") as f:
            f.write(board(faults))
        subprocess.run([a.kicad_cli, "pcb", "upgrade", "--force", path], check=True)
        for junk in (f"{name}.kicad_prl", f"~{name}.kicad_pro.lck"):
            if os.path.exists(os.path.join(HERE, junk)):
                os.unlink(os.path.join(HERE, junk))
        print("saved by KiCad:", os.path.relpath(path))
    write_erc(a.kicad_cli)


if __name__ == "__main__":
    main()
