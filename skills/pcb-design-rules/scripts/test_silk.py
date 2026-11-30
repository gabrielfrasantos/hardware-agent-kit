import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import silk as S  # noqa: E402

BOARD = """(kicad_pcb
\t(version 20241229)
\t(generator "pcbnew")
\t(layers
\t\t(0 "F.Cu" signal)
\t\t(2 "B.Cu" signal)
\t\t(5 "F.SilkS" user)
\t\t(25 "Edge.Cuts" user)
\t\t(39 "User.1" user)
\t\t(41 "Cmts.User" user)
\t)
\t(footprint "R_0402"
\t\t(layer "F.Cu")
\t\t(at 10 10 0)
\t\t(property "Reference" "R1"
\t\t\t(at 0 0 0)
\t\t\t(layer "F.SilkS")
\t\t\t(effects (font (size 0.5 0.5) (thickness 0.08)))
\t\t)
\t\t(property "Value" "10k"
\t\t\t(at 0 1 0)
\t\t\t(layer "F.SilkS")
\t\t\t(effects (font (size 1 1) (thickness 0.15)))
\t\t)
\t\t(fp_text user "${REFERENCE}"
\t\t\t(at 0 0 0)
\t\t\t(layer "F.Fab")
\t\t\t(effects (font (size 0.5 0.5) (thickness 0.08)))
\t\t)
\t\t(fp_line (start -1.2 -0.6) (end 1.2 -0.6) (stroke (width 0.12) (type solid)) (layer "F.SilkS"))
\t\t(pad "1" smd rect (at -0.5 0) (size 0.6 0.6) (layers "F.Cu"))
\t\t(pad "2" smd rect (at 0.5 0) (size 0.6 0.6) (layers "F.Cu"))
\t)
\t(footprint "R_0402"
\t\t(layer "F.Cu")
\t\t(at 13 10 90)
\t\t(property "Reference" "R2"
\t\t\t(at 0 0 90)
\t\t\t(layer "F.SilkS")
\t\t\t(effects (font (size 1 1) (thickness 0.15)))
\t\t)
\t\t(pad "1" smd rect (at -0.5 0 90) (size 0.6 0.6) (layers "F.Cu"))
\t\t(pad "2" smd rect (at 0.5 0 90) (size 0.6 0.6) (layers "F.Cu"))
\t)
\t(gr_rect (start 0 0) (end 30 20) (layer "Edge.Cuts"))
\t(gr_text "Rev ${REVISION}"
\t\t(at 24 17 0)
\t\t(layer "F.SilkS")
\t\t(effects (font (size 1 1) (thickness 0.15)))
\t)
)
"""
TITLE = '\t(title_block\n\t\t(rev "B")\n\t)\n'
LOGO = """\t(footprint "Logo"
\t\t(layer "F.Cu")
\t\t(at 5 16 0)
\t\t(property "Reference" "G1"
\t\t\t(at 0 0 0)
\t\t\t(layer "F.SilkS")
\t\t\t(hide yes)
\t\t\t(effects (font (size 1 1) (thickness 0.15)))
\t\t)
\t\t(fp_poly (pts (xy -1 -1) (xy 1 -1) (xy 0 1)) (stroke (width 0.1) (type solid)) (fill yes) (layer "F.SilkS"))
\t)
"""


class Silk(unittest.TestCase):
    def test_text_box_contains_kicads_text(self):
        measured = [                                            # pcbnew 10.0.8 GetEffectiveTextShape().BBox()
            ("C408", 1, 0.15, 0, (-1.813, -0.668, 1.813, 0.530)),
            ("SW701", 1, 0.15, 90, (-0.620, -2.361, 0.530, 2.361)),
            ("FID702", 0.8, 0.12, 0, (-1.946, -0.496, 1.984, 0.424)),
            ("Q304", 1, 0.15, 270, (-0.625, -1.837, 0.668, 1.885)),
        ]
        for s, size, thick, ang, k in measured:
            o = S.text_box(0, 0, s, size, thick, ang)
            slack = (k[0] - o[0], k[1] - o[1], o[2] - k[2], o[3] - k[3])
            self.assertTrue(all(0 <= d <= 0.03 for d in slack), (s, ang, slack))

    def test_revision_text_and_logo(self):
        def gates(board, **kw):
            rows = S.check(board, 1.0, 0.15, 0.15, **kw)
            logo = rows.pop("_logo")
            return {k for k, v in rows.items() if v and k.startswith(("revision", "other_board", "logo"))}, logo
        self.assertEqual(gates(BOARD), (set(), []))
        no_rev = BOARD.replace("Rev ${REVISION}", "hello")
        self.assertEqual(gates(no_rev)[0], {"revision_missing", "other_board_text"})
        literal = BOARD.replace("\t(layers", TITLE + "\t(layers", 1).replace("Rev ${REVISION}", "REV B")
        self.assertEqual(gates(literal)[0], set(), "the title block's revision, written out, counts")
        self.assertEqual(gates(literal.replace("REV B", "REV C"))[0], {"revision_missing", "other_board_text"})
        twice = BOARD.replace("\t(gr_rect", "\t(gr_text \"v${REVISION}\" (at 4 4 0) (layer \"F.SilkS\")"
                                           " (effects (font (size 1 1) (thickness 0.15))))\n\t(gr_rect")
        self.assertEqual(gates(twice)[0], {"other_board_text"}, "one revision text only")
        outside = BOARD.replace("(at 24 17 0)", "(at 29.5 19.8 0)")
        self.assertEqual(gates(outside)[0], {"revision_placement"})
        self.assertEqual(gates(BOARD, require_logo=True)[0], {"logo_missing"})
        with_logo = BOARD.replace("\t(gr_rect", LOGO + "\t(gr_rect")
        self.assertEqual(gates(with_logo, require_logo=True), (set(), ["G1"]), "a logo's hidden reference is fine")
        self.assertEqual(gates(with_logo.replace("\t(gr_rect", LOGO.replace("G1", "G2") + "\t(gr_rect"))[0],
                         {"logos_extra"})

    def test_check_finds_the_problems(self):
        rows = S.check(BOARD, 1.0, 0.15, 0.15)
        self.assertIn("R1: '10k'", rows["other_silk_text"])
        self.assertTrue(any(r.startswith("R1 ") for r in rows["refs_small"]))
        self.assertIn("R1", rows["refs_on_pads"])
        self.assertIn("R2", rows["refs_on_pads"])

    def test_apply_leaves_only_clear_references(self):
        text, pos, failed, removed = S.apply(BOARD, 1.0, 0.15, 0.15)
        self.assertEqual(failed, [])
        self.assertEqual(sorted(pos), ["R1", "R2"])
        self.assertEqual(removed, ["User.1", "Cmts.User"])
        rows = S.check(text, 1.0, 0.15, 0.15)
        self.assertEqual({k: v for k, v in rows.items() if v}, {})
        self.assertIn('(property "Value" "10k"', text)
        value = text[text.index('(property "Value" "10k"'):]
        self.assertIn("(hide yes)", value[:value.index("\n\t\t)")])
        fab = text[text.index('(fp_text user "${REFERENCE}"'):]
        self.assertIn("(hide yes)", fab[:fab.index("\n\t\t)")])
        self.assertIn("(size 1 1)", text[text.index('(property "Reference" "R1"'):text.index('(property "Value"')])

    def test_apply_is_stable(self):
        once = S.apply(BOARD, 1.0, 0.15, 0.15)[0]
        twice = S.apply(once, 1.0, 0.15, 0.15)[0]
        self.assertEqual(S.check(twice, 1.0, 0.15, 0.15), S.check(once, 1.0, 0.15, 0.15))


if __name__ == "__main__":
    unittest.main()
