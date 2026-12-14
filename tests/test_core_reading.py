#!/usr/bin/env python3
"""One reading of a KiCad file across the kit (D13, D49): every reader decodes a string, a net name and a ground net
the same way, and the schematic readers take the sheets the root reaches, not every file in the folder."""
import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
for d in ("pcb-design-rules", "pcb-placement", "reference-block", "schematic-capture", "design-review"):
    sys.path.insert(0, str(SKILLS / d / "scripts"))
import pcb_rules as R  # noqa: E402
import nets  # noqa: E402
import copper  # noqa: E402
import placement_metrics as M  # noqa: E402
import sync  # noqa: E402
import refblock  # noqa: E402
import library_check  # noqa: E402
import design  # noqa: E402
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location(   # schgen/sexpr.py: a schgen.py script shadows the package name
    "schgen_sexpr", SKILLS / "schematic-capture" / "scripts" / "schgen" / "sexpr.py")
sexpr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sexpr)

TRICKY = ['"plain"', '"a\\"b"', '"C:\\\\dir\\\\"', '"two\\nlines"', '""', 'bare_atom']


class Strings(unittest.TestCase):
    def test_every_reader_decodes_alike(self):
        for tok in TRICKY:
            want = R.unquote(tok)
            self.assertEqual(R.parse_sexpr(f"(x {tok})")[1], want, tok)
            self.assertEqual(sync.uq(tok), want, tok)
            self.assertEqual(refblock.unquote(tok), want, tok)
            self.assertEqual(str(sexpr.parse(f"(x {tok})")[1]), want, tok)

    def test_quote_is_the_inverse(self):
        for tok in TRICKY[:-1]:
            self.assertEqual(R.quote(R.unquote(tok)), tok)

    def test_trailing_backslash(self):
        # Before: pcb_rules kept escaped backslashes doubled, so this value had two at the end.
        self.assertEqual(R.parse_sexpr('(property "Path" "C:\\\\dir\\\\")')[2], "C:\\dir\\")


class Nets(unittest.TestCase):
    def test_slash_in_a_label_name(self):
        self.assertEqual(R.net_name("/power/VIN{slash}2"), "/power/VIN/2")
        board = ('(kicad_pcb (version 20260206) (layers (0 "F.Cu" signal))\n'
                 '(segment (start 0 0) (end 1 0) (width 0.2) (layer "F.Cu") (net "A{slash}B")))')
        self.assertEqual(R.Board(text=board).segments[0]["net"], "A/B")

    def test_one_ground_list(self):
        # Before: copper.py and placement_metrics.py had their own lists, without SGND, GNDREF or VSSA.
        for net in ("GND", "/SGND", "GNDREF", "VSSA", "AGND", "/sheet/PGND"):
            self.assertTrue(nets.is_ground(net), net)
            self.assertTrue(copper.is_ground(net), net)
            self.assertTrue(M.is_ground(net), net)
        for net in ("VDD", "GNDX1", "SIG"):
            self.assertFalse(copper.is_ground(net) or M.is_ground(net), net)


def sch(uuid, body=""):
    return f'(kicad_sch (version 20260306) (generator "eeschema") (uuid "{uuid}") (paper "A4")\n{body})\n'


def sheet(name, file):
    return (f'(sheet (at 10 10) (size 10 10) (uuid "{name}-0000")\n'
            f'  (property "Sheetname" "{name}" (at 10 9 0))\n  (property "Sheetfile" "{file}" (at 10 21 0)))\n')


def symbol(ref, lib_id, pins=("1", "2")):
    lib = (f'(lib_symbols (symbol "{lib_id}" (symbol "{lib_id.split(":")[1]}_1_1" '
           + " ".join(f'(pin passive line (at 0 0 0) (length 1) (name "~") (number "{n}"))' for n in pins)
           + ")))\n")
    return lib + (f'(symbol (lib_id "{lib_id}") (at 50 50 0) (unit 1)\n'
                  f'  (property "Reference" "{ref}" (at 0 0 0)) (property "Value" "v" (at 0 0 0)))\n')


class Sheets(unittest.TestCase):
    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        (d / "sub").mkdir()
        (d / "top.kicad_sch").write_text(sch("r", sheet("A", "sub/a.kicad_sch") + sheet("A2", "sub/a.kicad_sch")
                                                + sheet("Gone", "missing.kicad_sch")))
        (d / "sub" / "a.kicad_sch").write_text(sch("a", sheet("B", "b.kicad_sch") + symbol("U1", "Lib:MCU",
                                                                                            ("1", "2", "3"))))
        (d / "sub" / "b.kicad_sch").write_text(sch("b", symbol("R1", "Device:R")))
        # a vendor's reference design left in the folder: another U1, not part of the design. Its name sorts first,
        # so a folder glob reads it first.
        (d / "a_vendor_ref.kicad_sch").write_text(sch("v", symbol("U1", "Vendor:Other", ("1",))))
        self.dir = d

    def test_tree_order_shared_and_missing_sheets(self):
        files = [os.path.relpath(f, self.dir) for f in R.sheet_files(self.dir / "top.kicad_sch")]
        self.assertEqual(files, ["top.kicad_sch", os.path.join("sub", "a.kicad_sch"),
                                 os.path.join("sub", "b.kicad_sch")])

    def test_a_stray_schematic_is_not_read(self):
        parts, _ = library_check.schematic_parts(str(self.dir / "top.kicad_sch"))
        self.assertEqual(sorted(parts), ["R1", "U1"])
        self.assertEqual(parts["U1"]["lib_id"], "Lib:MCU")           # before: the vendor's U1 could win
        syms = design._schematic_symbols(str(self.dir / "top.kicad_sch"))
        self.assertEqual(syms["U1"]["lib_id"], "Lib:MCU")
        self.assertEqual(sorted(syms["U1"]["pins"]), ["1", "2", "3"])


if __name__ == "__main__":
    unittest.main()
