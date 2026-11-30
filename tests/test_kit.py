"""hardware_agent_kit.py: sync, scaffold and verify a consumer end to end."""
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
KIT = ROOT / "scripts" / "hardware_agent_kit.py"
SHA = "0" * 40


def run(*args, cwd=None):
    return subprocess.run([sys.executable, *map(str, args)], cwd=cwd, capture_output=True, text=True)


class Kit(unittest.TestCase):
    def setUp(self):
        self.repo = pathlib.Path(tempfile.mkdtemp()) / "board-repo"
        self.repo.mkdir()
        self.addCleanup(shutil.rmtree, self.repo.parent)

    def sync(self, *extra):
        return run(KIT, "sync", self.repo, *extra)

    def scaffold(self):
        return run(self.repo / ".claude/skills/hardware-project/scripts/scaffold.py", ".", "--name", "demo",
                   "--title", "demo: test", "--fab", "seeed", "--layers", "2", cwd=self.repo)

    def test_sync_then_scaffold_fills_the_board_name(self):
        self.assertEqual(self.sync("--bundles", "core", "--name", "Demo board").returncode, 0)
        self.assertEqual(run(KIT, "verify", self.repo).returncode, 1, "placeholders left: verify must fail")
        self.assertEqual(self.scaffold().returncode, 0)
        text = (self.repo / "AGENTS.md").read_text()
        self.assertIn("# Demo board — Agent Rules", text)
        self.assertIn("B=hardware/demo/demo.kicad_pcb", text)
        self.assertIn("--fab seeed", text)
        r = run(KIT, "verify", self.repo)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_core_is_required(self):
        r = self.sync("--bundles", "layout")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("core", r.stderr)

    def test_no_shared_block_writes_nothing(self):
        (self.repo / "AGENTS.md").write_text("# mine\n")
        r = self.sync("--bundles", "core", "--ref", SHA)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.repo / ".github").exists())

    def test_dropped_bundle_is_removed_even_if_its_folder_is_gone(self):
        self.assertEqual(self.sync("--bundles", "core,layout").returncode, 0)
        cache = self.repo / ".claude/skills/pcb-routing/scripts/__pycache__"
        shutil.rmtree(self.repo / ".claude/skills/rf-layout")
        self.assertEqual(self.sync("--bundles", "core,circuits").returncode, 0)
        self.assertFalse((self.repo / ".claude/skills/power-pcb-layout").exists())
        self.assertTrue((self.repo / ".claude/skills/mcu-circuit-design/SKILL.md").exists())
        cache.mkdir(parents=True)
        (cache / "route.cpython-313.pyc").write_bytes(b"")
        self.assertEqual(self.sync("--bundles", "core").returncode, 0)
        self.assertTrue(cache.parent.exists(), "core keeps pcb-routing")

    def test_resync_is_idempotent(self):
        self.sync("--bundles", "core")
        before = {p: p.read_bytes() for p in self.repo.rglob("*") if p.is_file()}
        self.sync()
        after = {p: p.read_bytes() for p in self.repo.rglob("*") if p.is_file()}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
