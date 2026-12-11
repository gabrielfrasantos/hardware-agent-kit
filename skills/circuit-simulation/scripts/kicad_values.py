#!/usr/bin/env python3
"""Component values from a KiCad 10 schematic: the simulation suite's single source of truth (§1).

    from kicad_values import Design
    d = Design("hardware/board", proposed={"C304": 5.6e-9})
    d.get("R12")          # 10000.0 (PROPOSED wins; a DNP part raises)
    d.raw("C304")         # "4.7n 50V" as drawn
    python3 kicad_values.py hardware/board [REF ...]   # print the table

values(folder) reads every *.kicad_sch in the folder and returns {ref: {value, raw, dnp, fields}}. A symbol
placed in a sheet used more than once carries one reference per instance; each gets the same entry.
parse_value() reads 10k, 4k7, 2R2, 0R, 1M, 2Meg, 15m, 2.2u 50V, 100nF, 4.7µF, 10 1%: the first token, an SI prefix
or the R/k/M letter as the decimal point (IEC 60062 RKM code), units and the rest ignored. 'm' is milli, 'M' mega.
"""

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "pcb-design-rules", "scripts"))
import pcb_rules as R  # noqa: E402

SI = {"f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "": 1.0, "R": 1.0, "r": 1.0,
      "k": 1e3, "K": 1e3, "M": 1e6, "Meg": 1e6, "meg": 1e6, "MEG": 1e6, "G": 1e9}
VALUE = re.compile(r"^(\d+(?:\.\d+)?)(Meg|meg|MEG|[fpnuµμmRrkKMG]?)(\d*)")


def parse_value(text):
    """Float value of a KiCad Value field, or None when it is not a number (a part name, a net name)."""
    token = text.strip().split()[0] if text and text.strip() else ""
    m = VALUE.match(token)
    if not m:
        return None
    number, prefix, tail = m.groups()
    if tail:                                   # RKM code: 4k7 = 4.7k, 2R2 = 2.2
        if "." in number:
            return None
        number = f"{number}.{tail}"
    return float(number) * SI[prefix]


def _references(symbol, props):
    refs = []
    for inst in R.children(symbol, "instances"):
        for project in R.children(inst, "project"):
            for path in R.children(project, "path"):
                ref = R.child(path, "reference")
                if ref and len(ref) > 1:
                    refs.append(ref[1])
    return sorted(set(refs)) or [props.get("Reference", "")]


def values(folder):
    out = {}
    for path in sorted(Path(folder).glob("*.kicad_sch")):
        root = R.parse_sexpr(path.read_text(encoding="utf-8"))
        for symbol in R.children(root, "symbol"):
            if R.child(symbol, "lib_id") is None:
                continue
            props = {p[1]: p[2] for p in R.children(symbol, "property") if len(p) > 2 and isinstance(p[2], str)}
            dnp = R.child(symbol, "dnp")
            entry = {"value": parse_value(props.get("Value", "")), "raw": props.get("Value", ""),
                     "dnp": bool(dnp) and dnp[1:2] == ["yes"], "fields": props, "sheet": path.name}
            for ref in _references(symbol, props):
                if ref and not ref.startswith("#"):
                    out[ref] = entry
    return out


class Design:
    """Values as drawn, with proposed changes on top. Keep accepted changes in the schematic, not here."""

    def __init__(self, folder, proposed=None):
        self.folder = Path(folder)
        self.proposed = dict(proposed or {})
        self._values = None

    @property
    def table(self):
        if self._values is None:
            self._values = values(self.folder)
        return self._values

    def raw(self, ref):
        return self.table[ref]["raw"]

    def get(self, ref, drawn=False):
        if not drawn and ref in self.proposed:
            return self.proposed[ref]
        entry = self.table[ref]
        if entry["dnp"]:
            raise ValueError(f"{ref} is DNP in the schematic")
        if entry["value"] is None:
            raise ValueError(f"{ref}: value {entry['raw']!r} is not a number")
        return entry["value"]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 2
    table = values(argv[0])
    refs = argv[1:] or sorted(table, key=lambda r: (re.sub(r"\d+", "", r), int(re.sub(r"\D", "", r) or 0)))
    for ref in refs:
        e = table.get(ref)
        if e is None:
            print(f"{ref:8} not in {argv[0]}")
            continue
        value = "-" if e["value"] is None else f"{e['value']:.6g}"
        print(f"{ref:8} {e['raw'][:24]:24} {value:>12} {'DNP' if e['dnp'] else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
