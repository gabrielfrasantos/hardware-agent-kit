#!/usr/bin/env python3
"""Resolve a board's passives to JLCPCB parts: basic first, then preferred, then the most stock.

    passive_catalog.py wanted.csv [--out bom/passives.json] [--min-stock 1000] [--check]

wanted.csv columns: key, mpn, and optionally resistor and package.
  key        your name for the part, e.g. R_10k_0603 or C_100n_0402_16V_X7R
  mpn        the manufacturer part number to look up
  resistor   instead of mpn: a value (0, 33, 4.7k, 10k, 1M) with package 0402 or 0603. The MPN is built in
             UNI-ROYAL's thick-film 1 % code, the series JLCPCB stocks as basic resistors (0603WAF1002T5E is
             C25804, 10 kOhm 0603; 0402WGF0000TCE is C17168; 0603WAF330JT5E is C23140, 33 Ohm; checked on
             JLCPCB's parts API 2026-12-11)

Each MPN is looked up by exact match on JLCPCB's parts API. The output, per key: mpn, lcsc, library (basic,
preferred, extended), stock, description. Use it to fill the schematic's LCSC fields. --check exits 1 when a
part is not found or its stock is below --min-stock. Needs the network; the tests use a stub.
"""

import argparse
import csv
import json
import sys
import time
import urllib.request

import jlc_stock

PACKAGES = {"0603": ("0603WAF", "T5E"), "0402": ("0402WGF", "TCE")}
MULT = {"": 1.0, "k": 1e3, "M": 1e6}


def resistor_mpn(value, package="0603"):
    """UNI-ROYAL thick-film 1 % MPN: below 100 Ohm three digits with J as the decimal point (330J = 33.0),
    from 100 Ohm three significant digits and a power of ten (1002 = 100 x 10^2), 0000 for a jumper."""
    if package not in PACKAGES:
        raise ValueError(f"package {package}: only {', '.join(PACKAGES)}")
    unit = value[-1] if value[-1] in "kM" else ""
    ohms = float(value[:-1] if unit else value) * MULT[unit]
    if ohms == 0:
        code = "0000"
    elif ohms < 100:
        code = f"{round(ohms * 10):03d}J"
    else:
        exponent = 0
        while ohms >= 1000:
            ohms /= 10
            exponent += 1
        code = f"{round(ohms):03d}{exponent}"
    head, tail = PACKAGES[package]
    return f"{head}{code}{tail}"


def search(mpn):
    body = json.dumps({"keyword": mpn, "currentPage": 1, "pageSize": 10}).encode()
    request = urllib.request.Request(jlc_stock.URL, data=body, headers={
        "Content-Type": "application/json", "User-Agent": "hardware-agent-kit/passive_catalog"})
    for attempt in range(4):
        try:
            return json.load(urllib.request.urlopen(request, timeout=30))["data"]["componentPageInfo"]["list"] or []
        except OSError:
            time.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"JLC API unreachable for {mpn}")


def best(items, mpn):
    exact = [i for i in items if i["componentModelEn"].upper() == mpn.upper()]
    exact.sort(key=lambda i: (i["componentLibraryType"] != "base", not i.get("preferredComponentFlag"),
                              -i["stockCount"]))
    return exact[0] if exact else None


def library(item):
    if item["componentLibraryType"] == "base":
        return "basic"
    return "preferred" if item.get("preferredComponentFlag") else "extended"


def wanted(path):
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            key = (row.get("key") or "").strip()
            if not key:
                continue
            mpn = (row.get("mpn") or "").strip()
            if not mpn and (row.get("resistor") or "").strip():
                mpn = resistor_mpn(row["resistor"].strip(), (row.get("package") or "0603").strip())
            if not mpn:
                raise SystemExit(f"{path}: {key} has no mpn and no resistor value")
            out[key] = mpn
    return out


def resolve(parts, min_stock=1000, find=search):
    catalog, problems = {}, []
    for key, mpn in parts.items():
        item = best(find(mpn), mpn)
        if item is None:
            problems.append(f"{key}: {mpn} not found")
            continue
        catalog[key] = {"mpn": mpn, "lcsc": item["componentCode"], "library": library(item),
                        "stock": item["stockCount"], "description": (item.get("describe") or "")[:100]}
        if item["stockCount"] < min_stock:
            problems.append(f"{key}: stock {item['stockCount']} < {min_stock}")
    return catalog, problems


def main(argv=None, find=search):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("wanted")
    ap.add_argument("--out", default="bom/passives.json")
    ap.add_argument("--min-stock", type=int, default=1000)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    catalog, problems = resolve(wanted(a.wanted), a.min_stock, find)
    for key, e in sorted(catalog.items()):
        print(f"{key:28} {e['mpn']:22} {e['lcsc']:>10} {e['library']:9} {e['stock']:>10}")
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(catalog, f, indent=2, sort_keys=True)
        f.write("\n")
    for p in problems:
        print("WARN", p)
    n = {k: sum(1 for e in catalog.values() if e["library"] == k) for k in ("basic", "preferred", "extended")}
    print(f"{len(catalog)} resolved: {n['basic']} basic, {n['preferred']} preferred, {n['extended']} extended; "
          f"{len(problems)} warning(s)")
    return 1 if problems and a.check else 0


if __name__ == "__main__":
    sys.exit(main())
