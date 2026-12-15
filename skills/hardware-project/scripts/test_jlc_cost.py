#!/usr/bin/env python3
"""Self-test for jlc_cost.py and passive_catalog.py. No KiCad or network needed: the parts API is a stub."""
import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import jlc_cost  # noqa: E402
import passive_catalog  # noqa: E402

PCB = """(kicad_pcb (version 20250114) (generator "test")
  (footprint "R:R_0603" (layer "F.Cu") (at 10 10)
    (property "Reference" "R1") (property "Value" "10k") (attr smd)
    (pad "1" smd roundrect (at -0.8 0) (size 0.8 0.9) (layers "F.Cu" "F.Paste" "F.Mask"))
    (pad "2" smd roundrect (at 0.8 0) (size 0.8 0.9) (layers "F.Cu" "F.Paste" "F.Mask")))
  (footprint "U:SOT-23-5" (layer "F.Cu") (at 20 10)
    (property "Reference" "U1") (attr smd)
    (pad "1" smd rect (at 0 0) (size 1 0.6) (layers "F.Cu" "F.Paste" "F.Mask"))
    (pad "2" smd rect (at 0 1) (size 1 0.6) (layers "F.Cu" "F.Paste" "F.Mask"))
    (pad "3" smd rect (at 0 2) (size 1 0.6) (layers "F.Cu" "F.Paste" "F.Mask"))
    (pad "" smd rect (at 0 3) (size 1 0.6) (layers "F.Paste")))
  (footprint "J:PinHeader_1x02" (layer "F.Cu") (at 30 10)
    (property "Reference" "J1") (attr through_hole)
    (pad "1" thru_hole rect (at 0 0) (size 1.7 1.7) (drill 1) (layers "*.Cu" "*.Mask"))
    (pad "2" thru_hole oval (at 0 2.54) (size 1.7 1.7) (drill 1) (layers "*.Cu" "*.Mask"))
    (pad "" np_thru_hole circle (at 0 5) (size 1 1) (drill 1) (layers "*.Cu" "*.Mask")))
  (footprint "J:XT30" (layer "F.Cu") (at 40 10)
    (property "Reference" "J2") (property "Assembly" "hand") (attr through_hole exclude_from_bom)
    (pad "1" thru_hole circle (at 0 0) (size 2 2) (drill 1.2) (layers "*.Cu" "*.Mask")))
  (footprint "U:HTSSOP-4_EP" (layer "F.Cu") (at 60 10)
    (property "Reference" "U2") (attr smd)
    (pad "1" smd rect (at 0 0) (size 1 0.4) (layers "F.Cu" "F.Paste" "F.Mask"))
    (pad "2" smd rect (at 0 1) (size 1 0.4) (layers "F.Cu" "F.Paste" "F.Mask"))
    (pad "5" smd rect (at 2 0) (size 1 1) (layers "F.Cu" "F.Paste" "F.Mask"))
    (pad "5" smd rect (at 2 1) (size 1 1) (layers "F.Cu" "F.Paste" "F.Mask"))
    (pad "5" thru_hole circle (at 2 0.5) (size 0.5 0.5) (drill 0.3) (layers "*.Cu")))
  (footprint "C:C_0402" (layer "F.Cu") (at 50 10)
    (property "Reference" "C9") (attr smd dnp)
    (pad "1" smd rect (at 0 0) (size 0.5 0.5) (layers "F.Cu" "F.Paste" "F.Mask")))
)
"""

ITEMS = {
    "C25804": {"componentCode": "C25804", "componentLibraryType": "base", "preferredComponentFlag": False,
               "componentPrices": [{"startNumber": 1, "productPrice": 0.002}, {"startNumber": 100, "productPrice": 0.001}],
               "componentModelEn": "0603WAF1002T5E", "stockCount": 10 ** 7},
    "C1": {"componentCode": "C1", "componentLibraryType": "expand", "preferredComponentFlag": False,
           "componentPrices": [{"startNumber": 1, "productPrice": 1.0}, {"startNumber": 10, "productPrice": 0.5}],
           "componentModelEn": "IC1", "stockCount": 500},
    "C2": {"componentCode": "C2", "componentLibraryType": "expand", "preferredComponentFlag": True,
           "componentPrices": [{"startNumber": 1, "productPrice": 0.1}], "componentModelEn": "Q2", "stockCount": 500},
    "C3": {"componentCode": "C3", "componentLibraryType": "expand", "preferredComponentFlag": False,
           "componentPrices": [{"startNumber": 1, "productPrice": 0.3}], "componentModelEn": "HDR", "stockCount": 50},
}


def find(lcsc):
    return ITEMS.get(lcsc)


def write(d, name, text):
    p = pathlib.Path(d) / name
    p.write_text(text, encoding="utf-8")
    return str(p)


class Joints(unittest.TestCase):
    def test_counts_fitted_machine_placed_copper_pads(self):
        d = tempfile.mkdtemp()
        smt, manual = jlc_cost.joints(write(d, "b.kicad_pcb", PCB))
        # R1 2 + U1 3 (the paste-only pad has no copper) + U2 3 (the split pad 5 and its thermal-via pad: one pin,
        # SMT, as U2 is an SMD part); J1 2 manual (the NPTH is not a joint); J2 hand, C9 DNP left out
        self.assertEqual((smt, manual), (8, 2))


class Cost(unittest.TestCase):
    fees = jlc_cost.load_profile()["economic"]

    def lines(self, boards):
        rows = [{"lcsc": "C25804", "qty": "4"}, {"lcsc": "C1", "qty": "1"}, {"lcsc": "C2", "qty": "2"}]
        return jlc_cost.price_lines(rows, boards, 0.1, find)

    def test_tiers_kinds_and_fees(self):
        lines = self.lines(5)
        self.assertEqual([x["need"] for x in lines], [22, 6, 11])      # ceil(qty * 5 * 1.1)
        self.assertEqual([x["kind"] for x in lines], ["basic", "extended", "preferred"])
        self.assertEqual(lines[0]["unit_price"], 0.002)                # 22 is below the 100 tier
        c = jlc_cost.order_cost(lines, 5, 5, 2, self.fees)
        self.assertEqual(c["loading_types"], 1)                        # the preferred part pays no fee
        self.assertAlmostEqual(c["loading"], 3.07)
        self.assertAlmostEqual(c["smt"], 25 * 0.0016)
        self.assertAlmostEqual(c["manual"], 10 * 0.0164 + 3.58)
        parts = 22 * 0.002 + 6 * 1.0 + 11 * 0.1
        self.assertAlmostEqual(c["assembled"], parts + 8.18 + 1.53 + 3.07 + 25 * 0.0016 + 10 * 0.0164 + 3.58)
        self.assertAlmostEqual(c["per_board"], c["total"] / 5)

    def test_preferred_pays_and_no_manual_joints(self):
        c = jlc_cost.order_cost(self.lines(3), 3, 5, 0, self.fees, preferred_pays=True)
        self.assertEqual(c["loading_types"], 2)
        self.assertEqual(c["manual"], 0.0)                             # no labour fee without manual joints

    def test_standard_option_loads_every_type(self):
        std = jlc_cost.load_profile()["standard"]
        c = jlc_cost.order_cost(self.lines(5), 5, 5, 0, std, sides=2)
        self.assertEqual(c["loading_types"], 3)
        self.assertAlmostEqual(c["setup"], 51.12)
        self.assertAlmostEqual(c["stencil"], 16.42)

    def test_tier_rate_applies_to_every_joint(self):
        table = self.fees["manual_joint"]
        self.assertEqual(jlc_cost.tier(table, 10000), 0.0164)
        self.assertEqual(jlc_cost.tier(table, 10001), 0.015)
        self.assertEqual(jlc_cost.tier(table, 10 ** 7), 0.012)

    def test_cli_report_json_and_levers(self):
        d = tempfile.mkdtemp()
        bom = write(d, "bom.csv", "group,function,mpn,lcsc,qty,notes,footprint\n"
                                  "s,10k,0603WAF1002T5E,C25804,4,R1,R_0603\ns,ic,IC1,C1,1,U1,SOT-23-5\n"
                                  "s,q,Q2,C2,2,Q1,SOT-23\n")
        hand = write(d, "hand.csv", "group,function,mpn,lcsc,qty,notes,footprint\nhand,hdr,HDR,C3,1,J2,XT30\n")
        out = pathlib.Path(d) / "cost.json"
        with contextlib.redirect_stdout(io.StringIO()) as s:
            code = jlc_cost.main([bom, "--board", write(d, "b.kicad_pcb", PCB), "--boards", "3,5", "--hand", hand,
                                  "--json", str(out)], find=find)
        self.assertEqual(code, 0)
        data = json.loads(out.read_text())
        self.assertEqual([o["boards"] for o in data["orders"]], [3, 5])
        self.assertAlmostEqual(data["orders"][1]["hand_parts"], 5 * 0.3)  # hand parts: no attrition, no fee
        self.assertEqual([x["lcsc"] for x in data["levers"]], ["C1"])
        self.assertIn("pay the loading fee", s.getvalue())

    def test_quoted_pcb_and_shipping_are_in_the_total(self):
        lines = self.lines(5)
        bare = jlc_cost.order_cost(lines, 5, 5, 0, self.fees)
        full = jlc_cost.order_cost(lines, 5, 5, 0, self.fees, pcb=4.10, shipping=6.50)
        self.assertIsNone(bare["pcb"])
        self.assertAlmostEqual(full["total"], bare["total"] + 4.10 + 6.50)
        self.assertAlmostEqual(full["per_board"], full["total"] / 5)

    def test_cli_quote_per_board_count(self):
        d = tempfile.mkdtemp()
        bom = write(d, "bom.csv", "lcsc,qty\nC25804,1\n")
        out = pathlib.Path(d) / "cost.json"
        with contextlib.redirect_stdout(io.StringIO()) as s:
            code = jlc_cost.main([bom, "--smt-joints", "10", "--boards", "3,5", "--pcb-quote", "3=4.00,5=7.00",
                                  "--shipping", "6.5", "--json", str(out)], find=find)
        self.assertEqual(code, 0)
        orders = json.loads(out.read_text())["orders"]
        self.assertEqual([(o["pcb"], o["shipping"]) for o in orders], [(4.0, 6.5), (7.0, 6.5)])
        self.assertNotIn("bare PCBs", s.getvalue())

    def test_cli_says_what_the_total_leaves_out(self):
        d = tempfile.mkdtemp()
        bom = write(d, "bom.csv", "lcsc,qty\nC25804,1\n")
        with contextlib.redirect_stdout(io.StringIO()) as s:
            jlc_cost.main([bom, "--smt-joints", "10"], find=find)
        self.assertIn("Not included: bare PCBs (give --pcb-quote), shipping (give --shipping)", s.getvalue())

    def test_cli_rejects_a_quote_without_every_board_count(self):
        d = tempfile.mkdtemp()
        bom = write(d, "bom.csv", "lcsc,qty\nC25804,1\n")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            jlc_cost.main([bom, "--smt-joints", "10", "--boards", "3,5", "--pcb-quote", "5=7"], find=find)

    def test_missing_part_fails(self):
        d = tempfile.mkdtemp()
        bom = write(d, "bom.csv", "lcsc,qty\nC404,1\n")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(jlc_cost.main([bom, "--smt-joints", "10"], find=find), 1)

    def test_part_found_without_price_fails(self):
        d = tempfile.mkdtemp()
        bom = write(d, "bom.csv", "lcsc,qty\nC1,1\n")
        free = dict(ITEMS["C1"], componentPrices=[])
        with contextlib.redirect_stdout(io.StringIO()) as s:
            self.assertEqual(jlc_cost.main([bom, "--smt-joints", "10"], find=lambda code: free), 1)
        self.assertIn("no price", s.getvalue())


class Passives(unittest.TestCase):
    def test_uniroyal_codes(self):
        cases = {("10k", "0603"): "0603WAF1002T5E", ("0", "0402"): "0402WGF0000TCE", ("33", "0603"): "0603WAF330JT5E",
                 ("4.7M", "0603"): "0603WAF4704T5E", ("52.3k", "0603"): "0603WAF5232T5E", ("100", "0603"): "0603WAF1000T5E",
                 ("4.7", "0603"): "0603WAF047JT5E"}
        for (value, package), mpn in cases.items():
            self.assertEqual(passive_catalog.resistor_mpn(value, package), mpn)
        with self.assertRaises(ValueError):
            passive_catalog.resistor_mpn("10k", "0805")

    def test_prefers_basic_then_preferred_then_stock(self):
        items = [dict(componentModelEn="X1", componentLibraryType="expand", preferredComponentFlag=False,
                      stockCount=10 ** 6, componentCode="C10"),
                 dict(componentModelEn="X1", componentLibraryType="expand", preferredComponentFlag=True,
                      stockCount=10, componentCode="C11"),
                 dict(componentModelEn="X1-ALT", componentLibraryType="base", stockCount=10 ** 7, componentCode="C12")]
        self.assertEqual(passive_catalog.best(items, "x1")["componentCode"], "C11")
        items.append(dict(componentModelEn="X1", componentLibraryType="base", stockCount=5, componentCode="C13"))
        self.assertEqual(passive_catalog.best(items, "X1")["componentCode"], "C13")

    def test_cli_resolves_and_checks_stock(self):
        d = tempfile.mkdtemp()
        wanted = write(d, "wanted.csv", "key,mpn,resistor,package\nR_10k_0603,,10k,0603\nC_x,IC1,,\nC_gone,NOPE,,\n")
        out = pathlib.Path(d) / "p.json"

        def stub(mpn):
            return [i for i in ITEMS.values() if i["componentModelEn"] == mpn]
        with contextlib.redirect_stdout(io.StringIO()):
            code = passive_catalog.main([wanted, "--out", str(out), "--check"], find=stub)
        self.assertEqual(code, 1)                                       # C_gone not found, C_x stock 500 < 1000
        data = json.loads(out.read_text())
        self.assertEqual(data["R_10k_0603"]["lcsc"], "C25804")
        self.assertEqual(data["R_10k_0603"]["library"], "basic")
        self.assertEqual(data["C_x"]["library"], "extended")
        self.assertNotIn("C_gone", data)


if __name__ == "__main__":
    unittest.main()
