# stepper-ble — Agent Rules

<!-- hw-shared:begin 0.3.0 sha256:c08f5acf116bb3c6 -->
Canonical rules for Claude, Copilot and sub-agents on a KiCad board repository. Sections marked *(shared)* come from
gabrielfrasantos/hardware-agent-kit: edit them there, not here. *(repo)* sections belong to this repository.
*Exceptions* overrides a shared rule.

## Behaviour *(shared)*

- **Be as terse as possible.** No preamble or closing summary. Report file paths and pass/fail.
  In a long task, give a one-line status when you start each new step.
- Everything you write — docs, agent files, PR text — uses the fewest words that stay unambiguous.
- Prose (docs, comments, agent files, commit and PR text) follows ASD-STE100 Simplified Technical English:
  one word, one meaning; active voice; one instruction per sentence; sentences ≤ 20 words (procedures) or ≤ 25 (descriptions).
- Ambiguous request: ask. Clear request: act.
- Do only what was asked. No unrelated changes, no extra features.
- Batch reads, don't re-read, prefer targeted edits.
- Never change a shared section. Add a deviation to *Exceptions* only when the user approves it.

## Workflow *(shared)*

1. Read `docs/plan.md`. Work only in the current phase.
   Do not start a phase before the owner signs off the gate of the previous phase.
2. Read *Domain* and *Build*. Load the skill for the work (see *Skills*) before you start.
3. Change the schematic in `scripts/schgen/`, not in the `.kicad_sch` files. Build it.
   Then check it against intent.
4. A changed decision gets a new `D-<NNN>` row in `docs/decisions.md`.
   Mark the old row "Superseded by D-<NNN> (date)". Never delete it.
5. Run the *Build* commands that the change touches. Fix each failure.
   Never weaken a gate, a baseline or a test to get green.
6. Run `trace.py` at each gate. Update `PROJECT_CONTEXT.md` at each gate.
7. Design change: run the `board-reviewer` agent, or ask the user to run it. Fix each BLOCKER.
   Fix each MAJOR finding, or record an accepted deviation in `docs/decisions.md`.
8. Report changed files and the pass/fail of each command.

## Commits & pull requests *(shared)*

release-please makes the changelog and the version from these titles. It ignores a title that is not a Conventional Commit.

- Write each commit title and each pull request title as a Conventional Commit: `<type>(<scope>)!: <summary>`.
- Types: `feat`, `fix`, `perf`, `refactor`, `docs`, `test`, `build`, `ci`, `chore`.
  Only `feat`, `fix` and `perf` go into the changelog.
- Scope: the sheet, block or tool the change touches, e.g. `fix(power): ...`. Omit it if no single scope fits.
- Breaking change: add `!` after the scope and a `BREAKING CHANGE:` footer.
- Summary: imperative, sentence case, no full stop, ≤ 72 characters.

## Sources *(shared)*

- Every number needs a source: a datasheet (document ID and section), an app note, a standard, the fab's capability
  page, a firmware file and line, or a script in `simulation/` that reproduces it.
- A number without a source is marked **ASSUMPTION** and listed in the open items of its document.
- The firmware is the requirement source. Each `docs/requirements.md` row traces to a firmware `REQ-*` ID,
  a firmware file and line, a skill section, or a `D-<NNN>`.
- `trace.py --firmware <checkout>` confirms that each cited `REQ-*` ID exists in the firmware.
- The datasheet wins over a skill. A decision that departs from a skill states the reason.

## Parts & pins *(shared)*

- Each BOM line has an LCSC number and an MPN (`library_check.py`). Check stock before each gate (`jlc_stock.py`).
- `REV` in `scripts/schgen/config.py` is the board revision. Tag each release `<board>-v<REV>`.
  Record each change and erratum in `docs/changes.md`.
- The firmware's pin needs are in `pin-data/pin-needs.txt`.
  `pins.py assign` writes `pin-data/pinmap.txt` after placement. A decision freezes it.
- `pins.py export` writes `pin-data/board.json`, the board description for firmware (D41).
  Commit it with each pin or rail change. CI checks it with `--check`.

## Layout *(shared)*

- The owner places and locks the anchors. Never move a locked footprint.
- Placement findings are proposals: the rule, the measured problem, the smallest move.
- The owner routes the critical nets. Autoroute only the other nets (`pcb-routing`).
- Board rules come from the fab profile (`pcb_rules.py apply`). Net classes come from `pcb-copper`.
- Run `git config core.hooksPath .githooks` once per clone. The pre-commit hook turns teardrops on in each staged board.
  KiCad 10 places new vias without them (`pcb_rules.py teardrops`).
- Clean up after routing with `pcb_rules.py cleanup`: dangling copper, collinear joints, jogs. It also deletes
  unfinished routes. Run `--check` first, and use `--skip tracks,vias` on the owner's work in progress.

## Tools *(shared)*

- KiCad 10 or later. The scripts read and write KiCad files as S-expressions and call `kicad-cli`.
  No `pcbnew` (SWIG) code.
- The skills and their scripts are in `.claude/skills/<skill>/`. `$HW` is `.claude/skills`.
- Python packages: `pip install -r .claude/skills/requirements.txt`.

## Skills *(shared)*

Load the skill before the work, when it is installed:

| Work | Skill |
|---|---|
| Project files, requirements, decisions, gates, exports, BOM and stock | `hardware-project` |
| Scripted checks and the review package | `design-review` |
| Schematic as code, library, netlist checks | `schematic-capture` |
| Fab rules, teardrops, pours, layout-quality gates | `pcb-design-rules` |
| Net classes | `pcb-copper` |
| Board from schematic, placement, MCU pin assignment | `pcb-placement` |
| Autorouting of non-critical nets | `pcb-routing` |
| A vendor's layout block (RF, NFC, power stage) from `reference/` | `reference-block` |
| Test points and fixture access for production test | `production-test` |
| MCU support circuits: supplies, decoupling, clocks, debug, GPIO, ESD | `mcu-circuit-design` |
| Input protection, rails, bridges, gate drive, current sense | `power-circuit-design` |
| Op-amps, references, ADC drive, sensors | `analog-circuit-design` |
| SPICE suite in `simulation/` | `circuit-simulation` |
| Power stages, high-current copper | `power-pcb-layout` |
| 2.4 GHz radios | `rf-layout` |
| Memories, displays, cameras, clocks | `high-speed-digital-layout` |
| USB, CAN, RS-485, Ethernet, connector ESD | `interface-layout` |

## Documentation *(shared)*

- One fact, one place: its source. Link to it; never restate it.
- Pins, values, nets, coordinates, check counts and results live in source files and script outputs.
  Do not copy them into prose. Link to the file, or generate the document from it.
- Three kinds of document:
  - Overview (`README.md`, `docs/architecture.md`): blocks, rails, interfaces. It changes with the architecture only.
  - Contract (`docs/requirements.md`, the firmware interface): exact. It changes with the contract only.
  - Decision log (`docs/decisions.md`): one row per decision, ≤ 80 words: what, what was rejected, why.
    An old row may be trimmed to this; git keeps the full text.
- A topic document (`docs/<topic>.md`) gives the method, the reasons and the open items. It links to results.
- Check results go in the commit message, CI or `simulation/REPORT.md`, not in `docs/`.
- If a routine change would make a sentence wrong, delete the sentence or generate it.
- A design change touches its source, one decision row, and `requirements.md` if the contract changes.
- Visuals: Mermaid or ASCII.

## Review *(shared)*

- The `board-reviewer` agent reviews. It is read-only and works from `review_exports/<board>/` (`export_review.py`).
- `docs/requirements.md` is the contract, `simulation/REPORT.md` the evidence, `docs/decisions.md` the intent and
  `docs/design-guide.md` the board rubric.
- CI is a guardrail, not a review. Only the owner signs off a gate.
<!-- hw-shared:end -->

## Domain *(repo)*

- Board: 24 V stepper driver (DRV8711, eight external FETs) with Bluetooth LE (STM32WB55CG, PCB antenna).
- Firmware: none.
- Fab and assembler: jlcpcb, 4 layers.
- MCU: `U401`. Public worked example of the kit; placed, not routed.

## Build *(repo)*

The CI job `example-board` runs these on each pull request.

```bash
HW=.claude/skills
B=hardware/stepper-ble/stepper-ble.kicad_pcb
python3 scripts/make_library.py
python3 $HW/schematic-capture/scripts/schgen.py build scripts/schgen/config.py
python3 $HW/schematic-capture/scripts/schgen.py check scripts/schgen/config.py
python3 $HW/schematic-capture/scripts/schgen.py equivalence scripts/schgen/config.py HEAD
python3 $HW/pcb-placement/scripts/sync.py $B --check
python3 $HW/pcb-design-rules/scripts/pcb_rules.py check $B --allow-unrouted --gate zone_islands=2
python3 $HW/pcb-copper/scripts/netclasses.py check $B
python3 $HW/pcb-design-rules/scripts/silk.py check $B
python3 $HW/pcb-placement/scripts/place.py gate $B --enforce --baseline hardware/stepper-ble/placement-baseline.json
python3 $HW/pcb-placement/scripts/pins.py check $B --mcu U401 --needs pin-data/pin-needs.txt
python3 $HW/pcb-placement/scripts/pins.py export $B --mcu U401 --needs pin-data/pin-needs.txt --voltage VM=24 --voltage VIN_RAW=24 --check
python3 $HW/schematic-capture/scripts/library_check.py $B
python3 $HW/hardware-project/scripts/revision.py check
python3 $HW/hardware-project/scripts/trace.py
python3 $HW/design-review/scripts/review.py hardware/stepper-ble --allow-unrouted --voltage VM=30 --voltage VIN_RAW=30 --out review
```

## Exceptions *(repo)*

- No firmware repo (D-017): each `docs/requirements.md` row traces to a decision or a skill section.
- `.claude/skills/`, `.claude/agents/` and `.github/` are synced by CI, not committed: the kit holds the sources.
- The board is placed, not routed (D-027): `--allow-unrouted` on `pcb_rules.py check` and `review.py`.
- `--gate zone_islands=2`: two pour islands are accepted before routing (README, *Gates*). The cause is not recorded.
- `--voltage VM=30 --voltage VIN_RAW=30`: the 30 V maximum input; the net names do not state it.
- `pins.py export --voltage VM=24 --voltage VIN_RAW=24`: `board.json` gives firmware the 24 V nominal input (HW-PWR-001).
