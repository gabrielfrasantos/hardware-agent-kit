---
name: hardware-project
description: Run a KiCad 10 board project through gated phases: scaffold docs, requirements traced to firmware, decisions, pin needs; check traceability; export the review, BOM, JLC stock, fab, release and visual-diff packages. Use to start a board repo or pass a gate.
---

# Hardware project (KiCad 10+)

This skill starts a board repo, keeps its requirements, decisions and gates in order, and exports packages for reviewers, the fab and a release. The other skills say how to design; this skill says how the project runs. It holds the scripts that each board repo used to copy.

- Scripts are in `scripts/` (Python 3).
- The exports need KiCad 10's `kicad-cli`. PNG views and visual diffs also need PyMuPDF.
- The stock and datasheet scripts need network access to JLCPCB/LCSC.
- `scaffold.py` and `trace.py` need nothing.

## 1. Repo layout

Every script runs from anywhere inside a board repo with this layout:

```
hardware/<board>/<board>.kicad_pro   the KiCad project (several boards: one folder each)
scripts/schgen/                      the schematic as code (schematic-capture)
docs/                                requirements.md, decisions.md, plan.md, design-guide.md, bringup.md
pin-data/                            pin-needs.txt (firmware), pinmap.txt (after placement)
simulation/                          SPICE suite and REPORT.md (circuit-simulation)
bom/                                 bom.csv, bom_jlc.csv, stock check
evals/cases/                         eval cases for the kit (optional)
.claude/                             skills/ and agents/board-reviewer.md (the kit's sync)
```

- **Root:** the git top level (or `$HW_PROJECT_ROOT`).
- **Board:** the only one under `hardware/` (or `$HW_BOARD`, or `--name`).
- **Outputs:** `review_exports/`, `manufacturing/`, `release/`, `bom/` and `datasheets/`. The scaffold's `.gitignore` covers the generated ones.

## 2. Start a board

```bash
python3 <kit>/scripts/hardware_agent_kit.py sync ../my-board --bundles core,circuits,layout --name my-board
cd ../my-board
python3 .claude/skills/hardware-project/scripts/scaffold.py . --name my-board --title "my-board: what it is" \
        --firmware owner/my-firmware --fab jlcpcb --layers 4 --owner "my org"
```

The sync writes `AGENTS.md`, `CLAUDE.md`, the skills and the reviewer. The scaffold writes the files above and fills the placeholders in the `AGENTS.md` repo sections. It **never overwrites** a file that exists, so it also fills the gaps of an existing repo. Then:
1. Open `hardware/<board>/<board>.kicad_pro` in KiCad. The scaffold writes it minimal; KiCad 10 fills in its defaults on first save. A headless flow can start from it: `schematic-capture` writes the schematic, and `netclasses.py apply` the net classes.
2. Commit `.claude/`, `.github/agents/`, `AGENTS.md`, `CLAUDE.md` and `.hardware-agent-kit.json` from the kit's sync.
3. Start Phase 0 in `docs/plan.md`.

## 3. Requirements, decisions, gates

- **Requirements** (`docs/requirements.md`): one table row per hardware requirement, `| HW-<AREA>-<NNN> | requirement | source | verify |`.
  - **Source:** a firmware `REQ-*`, a firmware file:line, a skill section, or a `D-xxx`.
  - **Verify:** R (review), S[n] (simulation), B (bring-up) or T (test). Notes go in parentheses: `B (VNA, RSSI)`.
- **Decisions** (`docs/decisions.md`): `| D-<NNN> | decision | rejected | rationale |`, ≤ 80 words a row (D44). A changed decision gets a new row. Mark the old row **Superseded by D-xxx (date)**; never edit it away.
- **Phases and gates** (`docs/plan.md`): Phase 0 (requirements, sizing), 1 (schematic), 2 (simulation), 3 (layout), 4 (fab, bring-up).
  - Each gate lists the commands that must pass and ends with the **owner's sign-off**. The next phase does not start before it.
  - Two checks sit between gates:
    - After the pin-map freeze in Phase 3, run the Phase 1 checks again (the schematic changed).
    - Before ordering, review the fab's own DFM report. The order options (impedance control, via-in-pad, inner copper, IPC class) must match the design.
  - `requirements.md` has a Manufacturing section for the fab, the IPC acceptance class, test access and the EMC and safety standards.
- **`trace.py`** checks traceability at every gate:
  ```bash
  python3 scripts/trace.py --firmware ../my-firmware
  ```
  - **Errors (exit 1):**
    - a missing root, `docs/requirements.md` or `docs/decisions.md` (the resolved paths are printed first);
    - a requirements file with no recognized `HW-<AREA>-<NNN>` row (it names the rows it couldn't read), or with empty tables (`--allow-empty` for a fresh scaffold);
    - duplicate IDs; a requirement without a source or a verification method; an unknown verification method;
    - a cited `D-xxx` that doesn't exist;
    - with `--firmware`, a cited `REQ-*` the firmware repo doesn't contain.

    Zero requirements checked is never a pass: a wrong `--root` or CI working folder fails.
  - **Warnings:** a requirement citing a superseded decision; decisions no requirement cites; a table row whose ID isn't `HW-<AREA>-<NNN>` (not checked).
  - **Bring-up warnings** (`docs/bringup.md`, the column headed *Closes*): a requirement verified by `B` that no step closes; a step a requirement names (`B (B3)`) that the file does not have, or that does not close it; a step that closes an unknown `HW-*` ID.

  On a real robot-controller board it passes (33 requirements, 61 decisions). 7 requirements still cite a superseded decision.
- **Revision** (D40): `REV` in `scripts/schgen/config.py` is the board revision. `schgen` writes it into the schematic title blocks. `revision.py apply` writes it into the board's title block and adds the silkscreen text `Rev ${REVISION}`. `revision.py check` fails when a sheet, the board, the silkscreen or a `<board>-v*` tag on HEAD shows another revision. The release tag is `<board>-v<REV>` (`revision.py tag`).
- **Changes and errata** (`docs/changes.md`): one row per revision, per change between revisions (ECO) and per erratum of a built revision. Change `REV` before the first change to a released revision.
- **`PROJECT_CONTEXT.md`**: the short state of the project, to paste into a new conversation. Update it at every gate.

## 4. Review

The kit's sync writes `.claude/agents/board-reviewer.md`. The agent is read-only. It reviews only the exported package (`export_review.py` → `review_exports/<board>/`: schematic PDF, BOM, ERC, DRC, design rules, Gerbers, PCB images, `review/` from `design-review`). The agent triages `review/` first: the scripted checks' `findings.json` and the netlist. Pass the supply voltages the net names don't state: `export_review.py --voltage VBAT=12.6`. Inputs:
- **Contract:** `docs/requirements.md`.
- **Evidence:** `simulation/REPORT.md`.
- **Intent:** `docs/decisions.md`.
- **Rubric:** `docs/design-guide.md`.

Write the board-specific part of the rubric in the design guide: its risks, operating points and go/no-go list. Cite the skills for the generic rules; do not copy them. The agent checks the package's freshness and the phase, and never moves the owner's parts. It reports BLOCKER / MAJOR / MINOR / NOTE findings with anchors. It gives a go / conditional-go / no-go verdict that the owner signs off.

## 5. Exports and checks

| Script | Output | Needs |
|---|---|---|
| `export_review.py [--name B]` | `review_exports/<board>/`: schematic PDF, BOM, ERC, DRC (with parity), Gerbers, board stats, design rules, PCB views | kicad-cli, PyMuPDF |
| `export_bom.py` | `bom/bom.csv` (stock check), `bom/bom_jlc.csv` (JLC assembly), grouped by LCSC number, DNP left out; fitted parts with no LCSC number are left out and listed by reference | kicad-cli |
| `jlc_stock.py bom/bom.csv --boards 5` | stock, Basic/Extended, price per line; fails on short stock, no price, an MPN that doesn't match the LCSC number (the whole MPN; a packaging suffix of up to 3 characters may differ), a footprint that doesn't fit JLCPCB's package for the part (chip size, family, pin count; the D19 check), or a BOM `lifecycle` of NRND/EOL/obsolete/LTB. Checks the stock of `alt_lcsc` second sources and lists extended parts with none. JLCPCB's endpoint has no lifecycle field: record it in the BOM from the manufacturer or distributor | network |
| `jlc_cost.py bom/bom.csv --board B.kicad_pcb --boards 3,5 [--hand bom_hand.csv] [--pcb-quote 3=P3,5=P5 --shipping S]` | cost of an assembled order at JLCPCB per board count: parts at their price tier (a part not found, or found with no price, fails the run), setup, stencil, loading fees, SMT and manual joints (one per pin), hand-soldered parts; then the part types that pay the loading fee, most expensive first. Fees from `profiles/jlcpcb_pcba.json` (JLCPCB's fee table, dated); its notes list the rules of thumb: preferred parts fee-free, one fee per part type, attrition. Bare PCBs and shipping only from `--pcb-quote` (each order's price from JLCPCB's quote, one per board count) and `--shipping`; without them the report says the total leaves them out | network |
| `pcb_cost.py B.kicad_pcb [--json out.json] [--strict]` | the board features that take the bare-PCB order out of JLCPCB's cheapest standard options: vias below the no-surcharge sizes, holes below 0.15 mm, blind/buried/micro vias, heavy copper (surcharges); via-in-pad below 6 layers, castellated holes (order options); layer count, outline size, finish (info). Each with the capability page's words and a fix, from `profiles/jlcpcb_pcb.json`. Names the drivers, not the prices: JLCPCB publishes no price table. `--strict` exits 1 on a surcharge or option | – |
| `passive_catalog.py wanted.csv [--out bom/passives.json] [--check]` | each wanted passive resolved to a JLCPCB part by exact MPN: basic first, then preferred, then the most stock. A resistor row may give a value and 0402 / 0603 instead of an MPN: the MPN is built in UNI-ROYAL's 1 % code, JLCPCB's basic series | network |
| `fetch_datasheet.py <LCSC…>` or `--bom` | datasheets into `datasheets/` (gitignored) | network |
| `export_jlcpcb.py [--stock-check]` | `manufacturing/<board>/`: Gerber zip, JLC BOM and CPL. The Gerbers and every board PDF of the export scripts plot zones refilled (`--check-zones`), as `pcb_rules.py check` checked them, not a stale fill saved in the file. No zip and exit 1 when the Gerber or drill export fails or leaves no copper or drill file; exits 1 when `assembly.py` finds an error | kicad-cli |
| `export_release.py` | `release/<board>-v<REV>.zip`: schematic PDF, board-view PDFs, the board's STEP model (for the enclosure, `HW-MEC-*`), Gerbers and drill, JLC BOM and CPL, for a GitHub Release tagged `<board>-v<REV>`. No zip when `revision.py check` fails, `--version` is not `v<REV>`, a step fails or `assembly.py` finds an error | kicad-cli |
| `assembly.py <board.kicad_pcb> <bom.csv> <cpl.csv>` | checks an assembly package against the board: every fitted part (pads, not DNP, not excluded from the BOM, not board-only) in the BOM and the CPL, every BOM line a fitted part, columns, LCSC numbers, positions and layers. A part soldered by hand takes the symbol field `Assembly` = `hand` (house convention, D37) and may be absent. Each unresolved reference is named | – |
| `revision.py check` / `apply` / `tag` | checks that the schematic, the board title block, the silkscreen revision text and the tag on HEAD all show `REV`; `apply` writes the board's title block and adds the silkscreen text (§3) | – |
| `visual_diff.py --old-root ../base --new-root .` | `diff/`: rendered before/after/overlay of the schematic and layers, for a PR | kicad-cli, PyMuPDF |

These scripts replace per-repo copies. They find the repo root and the board through `project.py`, so they run from `.claude/skills/` unchanged. A board repo with its own copies deletes them and calls these.

### 5.1 Cost against quality

Cost first: start at the cheapest build and add cost only for a requirement that needs it. Record each cost choice that changes quality as a decision (`docs/decisions.md`) with its requirement.

| Lever | Saves | Costs in quality | Keep the costly option when |
|---|---|---|---|
| 2 copper layers, not 4 | the layer-count price on the quote | No continuous ground plane. TI states a 2-layer board gets 95 % of a 4-layer board's EMI effectiveness only if you route ground under power, grid ground, run each return under its signal and put a solid ground under the MCU [SZZA009 §2.1.2, §2.2.3]. Scope: TI's microcontroller boards, 1999 | the interface needs controlled impedance (JLCPCB offers it from 4 layers [JLC-CAP]); a layout skill's rule asks for a plane (`high-speed-digital-layout`, `interface-layout`, `power-pcb-layout`); radiated emissions are a requirement and the board will not be scanned before release |
| On 4 layers, drop the 1000 pF filter capacitor | one part type and its joints | None if the emissions test passes. TI: it "may not be needed on four-layer boards", but draw it and delete it only after screen-room testing [SZZA009 §2.2.4] | until the emissions test: keep the footprint, fit it DNP after a pass |
| Vias 0.30/0.60 mm, not smaller | the via surcharge (`pcb_cost.py`) | Fewer vias fit, so the ground grid of a 2-layer board gets coarser; TI asks for "as many through holes as can physically fit" [SZZA009 §2.2.3] | a fine-pitch part cannot escape at 0.30/0.60 |
| No via-in-pad below 6 layers | the filled-and-capped process (`pcb_cost.py`) | A neck between pad and via adds inductance and thermal resistance (rule of thumb) | the part's datasheet puts vias in its exposed pad for heat or ground |
| Basic or preferred part, not extended | the loading fee per part type (`jlc_cost.py` levers) | The cheap part can have another dielectric, tolerance, voltage or ESR. A class-II MLCC loses capacitance under DC bias (`power-circuit-design` §3, §9); a ferrite bead loses impedance (`mcu-circuit-design` §2) | the circuit depends on the parameter that differs: check it in both datasheets, not the value alone |
| Hand-soldered through-hole parts | the manual-joint fee | Joint quality depends on who solders (rule of thumb) | volume above a few boards |
| Panel of small boards | unit price [JLC-CAP] | Depaneling stress near the edge (rule of thumb): keep parts and copper off V-cut edges (`pcb-design-rules` edge clearance) | – |

Noise is set mostly by layout, not by money: return paths, loop areas and placement cost nothing [SZZA009 §4]. Spend on layers only when the layout rules cannot be met on fewer.

## 6. Checklist

- [ ] Kit synced; repo scaffolded; KiCad project created; `.claude/`, `.github/agents/`, `AGENTS.md`, `CLAUDE.md` and `.hardware-agent-kit.json` committed.
- [ ] Every gate: `trace.py` passes; superseded citations fixed; `PROJECT_CONTEXT.md` updated; sign-off recorded in `docs/plan.md`.
- [ ] Before a review: `export_review.py` run after the last board edit; the design guide's go/no-go list current.
- [ ] Before an order:
  - `export_bom.py`;
  - `jlc_stock.py` green for the build quantity (packages, lifecycle, alternates);
  - `jlc_cost.py` for the build quantity, with the bare-PCB and shipping prices from JLCPCB's quote; for each fee-paying part type, a basic or preferred equivalent or hand soldering weighed;
  - `pcb_cost.py`: each surcharge or order option removed, or kept with a reason (§5.1);
  - `place.py gate` assembly checks clean;
  - `export_jlcpcb.py`;
  - rotations checked in the fab's viewer;
  - the fab's DFM report reviewed;
  - `revision.py check`; `export_release.py`; tag the commit `<board>-v<REV>`; a `docs/changes.md` row for the revision.

## 7. References

- Project pattern: plan, decisions, requirements traced to firmware, reviewer agents, export scripts. Source: three real board repos (a power supply, a three-phase motor driver, a robot controller).
- The kit's `docs/design.md` D12, D27, D47.
- [SZZA009] Texas Instruments, *PCB Design Guidelines for Reduced EMI*, SZZA009, November 1999: §2.1.2 Two-Layer vs Four-Layer Boards, §2.2.3 Gridding to Create Planes, §2.2.4 Bypassing and Ferrite Beads, §4 Summary. https://www.ti.com/lit/an/szza009/szza009.pdf
- [JLC-CAP] JLCPCB, Rigid PCB Capabilities and its FAQ, https://jlcpcb.com/capabilities/pcb-capabilities (fetched 2026-12-14; quoted in `profiles/jlcpcb_pcb.json`).
- Not run in this skill's build environment (no KiCad 10, no network): the kicad-cli exports, the JLC stock lookup and the datasheet fetch. Their logic is unchanged from the board repos where they ran.
