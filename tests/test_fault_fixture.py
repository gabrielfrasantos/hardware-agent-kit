#!/usr/bin/env python3
"""The checks catch real faults on KiCad-saved routed boards (tests/fixtures/faults/make_boards.py).

faults.kicad_pcb has a C-D short, an A-B gap of 0.05 mm and a dangling stub on net A; clean.kicad_pcb is the same
board without them. Each check must report exactly the planted faults on one and none on the other.
erc/erc_silenced.kicad_sch has two unconnected pins in a project that sets that ERC check to "ignore": the review
must still report them. A board saved with a stale zone fill must export the fill KiCad would make now.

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
import contextlib
import io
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


@need_kicad
class SilencedErc(unittest.TestCase):
    """The project's ERC settings can't hide a connection error from the review."""

    def setUp(self):
        if not CLI:
            self.fail("KIT_REQUIRE_KICAD=1 but kicad-cli was not found")

    def test_ignored_check_is_run_anyway(self):
        d = pathlib.Path(tempfile.mkdtemp())
        shutil.copytree(FIX / "erc", d / "erc")
        out = d / "review"
        skip = "schematic,library,rules,netclasses,placement,blocks,cost,stock"
        subprocess.run([sys.executable, str(REVIEW), str(d / "erc" / "erc_silenced.kicad_sch"), "--out", str(out),
                        "--kicad-cli", CLI, "--skip", skip], capture_output=True, text=True)
        data = json.loads((out / "findings.json").read_text())
        self.assertEqual(data["checks"]["erc"]["status"], "completed")
        pins = [f for f in data["findings"] if f["check"] == "erc:pin_not_connected"]
        self.assertEqual([f["severity"] for f in pins], ["MAJOR", "MAJOR"])
        note = [f for f in data["findings"] if f["check"] == "erc_settings"]
        self.assertEqual(len(note), 1)
        self.assertIn("pin_not_connected", note[0]["message"])
        pro = json.loads((d / "erc" / "erc_silenced.kicad_pro").read_text())
        self.assertEqual(pro["erc"]["rule_severities"], {"pin_not_connected": "ignore"}, "the project is untouched")


@need_kicad
class StaleFill(unittest.TestCase):
    """A zone filled, then a track of another net added through it without a refill: the fill in the file shorts
    the track. The fab Gerbers must show the fill KiCad makes now (the one check passed), not the saved one."""

    ZONE = ('\t(zone (net "A") (layer "B.Cu") (uuid "2f000000-0000-4000-8000-000000000001") (hatch edge 0.5)\n'
            '\t\t(connect_pads (clearance 0.3)) (min_thickness 0.25) (filled_areas_thickness no)\n'
            '\t\t(fill yes (thermal_gap 0.5) (thermal_bridge_width 0.5))\n'
            '\t\t(polygon (pts (xy 1 1) (xy 39 1) (xy 39 29) (xy 1 29))))\n')
    TRACK = ('\t(segment (start 5 15) (end 35 15) (width 1) (layer "B.Cu") (net "B")'
             ' (uuid "2f000000-0000-4000-8000-000000000002"))\n')

    def setUp(self):
        if not CLI:
            self.fail("KIT_REQUIRE_KICAD=1 but kicad-cli was not found")

    @staticmethod
    def append(path, item):
        text = path.read_text()
        end = text.rstrip().rfind(")")
        path.write_text(text[:end] + item + ")\n")

    @staticmethod
    def copper(folder):
        """The bottom copper Gerber without the lines that change from run to run."""
        f = next(pathlib.Path(folder).glob("*.gbl"))
        return [l for l in f.read_text().splitlines() if not l.startswith(("%TF.CreationDate", "G04 Created"))]

    def refill(self, board):
        subprocess.run([CLI, "pcb", "drc", "--refill-zones", "--save-board", "-o", os.devnull, str(board)],
                       capture_output=True, check=True)

    def test_export_plots_a_fresh_fill(self):
        sys.path.insert(0, str(SKILLS / "hardware-project" / "scripts"))
        import export_jlcpcb as E
        stale = copy_board("clean")
        self.append(stale, self.ZONE)
        self.refill(stale)
        self.append(stale, self.TRACK)                      # saved without a refill: the fill is now stale
        fresh = stale.parent / "fresh" / stale.name
        fresh.parent.mkdir()
        shutil.copy(stale, fresh)
        self.refill(fresh)
        saved = E.GERBER_DIR, E.PCB_FILE
        E.GERBER_DIR, E.PCB_FILE = stale.parent / "gerbers", stale
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(E.export_gerbers(CLI), [])
        finally:
            E.GERBER_DIR, E.PCB_FILE = saved
        ref = stale.parent / "ref"
        subprocess.run([CLI, "pcb", "export", "gerbers", "-l", "B.Cu", "-o", str(ref) + os.sep, str(fresh)],
                       capture_output=True, check=True)
        plain = stale.parent / "plain"
        subprocess.run([CLI, "pcb", "export", "gerbers", "-l", "B.Cu", "-o", str(plain) + os.sep, str(stale)],
                       capture_output=True, check=True)
        body = lambda lines: [l for l in lines if not l.startswith("%TF.ProjectId")]    # noqa: E731
        self.assertNotEqual(body(self.copper(plain)), body(self.copper(ref)), "the saved fill must be stale")
        self.assertEqual(body(self.copper(stale.parent / "gerbers")), body(self.copper(ref)))


if __name__ == "__main__":
    unittest.main()
