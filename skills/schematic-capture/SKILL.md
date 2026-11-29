---
name: schematic-capture
description: Write or change a KiCad 10 schematic as Python with schgen, build it the same way every time, and check the netlist against intent, drawing-only equivalence, and symbols against footprints and BOM fields. Use for any schematic change.
---

# Schematic capture (KiCad 10+)

Use this skill to create or change a board's schematic.
The default is **schematic as code**: each sheet is a Python module that places and wires parts, and `schgen.py build` writes the `.kicad_sch` files.
A hand-drawn schematic (eeschema) is still supported. It gets only the checks (§5).

Why code:
- The tools record each connection, so they can prove the drawn netlist is the intended one.
- A rebuild is byte-identical, so a diff shows exactly what changed.
- A pin-map or value change is a one-line edit.

Tools in `scripts/`: `schgen.py` (build, check, equivalence), the `schgen/` library (`sch.py`, `library.py`, `netlist.py`, `sexpr.py`), `library_check.py`.

schgen is generalised from the generators of two real board repos.
It rebuilds a real robot-controller board's 8 sheets, 231 parts and intended netlist **byte-identical** to that project's generator (2026-11-20).

## 1. Board repo layout

```
scripts/schgen/
  config.py         NAME, TITLE, OUT, MODULES, ... (see `schgen.py --help`)
  design/<sheet>.py one module per sheet: build(project, values)
  values.json       component values from the design calculations (optional)
  parts.py          the board's own part helpers (passives from its BOM, LCSC/MPN fields), optional
  expected.json     the intended netlist, written by build: commit it
hardware/<board>/   the generated .kicad_sch files, the project library (.kicad_sym, .pretty)
```

## 2. Drawing conventions

- **One sheet per functional block**, numbered. References on sheet n are n01–n99 (U301, C305): a block numbering scheme.
  - Class letters (U, C, R, J, Q, D, L, Y, ...) follow ASME Y14.44, the current US reference-designation standard [ASME-Y14.44]. IEEE 200 is withdrawn.
- On each sheet, **titled boxes** (`sh.box`) group circuits.
  - Each box has a **design note** (`sh.note`) that gives its numbers' sources: datasheet section, app note, design calc, decision.
- The **root page** describes every sheet (`sh.desc`) and carries the board's notes (`ROOT_NOTES`: power flow, grounding, numbering).
  - Per IPC-2612's schematic-documentation contents [IPC-2612], the notes also carry:
    - a **power and ground table**: each supply net, its voltage, source and class; each ground net and where it joins the others;
    - **spare and unused parts**: unused gates and op-amp sections and their tie-off; not-fitted parts (`DNP`) and why.
- **Every named net has a label**, so net names (and the PCB's nets and net classes) do not depend on the drawing.
  - Nets used on several sheets become global labels automatically.
  - Power nets listed in `POWER_SYMBOLS` are drawn as power symbols.
- **Every pin has a net or a no-connect.** `build` refuses anything else, and duplicate references too.
- **Draw the circuit, not a list of labels.** Wires carry the signal flow from left to right:
  - **parts in series** (fuse, inductor, series resistor, diode) lie horizontally in the path (`rot=90`);
  - **parts in shunt** (decoupling, bulk, pull-downs, TVS) stand vertically between their rail and a ground or power symbol;
  - **rails** (`sh.rail`, `sh.vrail`) join the pins of one net, with a power symbol at a `tap`;
  - draw a **bridge** as one: high side over low side, the phase node between them, the sense resistor under the low sides.
  - Use labels for nets that leave the block or sheet.
  - Also label the pins of dense ICs (an MCU's I/O, a gate driver's logic and supply pins). Their 2.54 mm pin pitch leaves no room for a wired part. Draw their supply and pull-up parts as a small wired group nearby.
  - Use power symbols for the supplies and ground (`POWER_SYMBOLS`).
- **Net classes go in a table** (`sh.class_table(x, y)`), one per sheet, clear of the circuit.
  - Each row is the net's label or power symbol, wired to its class flag.
  - A class flag on the circuit's own label overlaps it, and the lint fails the build.
- **No text overlaps anything**. References, values, labels, notes and class names must not overlap each other, a part's body or pins, or the sheet border.
  - Labels on neighbouring pins (2.54 mm apart) may touch but not overlap.
- **A block's outline (`sh.box`) encloses what it frames**. It must not cross a part or a text.
  - Examples: a label pointing out of the block, a reference beside a part at its edge.
  - Widen the block, or move the part in.
- **The root page is linted too:** its notes must stay clear of the sheet symbols, each other and the border. Each sheet's description must fit in its symbol.
  - This is lint: `build` fails on it.
  - Space two-pin parts with values at least 5 grid units (12.7 mm) apart, and more for long values.
  - Hide a value repeated on many identical parts (`p.hide_value`). State it once in the note ("Q301-Q308: CSD18543Q3A").
  - Move an IC's reference with `p.fpos = (dx, dy, "left" | "right")` when both its top and bottom have pins.
- The build fails on **layout lint**:
  - a wire crossing a part;
  - a pin touching a wire mid-span;
  - overlapping text;
  - a block outline through a part or a text.
- **A pin the IC drives itself but its symbol types as `power_in`** needs `sh.flag(net, at)`, or ERC reports it undriven. Example: the STM32WB's VLXSMPS, an SMPS switch node.

## 3. The API (`schgen/sch.py`)

```python
from sch import Sheet, load_pinmap

def build(project, values):
    sh = Sheet(project, 3, "mcu", "MCU, clocks, debug")            # index, file name, title
    sh.desc = ["STM32WB55 with SMPS", "SWD + VCP on STDC14"]
    sh.box(15.24, 20.32, 200.66, 165.1, "MCU supplies (AN5165)")
    u = sh.part("MCU_ST_STM32WB:STM32WB55RGVx", "U301", "STM32WB55RGV6", (127.0, 101.6),
                fp="Package_DFN_QFN:QFN-68-1EP_8x8mm_P0.4mm", lcsc="C401505", mpn="STM32WB55RGV6",
                Purpose="D-001")                                   # any extra field
    sh.nets(u, {"1": "+3V3", "33": "GND", "7": None})              # pin -> net (None: no-connect)
    sh.rail("+3V3", 33.02, [c1["1"], c2["1"]], tap=(22.86, (0, -1)))   # a bus wire joining pins
    sh.vrail("GND", 106.68, [u["18"], u["20"]])
    sh.link(r1["2"], u["12"], "IMU_INT")                           # pin to pin
    sh.path("SPI1_SCK", [r5["1"], (150.0, 80.0), u["24"]])         # a polyline
    sh.netclass("VBAT", "PWR_4A")                                  # net-class directive (pcb-copper)
    sh.class_table(276.86, 20.32)                                  # draw this sheet's directives as a table
    sh.assign_pins(u, load_pinmap("pinmap.txt"))                   # MCU pins from the pin map (§4)
    sh.nc_unused(u, r"^P[A-Z][0-9]+$")                             # remaining I/O pins: no-connect
    sh.note(20.32, 132.08, ["Decoupling per DS13252 s6.1.6: ...", "..."])
```

Symbols come from KiCad's libraries (found automatically, or `SYMBOL_DIR` / `$KICAD10_SYMBOL_DIR`) and the project's libraries (`PROJECT_LIBRARIES`).

`sh.part(..., mirror="x" | "y")` flips a symbol without rotating it.
- Use it to keep a part's pin 1 where the netlist had it while the drawing changes. Its text keeps normal placement.
- An IC's reference and value go on the side of its body that has no pins. When both sides have pins, set `p.fpos`.

**Project symbols you draw** (hand transcription, §6):
- Centre a lone pin on an edge.
- Put power and ground pins on the top and bottom edges, so their symbols do not collide with neighbouring signal labels.
- On parts too small for readable pin names (an RF IPD, a 6-pad CSP), hide the names and keep the numbers.

## 4. Function nets and the pin map

Hardware picks the MCU pins after placement (the kit's `docs/design.md` §4):

1. **Draw function nets.** On each peripheral side, label the connection with the function's name (`IMU_SCK`, `ENC_L_A`).
2. On the MCU sheet, call `sh.assign_pins(u, load_pinmap(path))`. It connects the MCU pins in the pin map. With no map yet, it connects nothing, so the function exists only on the peripheral side.
3. Call `sh.nc_unused(u, io_regex)` to close the rest. `build` then passes.
4. Run *Update PCB from Schematic*.
5. Place the parts (`pcb-placement`).
6. Run `pins.py assign … --out pinmap.txt`.
7. Rebuild. The same `assign_pins` call now wires them.
8. Run `schgen.py check`.
9. Run *Update PCB from Schematic*.
10. Log the pin-map freeze as a decision.

`NET~2` in a pin map is a second pin on `NET`.

## 5. Checks

| Command | Needs | What it proves |
|---|---|---|
| `schgen.py build config.py` | symbols | every pin decided, no duplicate references, no layout lint (wires through parts, pins mid-wire, overlapping or off-sheet text, block outlines through parts or text, the root page's notes); writes `expected.json` |
| `schgen.py check config.py` | kicad-cli | KiCad's netlist has exactly the intended nets, names and pins |
| `schgen.py equivalence config.py <rev\|file.net>` | kicad-cli, git | after a drawing-only change: same parts, fields and pin-to-net partition as before (`--allow-renames` reports net renames instead of failing) |
| `library_check.py board.kicad_pcb` | nothing | every placed symbol's pins have pads on its footprint, and the reverse; every BOM part has a footprint, LCSC and MPN (`--fields`); no part missing from the board |

`library_check.py` reads the symbols embedded in the schematics and the footprints embedded in the board.
It also works on hand-drawn schematics and without KiCad.
- On the robot-controller board it passes (231 parts).
- On a motor-driver board it finds plated mounting holes whose symbol has no pin, and 167 parts without LCSC/MPN fields.

Run `build` and `check` in CI next to ERC.

## 6. Library policy (D19)

1. **KiCad's standard libraries first** (symbols and footprints). Their STM32 symbols carry every alternate function, which `pins.py` uses.
2. **A part they lack:** take its symbol and footprint from LCSC/EasyEDA into the project library.
   - Example: `easyeda2kicad --full --lcsc_id C2040 --output hardware/<board>/<board>` (pip package `easyeda2kicad`).
   - Treat the footprint as unverified. KiCad's library follows its conventions (KLC), which follow IPC-7351 [KLC]. EasyEDA's footprints follow no stated standard.
   - Check it against the LCSC part's package drawing and the datasheet's recommended land pattern before use.
   - Then run `jlc_stock.py` (`hardware-project`), the D19 check. It compares every BOM footprint with JLCPCB's package for the part (chip size, family, pin count, body).
   - Pad geometry still needs the eye.
3. **Hand transcription** from the datasheet, only when neither library has the part. Cite the table in the symbol's description.
4. After any library change, run `library_check.py`. A symbol pin without a pad, or a pad without a pin, is a wrong footprint until proven otherwise.
5. **Hand-made land patterns** follow the datasheet's recommended land first.
   - Then IPC-7352 for pad sizes, courtyard and **zero orientation** (pin 1 placement) [IPC-7352]. IPC-7352 (2023) is the newest IPC land-pattern guideline, successor to the IPC-7351 series.
   - A footprint whose zero orientation differs from the library's makes the assembly file's rotations wrong (`hardware-project` export).

easyeda2kicad was not run in this skill's build environment (no network to EasyEDA).

## 7. Checklist

- [ ] One module per sheet; references n01–n99; titled boxes with sourced design notes; root page describes every sheet.
- [ ] The circuit is wired along its signal flow: series parts horizontal, shunt parts from rails to symbols.
- [ ] Labels only where a net leaves or an IC's pins are dense.
- [ ] `build` passes with no lint (no overlapping text either); `expected.json` committed; `check` passes; ERC clean.
- [ ] Power nets carry their `PWR_<I>A` / `GND` class (`sh.netclass`); every net has a class (`pcb-copper`), drawn in the sheet's class table.
- [ ] Function nets drawn; pin map applied after placement; freeze logged.
- [ ] `library_check.py` passes; every BOM part has LCSC and MPN.
- [ ] Drawing-only changes proven with `equivalence`.

## 8. References


- schgen: generalised from the schematic generators of two real board repos (a power supply and a robot controller); output checked byte-identical against one of them.
- KiCad 10 schematic format: net-class directive labels (`netclass_flag`) as KiCad 10.0 writes them (read from a KiCad 10 motor-driver project, 2026-11-20).
- The kit's `docs/design.md` D10, D16, D19.
- [ASME-Y14.44] ASME Y14.44-2008 (reaffirmed 2024), *Reference Designations for Electrical and Electronics Parts and Equipment* (contents: class letters, App. A block numbering). https://webstore.ansi.org/standards/asme/asmey14442008r2024 ; IEEE 200-1975 status withdrawn: https://standards.ieee.org/standard/200-1975.html
- [IPC-2612] IPC-2612 (2010), *Sectional Requirements for Electronic Diagramming Documentation* (contents: net naming, spares, power and ground table, bypass capacitors). Preview: https://webstore.ansi.org/preview-pages/IPC/preview_IPC+2612-2010.pdf
- [IPC-7352] IPC-7352 (May 2023), *Generic Guideline for Land Pattern Design* (contents: courtyard, naming, zero orientation). https://www.electronics.org/TOC/IPC-7352-TOC.pdf
- [KLC] KiCad Library Conventions, F5.3 courtyard (IPC-7351 based). https://klc.kicad.org/footprint/f5/f5.3/
