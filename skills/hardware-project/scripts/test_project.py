#!/usr/bin/env python3
"""Self-test for the hardware-project scripts. Run: python3 test_project.py (no KiCad or network needed)."""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import jlc_stock  # noqa: E402
import project  # noqa: E402
import revision  # noqa: E402
import scaffold  # noqa: E402
import trace  # noqa: E402

ARGS = ["--name", "motor-ctl", "--title", "motor-ctl: test", "--firmware", "acme/motor-fw", "--owner", "acme"]


def quiet(fn, *a):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = fn(*a)
    return code, out.getvalue()


class Project(unittest.TestCase):
    def test_root_and_board(self):
        d = pathlib.Path(tempfile.mkdtemp()).resolve()
        (d / "hardware" / "b1").mkdir(parents=True)
        (d / "hardware" / "b1" / "b1.kicad_pro").write_text("{}")
        (d / "hardware" / "lib").mkdir()
        (d / "hardware" / "lib" / "other.kicad_pro").write_text("{}")      # name does not match its folder
        subprocess.run(["git", "init", "-q", str(d)], check=True)
        cwd = os.getcwd()
        try:
            os.chdir(d / "hardware")
            self.assertEqual(project.root(), d)
            self.assertEqual(project.boards(), ["b1"])
            self.assertEqual(project.default_board(), "b1")
            nested = d / "examples" / "e1"
            (nested / "hardware" / "e1").mkdir(parents=True)
            (nested / "hardware" / "e1" / "e1.kicad_pro").write_text("{}")
            (nested / "docs").mkdir()
            os.chdir(nested / "docs")
            self.assertEqual(project.root(), nested)
            os.chdir(d / "hardware")
            os.environ["HW_BOARD"] = "b2"
            self.assertEqual(project.default_board(), "b2")
        finally:
            os.environ.pop("HW_BOARD", None)
            os.chdir(cwd)


class Trace(unittest.TestCase):
    def repo(self, reqs, decs):
        d = pathlib.Path(tempfile.mkdtemp())
        (d / "docs").mkdir()
        (d / "docs" / "requirements.md").write_text("| ID | R | Source | Verify |\n|---|---|---|---|\n" + reqs)
        (d / "docs" / "decisions.md").write_text("| ID | D | Rejected | Why |\n|---|---|---|---|\n" + decs)
        return d

    def test_clean(self):
        d = self.repo("| HW-PWR-001 | 12 V | D-001 | R, S1 |\n| HW-RF-001 | link | REQ-BLE-001 | B (VNA, RSSI) |\n",
                      "| D-001 | 3S | 2S | why |\n")
        r = trace.check(d)
        self.assertEqual((r["requirements"], r["decisions"], r["errors"]), (2, 1, []))

    def test_errors_and_warnings(self):
        d = self.repo("| HW-PWR-001 | a | D-002 | R |\n| HW-PWR-001 | b | D-009 | X |\n| HW-IF-001 | c |  | R |\n",
                      "| D-001 | x | y | z. **Superseded by D-002 (2026-11-13).** |\n| D-002 | x | y | z |\n| D-002 | dup | | |\n")
        r = trace.check(d)
        text = "\n".join(r["errors"])
        for want in ("HW-PWR-001 also on line", "cites D-009", "verification 'X'", "HW-IF-001 has no source",
                     "D-002 also on line"):
            self.assertIn(want, text)
        d = self.repo("| HW-PWR-001 | a | D-001 | R |\n", "| D-001 | x | y | Superseded by D-002 |\n| D-002 | x | y | z |\n")
        self.assertTrue(any("superseded by D-002" in w for w in trace.check(d)["warnings"]))

    def test_long_decision_row_warns(self):
        long_row = "| D-001 | " + "word " * 81 + "| y | z. **Superseded by D-002 (2026-12-12).** |\n"
        d = self.repo("| HW-PWR-001 | a | D-002 | R |\n", long_row + "| D-002 | x | y | z |\n")
        warnings = trace.check(d)["warnings"]
        self.assertTrue(any("D-001 has 83 words (limit 80" in w for w in warnings), warnings)
        self.assertFalse(any("D-002 has" in w for w in warnings))

    def test_missing_inputs_fail(self):
        missing = pathlib.Path(tempfile.mkdtemp()) / "not-a-repo"
        code, out = quiet(trace.main, ["--root", str(missing)])
        self.assertEqual(code, 1)
        self.assertIn(str(missing), out)                                  # the resolved path is printed
        self.assertIn("not found", out)
        self.assertNotIn("PASS", out)
        d = self.repo("| HW-PWR-001 | a | D-001 | R |\n", "| D-001 | x | y | z |\n")
        (d / "docs" / "requirements.md").unlink()
        code, out = quiet(trace.main, ["--root", str(d)])
        self.assertEqual(code, 1)
        self.assertIn(f"requirements.md: missing ({d / 'docs' / 'requirements.md'})", out)

    def test_unrecognized_and_empty_tables(self):
        d = self.repo("| REQ-1 | a | D-001 | R |\n| HW-PWR-1a | b | D-001 | R |\n", "| D-001 | x | y | z |\n")
        r = trace.check(d)
        self.assertEqual(r["requirements"], 0)
        self.assertTrue(any("no recognized requirement" in e and "REQ-1" in e for e in r["errors"]), r["errors"])
        empty = self.repo("", "")
        self.assertTrue(any("no requirements" in e for e in trace.check(empty)["errors"]))
        r = trace.check(empty, allow_empty=True)                          # a fresh scaffold, on purpose
        self.assertEqual(r["errors"], [])
        self.assertTrue(any("no requirements" in w for w in r["warnings"]))
        mixed = self.repo("| HW-PWR-001 | a | D-001 | R |\n| HW-PWR-02b | b | D-001 | R |\n", "| D-001 | x | y | z |\n")
        r = trace.check(mixed)
        self.assertEqual(r["errors"], [])
        self.assertTrue(any("'HW-PWR-02b'" in w for w in r["warnings"]), r["warnings"])

    def test_firmware_ids(self):
        d = self.repo("| HW-DRV-001 | a | REQ-DRIVE-002, REQ-DRIVE-099 | R |\n", "")
        fw = pathlib.Path(tempfile.mkdtemp())
        (fw / "req.yaml").write_text("- id: REQ-DRIVE-002\n")
        errors = trace.check(d, fw)["errors"]
        self.assertEqual(len(errors), 1)
        self.assertIn("REQ-DRIVE-099", errors[0])

    def test_bringup_closes_every_b_requirement(self):
        d = self.repo("| HW-PWR-001 | rails | D-001 | R, B (B1) |\n| HW-RF-001 | link | D-001 | B (B2) |\n"
                      "| HW-MEC-001 | size | D-001 | R |\n", "| D-001 | x | y | z |\n")
        bring = d / "docs" / "bringup.md"
        bring.write_text("| # | Step | Closes | Pass | Result |\n|---|---|---|---|---|\n"
                         "| B1 | rails | HW-PWR-001 | ok | |\n| B2 | VNA | HW-RF-001 | ok | |\n")
        r = trace.check(d)
        self.assertEqual((r["errors"], r["bringup_steps"]), ([], 2))
        self.assertFalse([w for w in r["warnings"] if "bring" in w], r["warnings"])
        bring.write_text("| # | Step | Closes | Pass | Result |\n|---|---|---|---|---|\n"
                         "| B1 | rails | HW-PWR-001, HW-XX-009 | ok | |\n")
        w = [x for x in trace.check(d)["warnings"] if "bring" in x or "step" in x]
        self.assertEqual(len(w), 3, w)                    # RF not closed, B2 missing, HW-XX-009 unknown
        self.assertTrue(any("HW-RF-001 is verified by bring-up" in x for x in w))
        self.assertTrue(any("step B2" in x for x in w))
        self.assertTrue(any("HW-XX-009" in x for x in w))
        bring.unlink()
        self.assertTrue(any("bringup.md: missing" in x for x in trace.check(d)["warnings"]))

    def test_firmware_ids_of_any_shape(self):
        d = self.repo("| HW-DRV-001 | a | REQ-MOTOR-OC-001, REQ-12, REQ-X-9 | R |\n", "")
        fw = pathlib.Path(tempfile.mkdtemp())
        (fw / "req.md").write_text("REQ-MOTOR-OC-001 and REQ-12.\n")
        errors = trace.check(d, fw)["errors"]
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("REQ-X-9", errors[0])


class Stock(unittest.TestCase):
    PARTS = {
        "C1": dict(componentCode="C1", stockCount=10000, componentLibraryType="base", componentModelEn="CL10B104KB8NNNC",
                   componentPrices=[{"productPrice": 0.002}], componentSpecificationEn="0603"),
        "C2": dict(componentCode="C2", stockCount=50, componentLibraryType="expand", componentModelEn="TPS54302DDCR",
                   componentPrices=[{"productPrice": 0.4}], componentSpecificationEn="SOT-23-6"),
        "C3": dict(componentCode="C3", stockCount=900, componentLibraryType="expand", componentModelEn="TPS54302DDCR",
                   componentPrices=[{"productPrice": 0.4}], componentSpecificationEn="SOT-23-6"),
    }

    def check(self, *rows):
        return jlc_stock.check_rows(list(rows), boards=5, attrition=0.1, find=self.PARTS.get)

    def test_shrink_packages_compare_by_body(self):
        # TI DCT: KiCad SSOP-8 2.95x2.8, LCSC "MSOP-8-2.8mm" (C18213, SN74LVC3G17DCTR)
        pc = jlc_stock.package_check
        self.assertEqual(pc("Package_SO:SSOP-8_2.95x2.8mm_P0.65mm", "MSOP-8-2.8mm")[0], "ok")
        self.assertEqual(pc("Package_SO:SSOP-8_5.3x6.2mm_P0.65mm", "MSOP-8-2.8mm")[0], "mismatch")
        self.assertEqual(pc("Package_SO:TSSOP-8_4.4x3mm_P0.65mm", "MSOP-8")[0], "unverified")
        self.assertEqual(pc("Package_SO:SSOP-8_2.95x2.8mm_P0.65mm", "SOIC-8")[0], "mismatch")

    def test_vendor_names_for_sot23(self):
        pc = jlc_stock.package_check
        self.assertEqual(pc("Package_TO_SOT_SMD:SOT-23-5", "SOT-25-5")[0], "ok")
        self.assertEqual(pc("Package_TO_SOT_SMD:SOT-23-6", "SOT-26")[0], "ok")
        self.assertEqual(pc("Package_TO_SOT_SMD:SOT-23-6", "SOT-25-5")[0], "mismatch")

    def test_package_lifecycle_and_alternates(self):
        ok = dict(lcsc="C1", mpn="CL10B104KB8NNNC", qty="4", footprint="C_0603_1608Metric")
        report, problems, notes = self.check(ok)
        self.assertEqual((problems, report[0]["status"], report[0]["package_check"]), (0, "ok", "ok"))
        wrong = dict(ok, footprint="C_0402_1005Metric")
        self.assertIn("PACKAGE MISMATCH (chip 0402 vs 0603)", self.check(wrong)[0][0]["status"])
        eol = dict(ok, lifecycle="NRND")
        self.assertIn("LIFECYCLE NRND", self.check(eol)[0][0]["status"])
        single = dict(lcsc="C2", mpn="TPS54302DDCR", qty="1", footprint="SOT-23-6")
        report, problems, notes = self.check(single)
        self.assertEqual(problems, 0)
        self.assertTrue(any("no alternate" in n for n in notes))
        report, _, notes = self.check(dict(single, alt_lcsc="C3; C404"))
        self.assertEqual(report[0]["alternates"], {"C3": 900, "C404": None})
        self.assertFalse(any("no alternate" in n for n in notes))

    def test_mpn_must_match_the_whole_part_number(self):
        m = jlc_stock.mpn_matches
        self.assertTrue(m("TPS54302DDCR", "tps54302-ddcr"))                # case and punctuation
        self.assertTrue(m("TPS54302DDC", "TPS54302DDCR"))                   # reel suffix
        self.assertFalse(m("STM32F103C8T6", "STM32F103RBT6"))              # same family, other part
        self.assertFalse(m("RC0603FR-0710KL", "RC0603FR-07100KL"))         # 10 k vs 100 k
        self.assertFalse(m("STM32", "STM32F103C8T6"))                      # a family is not a part
        wrong = dict(lcsc="C2", mpn="TPS54302DDCT", qty="100", footprint="SOT-23-6")
        status = self.check(wrong)[0][0]["status"]
        self.assertIn("MPN MISMATCH", status)
        self.assertIn("LOW STOCK", status)                                  # both reported, not one hiding the other

    def test_part_without_a_price_is_flagged(self):
        parts = dict(self.PARTS, C9=dict(self.PARTS["C1"], componentCode="C9", componentPrices=[]))
        report, problems, _ = jlc_stock.check_rows([dict(lcsc="C9", mpn="CL10B104KB8NNNC", qty="1")], find=parts.get)
        self.assertEqual(problems, 1)
        self.assertIn("NO PRICE", report[0]["status"])

class Scaffold(unittest.TestCase):
    def test_new_repo(self):
        d = pathlib.Path(tempfile.mkdtemp()) / "repo"
        code, out = quiet(scaffold.main, [str(d)] + ARGS)
        self.assertEqual(code, 0)
        self.assertIn("no AGENTS.md", out)
        for f in (".gitignore", "README.md", "PROJECT_CONTEXT.md",
                  "docs/requirements.md", "docs/plan.md", "docs/production-test.md", "pin-data/pin-needs.txt",
                  "scripts/schgen/config.py"):
            self.assertTrue((d / f).exists(), f)
        self.assertEqual(json.loads((d / "hardware/motor-ctl/motor-ctl.kicad_pro").read_text())["meta"]["filename"],
                         "motor-ctl.kicad_pro")
        for f in d.rglob("*"):
            if f.is_file():
                self.assertNotIn("{{", f.read_text(), f)
        reqs = (d / "docs/requirements.md").read_text()
        for rid in ("HW-MEC-001", "HW-MEC-002", "HW-ENV-001", "HW-ENV-002"):
            self.assertIn(f"| {rid} |", reqs)
        self.assertFalse((d / ".claude").exists())
        self.assertEqual(trace.check(d)["errors"], [])

    def test_fills_agents_md_repo_sections(self):
        d = pathlib.Path(tempfile.mkdtemp())
        shared = "<!-- hw-shared:begin 0.1.0 sha256:0 -->\nsee review_exports/<board>/\n<!-- hw-shared:end -->\n"
        (d / "AGENTS.md").write_text(f"# x\n\n{shared}\n## Domain\n\n- Board: <title>.\n- Fab: <fab>, <layers>\n"
                                     "B=hardware/<board>/<board>.kicad_pcb\n")
        self.assertEqual(quiet(scaffold.main, [str(d)] + ARGS)[0], 0)
        text = (d / "AGENTS.md").read_text()
        self.assertIn(shared, text)
        self.assertIn("B=hardware/motor-ctl/motor-ctl.kicad_pcb", text)
        self.assertNotIn("<fab>", text)

    def test_without_firmware(self):
        d = pathlib.Path(tempfile.mkdtemp()) / "repo"
        args = [a for a in ARGS if a not in ("--firmware", "acme/motor-fw")]
        self.assertEqual(quiet(scaffold.main, [str(d)] + args)[0], 0)
        self.assertIn("Firmware: none", (d / "PROJECT_CONTEXT.md").read_text())

    def test_never_overwrites(self):
        d = pathlib.Path(tempfile.mkdtemp())
        (d / "README.md").write_text("mine")
        code, out = quiet(scaffold.main, [str(d)] + ARGS)
        self.assertEqual((d / "README.md").read_text(), "mine")
        self.assertIn("= kept README.md", out)

    def test_refuses_bad_input(self):
        with self.assertRaises(SystemExit):
            quiet(scaffold.main, ["/tmp/x", "--name", "Bad_Name", "--title", "t", "--firmware", "f"])
        with self.assertRaises(SystemExit):
            quiet(scaffold.main, ["/tmp/x", "--name", "ok", "--title", "t", "--firmware", "f", "--fab", "nofab"])


class Scripts(unittest.TestCase):
    def test_help_runs_without_kicad(self):
        names = ["export_review", "export_jlcpcb", "export_release", "export_bom", "jlc_stock", "fetch_datasheet"]
        if importlib.util.find_spec("pymupdf"):
            names.append("visual_diff")
        for name in names:
            r = subprocess.run([sys.executable, str(HERE / f"{name}.py"), "--help"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{name}: {r.stderr[-300:]}")

    def test_release_has_the_step_model(self):
        import export_release as E
        seen, real = [], E.run
        E.run = lambda cli, args, label: seen.append(args) or True
        try:
            E.export_step("kicad-cli")
        finally:
            E.run = real
        args = seen[0]
        self.assertEqual(args[:3], ["pcb", "export", "step"])
        self.assertEqual(pathlib.Path(args[args.index("-o") + 1]).name, f"{E.PROJECT_NAME}.step")
        self.assertEqual(args[-1], str(E.PCB_FILE))
        src = (HERE / "export_release.py").read_text()
        self.assertLess(src.index("    export_step(cli)"), src.index("    zip_path = zip_bundle(version)"))

    def test_bom_export_uses_the_given_kicad_cli(self):
        # kicad-cli is often not on PATH on Windows: the BOM step must get the path the export was given
        import export_bom
        import export_jlcpcb
        import export_release
        seen, real = [], export_bom.main
        export_bom.main = lambda: seen.append(list(sys.argv))
        try:
            for mod in (export_jlcpcb, export_release):
                with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(io.StringIO()):
                    self.assertTrue(mod.run_export_bom(pathlib.Path("b.kicad_sch"), pathlib.Path(td), r"C:\KiCad\kicad-cli.exe"))
        finally:
            export_bom.main = real
        self.assertEqual([a[-2:] for a in seen], [["--kicad-cli", r"C:\KiCad\kicad-cli.exe"]] * 2)
        with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertFalse(export_jlcpcb.run_export_bom(pathlib.Path(td) / "b.kicad_sch", pathlib.Path(td),
                                                          str(pathlib.Path(td) / "no-such-kicad-cli")))
        self.assertIn("[FAIL]", out.getvalue())


def fake_cli(td, body):
    """An executable standing in for kicad-cli: `body` is Python run with argv; `out` is the -o path."""
    path = pathlib.Path(td) / "fake-kicad-cli"
    path.write_text(f"#!{sys.executable}\nimport sys\nargv = sys.argv[1:]\n"
                    "out = argv[argv.index('-o') + 1] if '-o' in argv else None\n" + body)
    path.chmod(0o755)
    return str(path)


def fp(ref, attrs="smd", fields=None, pads=True):
    props = "".join(f'\t\t(property "{k}" "{v}")\n' for k, v in (fields or {}).items())
    return (f'\t(footprint "lib:R_0402"\n\t\t(layer "F.Cu")\n\t\t(at 0 0)\n\t\t(property "Reference" "{ref}")\n{props}'
            + (f"\t\t(attr {attrs})\n" if attrs else "")
            + ('\t\t(pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu"))\n' if pads else "") + "\t)\n")


ASSEMBLY_BOARD = ('(kicad_pcb\n\t(version 20260206)\n'
                  + fp("R1") + fp("R2") + fp("R3", "smd exclude_from_pos_files exclude_from_bom dnp")
                  + fp("J1", "through_hole", {"Assembly": "hand"})
                  + fp("G1", "board_only exclude_from_pos_files exclude_from_bom", pads=False) + ")\n")
BOM_HEAD = "Comment,Designator,Footprint,LCSC Part #\n"
CPL_HEAD = "Designator,Val,Package,Mid X,Mid Y,Rotation,Layer\n"


@unittest.skipIf(os.name == "nt", "fake kicad-cli is a script with a shebang")
class Assembly(unittest.TestCase):
    def setUp(self):
        import assembly
        self.A = assembly
        self.td = pathlib.Path(tempfile.mkdtemp())
        self.pcb = self.td / "b.kicad_pcb"
        self.pcb.write_text(ASSEMBLY_BOARD)

    def package(self, bom_rows, cpl_rows):
        (self.td / "bom.csv").write_text(BOM_HEAD + "".join(r + "\n" for r in bom_rows))
        (self.td / "cpl.csv").write_text(CPL_HEAD + "".join(r + "\n" for r in cpl_rows))
        return self.A.check_package(self.pcb, self.td / "bom.csv", self.td / "cpl.csv")

    def test_blank_lcsc_is_reported_not_silently_dropped(self):
        cli = fake_cli(self.td, "open(out, 'w').write('Reference,Value,Footprint,LCSC,MPN,Qty\\n"
                                "R1,10k,R_0402,C25744,,1\\nR2,1k,R_0402,,,1\\n')\n")
        import export_release
        with contextlib.redirect_stdout(io.StringIO()) as log:
            self.assertTrue(export_release.run_export_bom(self.td / "b.kicad_sch", self.td, cli))
        self.assertIn("no LCSC number", log.getvalue())
        self.assertIn("R2", log.getvalue())
        self.assertNotIn("R2", (self.td / "bom" / "bom_jlc.csv").read_text())

    def test_every_fitted_part_is_in_the_bom_and_the_cpl(self):
        ok = self.package(["10k,R1,R_0402,C25744", "1k,R2,R_0402,C11702"],
                          ["R1,10k,R_0402,1,2,0,Top", "R2,1k,R_0402,3,4,90,Bottom", "J1,conn,J,5,6,0,Top"])
        self.assertEqual(ok["errors"], [])
        self.assertIn("J1", " ".join(ok["notes"]))                       # hand-fitted: named, not an error
        bad = self.package(["10k,R1,R_0402,C25744"], ["R1,10k,R_0402,1,2,0,Top"])
        self.assertEqual(len(bad["errors"]), 2, bad["errors"])
        self.assertTrue(all("R2" in e for e in bad["errors"]))
        self.assertFalse(any(r in " ".join(bad["errors"]) for r in ("R3", "J1", "G1")))   # DNP, hand, board-only

    def test_bom_line_for_a_part_not_fitted_on_the_board(self):
        res = self.package(["10k,\"R1,R3\",R_0402,C25744", "1k,R2,R_0402,C11702"],
                           ["R1,10k,R_0402,1,2,0,Top", "R2,1k,R_0402,3,4,90,Top"])
        self.assertEqual(len(res["errors"]), 1, res["errors"])
        self.assertIn("R3", res["errors"][0])

    def test_unreadable_files_are_errors(self):
        (self.td / "bom.csv").write_text("Value,Ref\n10k,R1\n")
        res = self.A.check_package(self.pcb, self.td / "bom.csv", self.td / "missing.csv")
        self.assertTrue(any("bom.csv" in e and "LCSC Part #" in e for e in res["errors"]), res["errors"])
        self.assertTrue(any("missing.csv" in e for e in res["errors"]), res["errors"])
        res = self.package(["10k,R1,R_0402,C25744", "1k,R2,R_0402,C11702"],
                           ["R1,10k,R_0402,1,2,0,Top", "R2,1k,R_0402,x,4,90,Side"])
        self.assertTrue(any("R2" in e and "Mid X" in e for e in res["errors"]), res["errors"])
        self.assertTrue(any("R2" in e and "Layer" in e for e in res["errors"]), res["errors"])

    def test_release_fails_when_the_placement_file_is_missing(self):
        import export_release as E
        saved = E.STAGE_DIR, E.PCB_FILE
        E.STAGE_DIR, E.PCB_FILE = self.td, self.pcb
        E.FAILED.clear()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                E.export_cpl(fake_cli(self.td, "pass\n"))                # exit 0, no file
            self.assertEqual(len(E.FAILED), 1)
            self.assertIn("Placement", E.FAILED[0])
            E.FAILED.clear()
            self.package(["10k,R1,R_0402,C25744"], ["R1,10k,R_0402,1,2,0,Top"])
            with contextlib.redirect_stdout(io.StringIO()):
                E.check_assembly()
            self.assertEqual(len(E.FAILED), 2)                          # R2: not in the BOM, not in the CPL
            self.assertTrue(all("R2" in f for f in E.FAILED))
        finally:
            E.STAGE_DIR, E.PCB_FILE = saved
            E.FAILED.clear()


@unittest.skipIf(os.name == "nt", "fake kicad-cli is a script with a shebang")
class FabExport(unittest.TestCase):
    """A failed or empty Gerber/drill plot must never become a zip to upload."""
    BODY = ("import os\nkind = argv[2]\n"
            "if kind == 'gerbers' and {g}: open(os.path.join(out, 'b-F_Cu.gtl'), 'w').write('G04*')\n"
            "if kind == 'drill' and {d}: open(os.path.join(out, 'b-PTH.drl'), 'w').write('M48')\n"
            "sys.exit(3 if kind == '{fail}' else 0)\n")

    def plot(self, g=True, d=True, fail=""):
        import export_jlcpcb as E
        td = pathlib.Path(tempfile.mkdtemp())
        pcb = td / "b.kicad_pcb"
        pcb.write_text(PCB)
        saved = E.GERBER_DIR, E.PCB_FILE
        E.GERBER_DIR, E.PCB_FILE = td / "gerbers", pcb
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return E.export_gerbers(fake_cli(td, self.BODY.format(g=g, d=d, fail=fail)))
        finally:
            E.GERBER_DIR, E.PCB_FILE = saved

    def test_complete_plot_has_no_problem(self):
        self.assertEqual(self.plot(), [])

    def test_failed_or_empty_steps_are_problems(self):
        self.assertEqual(self.plot(fail="drill"), ["drill export failed"])
        self.assertEqual(self.plot(fail="gerbers"), ["Gerber export failed"])
        self.assertEqual(self.plot(d=False), ["no drill file in the output"])          # exit 0, no file
        self.assertEqual(self.plot(g=False), ["no copper Gerber in the output"])

    def test_main_builds_no_zip_after_a_problem(self):
        src = (HERE / "export_jlcpcb.py").read_text()
        self.assertLess(src.index("if fab_problems:"), src.index("zip_path = zip_gerbers()"))


PCB = """(kicad_pcb
\t(version 20260206)
\t(generator "pcbnew")
\t(layers
\t\t(0 "F.Cu" signal)
\t\t(5 "F.SilkS" user)
\t\t(25 "Edge.Cuts" user)
\t)
\t(gr_rect (start 0 0) (end 40 30) (layer "Edge.Cuts"))
)
"""


class Revision(unittest.TestCase):
    def repo(self, rev="B"):
        d = pathlib.Path(tempfile.mkdtemp())
        (d / "scripts" / "schgen").mkdir(parents=True)
        (d / "scripts" / "schgen" / "config.py").write_text(f'DATE, REV, COMPANY = "2026-11-30", "{rev}", "acme"\n')
        hw = d / "hardware" / "b1"
        hw.mkdir(parents=True)
        (hw / "b1.kicad_pro").write_text("{}")
        (hw / "b1.kicad_sch").write_text(f'(kicad_sch\n\t(title_block\n\t\t(title "b1")\n\t\t(rev "{rev}")\n\t)\n)\n')
        (hw / "b1.kicad_pcb").write_text(PCB)
        subprocess.run(["git", "init", "-q"], cwd=d, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x"],
                       cwd=d, check=True)
        return d

    def test_apply_then_check_and_tag(self):
        d = self.repo()
        errors = revision.check(d, "b1")
        self.assertEqual(len(errors), 2, errors)                       # board title block and silkscreen text
        self.assertEqual(revision.apply(d, "b1"), ("B", True))
        self.assertEqual(revision.apply(d, "b1"), ("B", False), "a second apply adds no second text")
        self.assertEqual(revision.check(d, "b1"), [])
        self.assertEqual(revision.expected_tag("b1", "B"), "b1-vB")
        self.assertIn("expected 'b1-vB'", revision.check(d, "b1", "b1-vA")[0])
        subprocess.run(["git", "tag", "b1-vA"], cwd=d, check=True)
        self.assertEqual(len(revision.check(d, "b1")), 1, "a wrong tag on HEAD fails")

    def test_one_rev_drives_everything(self):
        d = self.repo()
        revision.apply(d, "b1")
        cfg = d / "scripts" / "schgen" / "config.py"
        cfg.write_text(cfg.read_text().replace('"B"', '"C"'))
        errors = revision.check(d, "b1")
        self.assertTrue(any("b1.kicad_sch" in e for e in errors) and any("b1.kicad_pcb" in e for e in errors), errors)
        revision.apply(d, "b1")
        pcb = (d / "hardware" / "b1" / "b1.kicad_pcb").read_text()
        self.assertIn('(rev "C")', pcb)
        self.assertEqual(pcb.count("${REVISION}"), 1, "the silk text follows the title block, not a literal")

    def test_release_version(self):
        sys.argv = ["export_release.py"]
        d = self.repo()
        import export_release as E
        with self.assertRaises(SystemExit):
            E.release_version(d, "b1")                                 # board not yet revised
        revision.apply(d, "b1")
        self.assertEqual(E.release_version(d, "b1"), "vB")
        with self.assertRaises(SystemExit):
            E.release_version(d, "b1", "v1.0")


if __name__ == "__main__":
    unittest.main()
