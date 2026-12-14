"""Minimal S-expression reader/writer for KiCad files.

Atoms keep their raw text. Strings are wrapped in Str so they are written back quoted.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "pcb-design-rules",
                                "scripts"))
import pcb_rules as R  # noqa: E402


class Str(str):
    pass


class Sym(str):
    pass


def parse(text):
    tokens = _tokens(text)
    stack, current = [], []
    for token in tokens:
        if token == "(":
            stack.append(current)
            current = []
        elif token == ")":
            done = current
            current = stack.pop()
            current.append(done)
        else:
            current.append(token)
    return current[0]


def _tokens(text):
    """The core's tokenizer and string decoding (pcb-design-rules/pcb_rules.py, D13), so schgen reads a value as
    every check does; quoted strings become Str, so they are written back quoted."""
    for m in R.TOKEN.finditer(text):
        tok = m.group(0)
        yield tok if tok in "()" else (Str(R.unquote(tok)) if tok.startswith('"') else Sym(tok))


def _atom(value):
    if isinstance(value, Str):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        text = f"{value:.4f}".rstrip("0").rstrip(".")
        return "0" if text in ("-0", "") else text
    return str(value)


def dump(node, indent=0):
    if not isinstance(node, list):
        return _atom(node)
    if all(not isinstance(child, list) for child in node):
        return "(" + " ".join(_atom(child) for child in node) + ")"
    pad = "\t" * (indent + 1)
    parts = ["(" + " ".join(_atom(c) for c in _head(node))]
    for child in node[len(_head(node)):]:
        parts.append("\n" + pad + dump(child, indent + 1))
    parts.append("\n" + "\t" * indent + ")")
    return "".join(parts)


def _head(node):
    head = []
    for child in node:
        if isinstance(child, list):
            break
        head.append(child)
    return head


def find(node, key):
    for child in node:
        if isinstance(child, list) and child and child[0] == key:
            return child
    return None


def find_all(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]
