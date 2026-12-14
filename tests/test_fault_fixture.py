#!/usr/bin/env python3
"""The checks catch real faults on KiCad-saved routed boards (tests/fixtures/faults/make_boards.py).

faults.kicad_pcb has a C-D short, an A-B gap of 0.05 mm and a dangling stub on net A; clean.kicad_pcb is the same
board without them. Each check must report exactly the planted faults on one and none on the other.

Without KiCad the geometry-only path runs. The KiCad DRC path needs kicad-cli: it is skipped when there is none,
unless KIT_REQUIRE_KICAD=1 (CI's KiCad job), where a missing kicad-cli fails, so the DRC path can't be skipped
silently.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "faults"
SKILLS = ROOT / "skills"
PCB_RULES = SKILLS / "pcb-design-rules" / "scripts" / "pcb_rules.py"
REVIEW = SKILLS / "design-review" / "scripts" / "review.py"
CLI = os.environ.get("KICAD_CLI") or shutil.which("kicad-cli")
REQUIRE = os.environ.get("KIT_REQUIRE_KICAD") == "1"


def need_kicad(test):
    if CLI or REQUIRE:
        return test
    return unittest.skip("kicad-cli not found (set KIT_REQUIRE_KICAD=1 to fail instead)")(test)


def copy_board(name):
    """The board in a fresh folder: checks may write next to it."""
    d = pathlib.Path(tempfile.mkdtemp())
    shutil.copy(FIX / f"{name}.kicad_pcb", d / f"{name}.kicad_pcb")
    return d / f"{name}.kicad_pcb"


def check(name, *extra):
    board = copy_board(name)
    out = board.with_suffix(".json")
    args = [sys.executable, str(PCB_RULES), "check", str(board), "--fab", "jlcpcb", "--json", str(out), *extra]
    if CLI and "--no-drc" not in extra:
        args += ["--kicad-cli", CLI]
    r = subprocess.run(args, capture_output=True, text=True)
    if not out.exists():
        raise AssertionError(f"pcb_rules.py wrote no report:\n{r.stdout}\n{r.stderr}")
    return json.loads(out.read_text())


def nets_in(rows):
    """The net pairs named in example rows ('track C F.Cu / track D ...' or '... Track [C] ...; Track [D] ...')."""
    pairs = set()
    for row in rows:
        names = [n for n in "ABCD" if f"track {n} " in row or f"[{n}]" in row]
        pairs.add("".join(sorted(names)))
    return pairs


class GeometryOnly(unittest.TestCase):
    """--no-drc: the script's own copper check, no KiCad."""

    def test_faults_are_caught(self):
        d = check("faults", "--no-drc")
        m = d["metrics"]
        self.assertEqual((m["shorts"], m["clearance_violations"]), (3, 3))
        self.assertEqual(nets_in(d["examples"]["shorts"]), {"CD"})
        self.assertEqual(nets_in(d["examples"]["clearance_violations"]), {"AB"})
        self.assertTrue(any(f.startswith("shorts =") for f in d["failures"]))
        self.assertTrue(any(f.startswith("clearance_violations =") for f in d["failures"]))

    def test_clean_board_has_no_copper_fault(self):
        m = check("clean", "--no-drc")["metrics"]
        self.assertEqual((m["shorts"], m["clearance_violations"]), (0, 0))


@need_kicad
class KicadDrc(unittest.TestCase):
    """The default path: KiCad DRC on a refilled copy, with the fab floor rules."""

    def setUp(self):
        if not CLI:
            self.fail("KIT_REQUIRE_KICAD=1 but kicad-cli was not found")

    def test_faults_are_caught(self):
        d = check("faults")
        m = d["metrics"]
        self.assertEqual((m["shorts"], m["clearance_violations"], m["below_fab_minimum"], m["dangling"]),
                         (3, 3, 3, 1))
        self.assertEqual(nets_in(d["examples"]["shorts"]), {"CD"})
        self.assertEqual(nets_in(d["examples"]["clearance_violations"]), {"AB"})
        self.assertTrue(any(f.startswith("DRC:") for f in d["failures"]), d["failures"])

    def test_clean_board_passes_drc(self):
        d = check("clean")
        m = d["metrics"]
        self.assertEqual((m["shorts"], m["clearance_violations"], m["below_fab_minimum"], m["dangling"]),
                         (0, 0, 0, 0))
        self.assertFalse(any(f.startswith("DRC:") for f in d["failures"]), d["failures"])

    def test_review_reports_the_faults_as_blockers(self):
        board = copy_board("faults")
        out = board.parent / "review"
        subprocess.run([sys.executable, str(REVIEW), str(board), "--out", str(out), "--fab", "jlcpcb",
                        "--kicad-cli", CLI, "--skip", "erc,stock"], capture_output=True, text=True)
        data = json.loads((out / "findings.json").read_text())
        self.assertEqual(data["checks"]["rules"]["status"], "completed")
        blockers = {f["check"] for f in data["findings"] if f["severity"] == "BLOCKER"}
        self.assertLessEqual({"shorts", "clearance_violations", "below_fab_minimum"}, blockers)


if __name__ == "__main__":
    unittest.main()
