#!/usr/bin/env python3
import argparse
import hashlib
import importlib
import json
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
ADAPTERS = ["claude", "copilot"]
LOCK = ".hardware-agent-kit.json"
BLOCK = re.compile(r"<!-- hw-shared:begin (\S+) sha256:(\w+) -->\n(.*?)<!-- hw-shared:end -->\n", re.S)
REPO_SECTIONS = ["## Domain", "## Build", "## Exceptions"]
WORKFLOW = ".github/workflows/agents.yml"
HOOKS = ".githooks"
PLACEHOLDERS = ["<board>", "<title>", "<firmware>", "<fab>", "<layers>"]


class Kit:
    root = ROOT

    def version(self):
        return (ROOT / "VERSION").read_text().strip()

    def bundles(self):
        return json.loads((ROOT / "bundles.json").read_text())

    def agent(self, name, vendor):
        front = (ROOT / f"agents/{name}/{vendor}.yml").read_text()
        return f"---\n{front}---\n" + (ROOT / f"agents/{name}/body.md").read_text()

    def skill(self, name):
        return (ROOT / f"skills/{name}/SKILL.md").read_text()

    def install(self, repo_dir, vendor, bundles, target_root):
        written = []
        for bundle in bundles:
            source = ROOT / f"dist/{vendor}/{bundle}"
            for path in sorted(p for p in source.rglob("*") if p.is_file()):
                written.append(copy(path, repo_dir, f"{target_root}/{path.relative_to(source)}"))
        return written

    @staticmethod
    def dump(data):
        lines = ["{"]
        for index, (key, value) in enumerate(data.items()):
            comma = "," if index < len(data) - 1 else ""
            lines += json_member(json.dumps(key), value, comma)
        return "\n".join(lines + ["}"]) + "\n"

    @staticmethod
    def warn(message):
        print(f"warning: {message}")


def json_member(key, value, comma):
    if not isinstance(value, list):
        return [f"  {key}: {json.dumps(value)}{comma}"]
    one_line = f"  {key}: [{', '.join(json.dumps(v) for v in value)}]{comma}"
    if len(one_line) <= 80:
        return [one_line]
    items = [f"    {json.dumps(v)}," for v in value]
    items[-1] = items[-1].rstrip(",")
    return [f"  {key}: ["] + items + [f"  ]{comma}"]


def copy(source, repo_dir, target):
    (repo_dir / target).parent.mkdir(parents=True, exist_ok=True)
    (repo_dir / target).write_bytes(source.read_bytes())
    return target


def shipped(path):
    """Skill files a consumer gets: no self-tests, no caches."""
    return path.is_file() and not path.name.startswith("test_") and "__pycache__" not in path.parts \
        and path.suffix != ".pyc"


def sync_skills(repo_dir, bundles):
    names = [s for b in bundles for s in Kit().bundles()[b]["skills"]]
    written = [copy(f, repo_dir, f".claude/skills/{n}/{f.relative_to(ROOT / 'skills' / n).as_posix()}")
               for n in names for f in sorted((ROOT / f"skills/{n}").rglob("*")) if shipped(f)]
    return written + [copy(ROOT / "requirements.txt", repo_dir, ".claude/skills/requirements.txt")]


def adapters():
    return [importlib.import_module(f"adapters.{name}") for name in ADAPTERS]


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def build(check):
    files = {path: text for a in adapters() for path, text in a.build(Kit()).items()}
    stale = [p for p, text in files.items() if not (ROOT / p).exists() or (ROOT / p).read_text() != text]
    orphans = [str(p.relative_to(ROOT)) for p in (ROOT / "dist").rglob("*") if p.is_file()
               and str(p.relative_to(ROOT)) not in files] if (ROOT / "dist").exists() else []
    if check:
        for p in stale + orphans:
            print(f"stale: {p}")
        return 1 if stale or orphans else 0
    for p in orphans:
        (ROOT / p).unlink()
    for p, text in files.items():
        (ROOT / p).parent.mkdir(parents=True, exist_ok=True)
        (ROOT / p).write_text(text)
    return 0


def shared_block(kit):
    text = (ROOT / "rules/shared.md").read_text()
    return f"<!-- hw-shared:begin {kit.version()} sha256:{digest(text)} -->\n{text}<!-- hw-shared:end -->\n"


def check_agents_md(repo_dir):
    path = repo_dir / "AGENTS.md"
    if path.exists() and not BLOCK.search(path.read_text()):
        sys.exit(f"{path}: no shared block; migrate it by hand first")


def sync_agents_md(kit, repo_dir, name):
    path = repo_dir / "AGENTS.md"
    if not path.exists():
        template = (ROOT / "rules/repo-template.md").read_text()   # scaffold.py fills the <board> placeholders
        path.write_text(f"# {name} — Agent Rules\n\n{shared_block(kit)}\n{template}")
        return
    text = path.read_text()
    if not BLOCK.search(text):
        sys.exit(f"{path}: no shared block; migrate it by hand first")
    path.write_text(BLOCK.sub(lambda _: shared_block(kit), text, count=1))


def sync_workflow(repo_dir, ref, tag):
    if not re.fullmatch(r"[0-9a-f]{40}", ref):
        sys.exit(f"--ref must be a full commit SHA, not {ref!r}")
    text = (ROOT / "templates/agents.yml").read_text().replace("{ref}", ref).replace("{tag}", tag)
    (repo_dir / WORKFLOW).parent.mkdir(parents=True, exist_ok=True)
    (repo_dir / WORKFLOW).write_text(text)


def sync_hooks(repo_dir):
    """Git hooks into .githooks/ (D45). Git runs them once the clone sets core.hooksPath to .githooks."""
    written = []
    for hook in sorted((ROOT / "templates/githooks").iterdir()):
        target = copy(hook, repo_dir, f"{HOOKS}/{hook.name}")
        (repo_dir / target).chmod(0o755)
        written.append(target)
    if (repo_dir / ".git").exists() and shutil.which("git"):
        path = subprocess.run(["git", "-C", str(repo_dir), "config", "core.hooksPath"], capture_output=True, text=True)
        if path.stdout.strip() != HOOKS:
            print(f"note: git hooks are off in this clone. Run once: git -C {repo_dir} config core.hooksPath {HOOKS}")
    return written


def consumer_bundles(repo_dir, requested):
    lock = repo_dir / LOCK
    bundles = requested or (json.loads(lock.read_text())["bundles"] if lock.exists() else None)
    if not bundles:
        sys.exit(f"{repo_dir}: no {LOCK}; pass --bundles for the first sync")
    unknown = sorted(set(bundles) - set(Kit().bundles()))
    if unknown:
        sys.exit(f"unknown bundle(s): {', '.join(unknown)}")
    if "core" not in bundles:
        sys.exit("bundle 'core' is required: the other bundles' scripts and the AGENTS.md Build commands use it")
    return bundles


def sync(repo_dir, requested, name, ref, tag):
    kit = Kit()
    bundles = consumer_bundles(repo_dir, requested)
    check_agents_md(repo_dir)
    if ref:
        sync_workflow(repo_dir, ref, tag or f"v{kit.version()}")
    lock = repo_dir / LOCK
    previous = set(json.loads(lock.read_text())["files"]) if lock.exists() else set()
    sync_agents_md(kit, repo_dir, name or repo_dir.resolve().name)
    written = sync_skills(repo_dir, bundles) + sync_hooks(repo_dir)
    written = sorted(set(written) | {f for a in adapters() for f in a.sync(kit, repo_dir, bundles)})
    for stale in previous - set(written):
        path = repo_dir / stale
        path.unlink(missing_ok=True)
        prune(repo_dir, path.parent)
    lock.write_text(kit.dump({"version": kit.version(), "bundles": bundles, "files": written}))
    return 0


def prune(repo_dir, folder):
    """Remove folders left empty by a stale file, and the __pycache__ that running the scripts left in them."""
    while folder != repo_dir and folder.is_dir():
        cache = folder / "__pycache__"
        if cache.is_dir() and all(f.suffix == ".pyc" for f in cache.iterdir()):
            for f in cache.iterdir():
                f.unlink()
            cache.rmdir()
        if any(folder.iterdir()):
            return
        folder.rmdir()
        folder = folder.parent


def verify(repo_dir):
    text = (repo_dir / "AGENTS.md").read_text()
    match = BLOCK.search(text)
    errors = []
    if not match:
        errors.append("shared block missing")
    elif digest(match.group(3)) != match.group(2):
        errors.append("shared block edited locally; change it in hardware-agent-kit")
    errors += [f"missing section: {s}" for s in REPO_SECTIONS if not re.search(rf"^{re.escape(s)}\b", text, re.M)]
    repo_part = BLOCK.sub("", text)
    errors += [f"placeholder {p} not filled: run hardware-project's scaffold.py" for p in PLACEHOLDERS if p in repo_part]
    for e in errors:
        print(f"AGENTS.md: {e}")
    if not (repo_dir / LOCK).exists():
        print(f"{LOCK}: missing; run sync")
        return 1
    return 1 if errors else 0


def main():
    parser = argparse.ArgumentParser(prog="hardware_agent_kit")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build").add_argument("--check", action="store_true")
    s = sub.add_parser("sync")
    s.add_argument("repo_dir", type=pathlib.Path)
    s.add_argument("--bundles", type=lambda v: [b for b in v.split(",") if b],
                   help="comma-separated bundles; default: the bundles in the consumer's lock file")
    s.add_argument("--name", help="board name for a new AGENTS.md; default: the directory name")
    s.add_argument("--ref", help=f"kit release commit SHA; writes {WORKFLOW} pinned to it")
    s.add_argument("--tag", help="release tag for the pin comment; default: v<VERSION>")
    sub.add_parser("verify").add_argument("repo_dir", type=pathlib.Path)
    a = parser.parse_args()
    if a.cmd == "build":
        return build(a.check)
    if a.cmd == "sync":
        return sync(a.repo_dir, a.bundles, a.name, a.ref, a.tag)
    return verify(a.repo_dir)


if __name__ == "__main__":
    sys.exit(main())
