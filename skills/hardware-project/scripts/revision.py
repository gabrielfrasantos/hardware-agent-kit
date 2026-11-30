#!/usr/bin/env python3
"""revision.py: one board revision, from REV in scripts/schgen/config.py, everywhere it shows (D40, plan G1).

    revision.py check [--name B] [--tag TAG]      exit 1 on any mismatch
    revision.py apply [--name B] [--at X,Y]       board title block <- REV; adds the silkscreen revision text if none
    revision.py tag   [--name B]                  prints the release tag: <board>-v<REV>

check compares REV with:
  - the title block of every schematic sheet in hardware/<board>/ (schgen writes REV there);
  - the board's title block;
  - the board's silkscreen revision text (`${REVISION}`, or REV written out; pcb-design-rules silk.py);
  - each git tag on HEAD named <board>-v*, and --tag when given: each must be <board>-v<REV>.
apply writes REV into the board's title block (creates it if missing). With no silkscreen revision text, it adds
"Rev ${REVISION}" on F.SilkS at --at, or 2 mm inside the outline's lower-left corner, at the fab's minimum text size.
Run silk.py check after it: the text must not sit on a pad.
"""
import argparse
import ast
import os
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "pcb-design-rules" / "scripts"))
import project  # noqa: E402
import silk as S  # noqa: E402

NS = uuid.UUID("6f1c2a52-5e8e-4c1a-9d4b-2f7a0f3c9b11")


def config_rev(root):
    """REV from scripts/schgen/config.py (a plain or tuple assignment), or None."""
    path = Path(root) / "scripts" / "schgen" / "config.py"
    if not path.exists():
        return None
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                names = target.elts if isinstance(target, ast.Tuple) else [target]
                values = node.value.elts if isinstance(node.value, ast.Tuple) else [node.value]
                for n, v in zip(names, values):
                    if isinstance(n, ast.Name) and n.id == "REV" and isinstance(v, ast.Constant):
                        return str(v.value)
    return None


def sheet_revs(board_dir):
    """{sheet file: title-block revision or None}."""
    out = {}
    for f in sorted(Path(board_dir).glob("*.kicad_sch")):
        m = re.search(r'\(title_block\b.*?\(rev "([^"]*)"\)', f.read_text(encoding="utf-8"), re.S)
        out[f.name] = m.group(1) if m else None
    return out


def head_tags(root, board):
    r = subprocess.run(["git", "tag", "--points-at", "HEAD"], cwd=root, capture_output=True, text=True)
    return [t for t in r.stdout.split() if t.startswith(f"{board}-v")] if r.returncode == 0 else []


def expected_tag(board, rev):
    return f"{board}-v{rev}"


def check(root, board, tag=None):
    """Problems, one line each; empty when every place shows REV."""
    rev = config_rev(root)
    if not rev:
        return ["scripts/schgen/config.py has no REV"]
    errors = []
    board_dir = Path(root) / "hardware" / board
    for sheet, r in sheet_revs(board_dir).items():
        if r != rev:
            errors.append(f"{sheet}: title block revision {r!r}, REV is {rev!r} (run schgen.py build)")
    pcb = board_dir / f"{board}.kicad_pcb"
    if pcb.exists():
        text = pcb.read_text(encoding="utf-8")
        r = S.title_rev(text)
        if r != rev:
            errors.append(f"{pcb.name}: title block revision {r!r}, REV is {rev!r} (run revision.py apply)")
        texts = [t[0] for t in S.board_texts(text)]
        if not any("${REVISION}" in t or re.search(rf"(?<!\w){re.escape(rev)}(?!\w)", t) for t in texts):
            errors.append(f"{pcb.name}: no silkscreen revision text (run revision.py apply)")
    want = expected_tag(board, rev)
    for t in head_tags(root, board) + ([tag] if tag else []):
        if t != want:
            errors.append(f"tag {t!r} does not match REV: expected {want!r}")
    return errors


def _block_end(text, start):
    """Index just past the ')' that closes the '(' at start (strings may hold parentheses)."""
    depth, i, quoted = 0, start, False
    while i < len(text):
        c = text[i]
        if quoted:
            if c == "\\":
                i += 1
            elif c == '"':
                quoted = False
        elif c == '"':
            quoted = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError("unbalanced parentheses")


def set_title_rev(text, rev):
    m = re.search(r"\(title_block\b", text)
    if not m:
        block = f'\t(title_block\n\t\t(rev "{rev}")\n\t)\n'
        return re.sub(r"(?m)^\t\(layers\b", lambda x: block + x.group(0), text, count=1)
    end = _block_end(text, m.start())
    tb = text[m.start():end]
    if re.search(r'\(rev "[^"]*"\)', tb):
        tb = re.sub(r'\(rev "[^"]*"\)', lambda _: f'(rev "{rev}")', tb, count=1)
    else:
        tb = tb[:-1].rstrip() + f'\n\t\t(rev "{rev}")\n\t)'
    return text[:m.start()] + tb + text[end:]


def add_revision_text(text, board, at=None, size=1.0, thick=0.15):
    label = "Rev ${REVISION}"
    if at is None:
        _, outline = S.parse(text)
        if not outline:
            raise SystemExit("no board outline (Edge.Cuts): pass --at X,Y")
        x0, y0, x1, y1 = S.text_box(0, 0, "Rev A", size, thick)
        at = (outline[0] + 2 + (x1 - x0) / 2, outline[3] - 2 - (y1 - y0) / 2)
    item = (f'\t(gr_text "{label}"\n\t\t(at {at[0]:.3f} {at[1]:.3f} 0)\n\t\t(layer "F.SilkS")\n'
            f'\t\t(uuid "{uuid.uuid5(NS, board + ":revision")}")\n'
            f'\t\t(effects\n\t\t\t(font\n\t\t\t\t(size {size} {size})\n\t\t\t\t(thickness {thick})\n\t\t\t)\n\t\t)\n\t)\n')
    end = text.rstrip().rfind(")")
    return text[:end] + item + text[end:]


def apply(root, board, at=None):
    rev = config_rev(root)
    if not rev:
        raise SystemExit("scripts/schgen/config.py has no REV")
    pcb = Path(root) / "hardware" / board / f"{board}.kicad_pcb"
    text = pcb.read_text(encoding="utf-8")
    new = set_title_rev(text, rev)
    added = not any(S.is_revision(t[0], rev) for t in S.board_texts(new))
    if added:
        size, thick = 1.0, 0.15
        try:
            size, thick, _ = S.fab_silk(S.PR.managed_fabs(str(pcb.with_suffix(".kicad_dru"))) or ["jlcpcb"], str(pcb))
        except Exception:                                  # a board the fab profile cannot read keeps the defaults
            pass
        new = add_revision_text(new, board, at, size, thick)
    fd, tmp = tempfile.mkstemp(dir=pcb.parent, suffix=".kicad_pcb")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(new)
    os.replace(tmp, pcb)
    return rev, added


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["check", "apply", "tag"])
    ap.add_argument("--name", help="board under hardware/ (default: the only one)")
    ap.add_argument("--tag", help="check: a tag to compare, e.g. the one a release is built for")
    ap.add_argument("--at", help="apply: position of the silkscreen revision text, X,Y in mm")
    a = ap.parse_args(argv)
    root = project.root()
    board = a.name or project.default_board(root)
    if not board:
        sys.exit("no board under hardware/")
    if a.cmd == "tag":
        rev = config_rev(root)
        if not rev:
            sys.exit("scripts/schgen/config.py has no REV")
        print(expected_tag(board, rev))
        return 0
    if a.cmd == "apply":
        at = tuple(float(v) for v in a.at.split(",")) if a.at else None
        rev, added = apply(root, board, at)
        print(f"{board}: title block revision {rev}" + ("; silkscreen revision text added" if added else ""))
        return 0
    errors = check(root, board, a.tag)
    for e in errors:
        print("error", e)
    print("FAIL" if errors else f"PASS: revision {config_rev(root)} everywhere")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
