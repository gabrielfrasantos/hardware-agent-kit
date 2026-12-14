---
name: pcb-design-rules
description: Set a KiCad 10 board's rules from the fab's capabilities (JLCPCB, Seeed), turn on teardrops, record the stack-up, and gate shorts, clearance, DRC, geometry, copper quality and silkscreen. Use when you set up a board or check a layout.
---

# PCB design rules and layout quality gate (KiCad 10+)

Use this skill to set a board's fab rules before routing, and to check a routed board before review or ordering. It has three layers:

| Layer | What sets it | What it catches |
|---|---|---|
| KiCad defaults | a new project | generic values; several checks are **off** (minimum clearance 0, mask web 0, no PTH annular or pad-hole spacing rule, no angle rule) |
| **Fab profile** | `pcb_rules.py apply` | what the fab can build: track/space, vias, drills, annular rings, hole spacing, edge, mask, silk; 45° corners in DRC; teardrops on; the stack-up's layer roles |
| **Gate** | `pcb_rules.py check` | shorts and clearance (checks that cannot be switched off or excluded), copper below the fab minimum, and what DRC passes but a reviewer rejects: off-grid angles, 90° corners, mid-track branches, jogs, too many segments or vias, detours; teardrops off or not drawn, pour islands and necks, split or unstitched ground, signals over gaps in their reference plane |

DRC-clean is the floor. A board is done when `check` passes.

**Rules and house style.** The fab limits, shorts, clearance, acute angles and drilled-pad teardrops are manufacturing rules. Each has a source. The other geometry gates encode the owner's **house style** for a clean, reviewable layout:
- octilinear tracks and 45° corners;
- branches on pads, no jogs;
- mostly horizontal and vertical runs, with short diagonals.

IPC-2221C's contents and JLCPCB's capabilities set no corner-angle rule [IPC-2221C][JLC-CAP]. These gates stay hard by the owner's choice. Report them as "house style", not "IPC" or "the fab".

The script is `scripts/pcb_rules.py`. The copper checks are in `scripts/copper.py` and need `pip install shapely scipy`; the rest is standard library. The script reads and writes **KiCad 10 or later** files only. It refuses an older board: open and save it in KiCad 10 first. Fab data is in `profiles/<fab>.json`, stack-up templates in `profiles/stackups.json`. Each has source URLs and the date it was checked. If `scripts/` is not next to this file (e.g., the skill was installed as a single SKILL.md), get both folders from github.com/gabrielfrasantos/hardware-agent-kit, path `skills/pcb-design-rules/`.

## 1. Workflow with the user

The user places and locks the main parts and draws the outline. You set the rules, route and check.

1. **User:** in KiCad, run *Tools → Update PCB from Schematic*. Place and **lock** the parts that set the layout: connectors, power stage, heatsink parts, MCU, mounting holes. Draw `Edge.Cuts` and save.
   - If the board was routed before, first delete the old tracks and vias (*Edit → Global Deletions → Tracks, Vias*). Keep zones only if their outlines still fit.
2. **You:** apply the fab rules and net-class design values:
   ```bash
   python3 scripts/pcb_rules.py apply hardware/board/board.kicad_pro --fab jlcpcb --netclasses
   # or the strictest of several fabs, so the board can go to either:
   python3 scripts/pcb_rules.py apply board.kicad_pro --fab jlcpcb,seeed --netclasses
   ```
   - `apply` reads the copper layers from the board.
   - It ends with `loads OK` only after KiCad has actually parsed the rules file (§4).
   - It turns teardrops on, except on nets of the `DIFF_*` and `RF_*` classes: teardrops shift a matched line's impedance (§2.1). `--teardrop-classes` changes the list. `--teardrop-exclude 'RF|ANT'` adds nets by name.
   - It records the layer roles. Use `--stackup SIG,GND,PWR,SIG` when the board does not follow the template (§3.2).
   - `apply` sets KiCad's per-pad and per-via teardrop flags. KiCad draws the teardrops at the next zone fill (*B*). `check` confirms they exist.
   - KiCad 10 places each new or shoved via, and each pad from the library, with teardrops off [KICAD-SRC]. `pcb_rules.py teardrops` turns them on again. The kit's pre-commit hook runs it on each staged board: run `git config core.hooksPath .githooks` once per clone.
3. **You:** route in phases: power first, then sensitive analog, then digital. Follow the domain skill (`power-pcb-layout`, `interface-layout`, `high-speed-digital-layout`, `rf-layout`).
   - After each phase, run `check --allow-unrouted`. Fix what it reports before the next phase. Never defer shorts and clearance violations.
   - Pours: fill and save before `check` (*B*), or let `check` refill a copy (§2.4). Fix islands, necks and unstitched ground when they appear, not at the end.
4. **You:** run the final `check` with no flags. It must exit 0. Attach the report to the PR or give it to the user.
5. **Fab order:** open the profile's source URLs again. Fab capabilities change; the profile records the date it was checked.

## 2. The script

```bash
python3 scripts/pcb_rules.py profiles                        # list fab profiles
python3 scripts/pcb_rules.py apply <board.kicad_pro|.kicad_pcb> --fab jlcpcb[,seeed] [--layers N] [--netclasses] \
        [--stackup SIG,GND,PWR,SIG] [--no-teardrops] [--teardrop-exclude REGEX] [--teardrop-classes DIFF_*,RF_*]
python3 scripts/pcb_rules.py teardrops <board.kicad_pcb> [--check] [--teardrop-exclude REGEX] [--teardrop-classes PATTERNS]
python3 scripts/pcb_rules.py cleanup <board.kicad_pcb> [--check] [--skip tracks,vias,merge,jogs]
python3 scripts/pcb_rules.py check <board.kicad_pcb> [--fab ...] [--allow-unrouted] [--no-drc] [--no-floor] \
        [--no-copper] [--baseline REF.kicad_pcb | git:REV] [--gate NAME=LIMIT] [--report report.md] [--json metrics.json]
python3 scripts/test_pcb_rules.py && python3 scripts/test_copper.py && python3 scripts/test_cleanup.py   # no KiCad needed
```
The script finds `kicad-cli` (KiCad 10+) via `--kicad-cli`, `$KICAD_CLI` or `PATH`. The geometry and copper checks parse the `.kicad_pcb` directly. With `--no-drc` they run with no KiCad installed.

### 2.1 `apply` writes
- **Board Setup → Constraints** (`.kicad_pro`): the fab minimums for clearance, track, via annular/diameter, drill, hole-to-hole, hole clearance, copper-to-edge, silk clearance, text height and thickness. With several fabs, it takes the **largest** minimum of each.
- **Severities:** `track_angle` and every copper-safety check set to **error**. KiCad defaults `hole_to_hole` to a warning.
  - Copper-safety: shorts, tracks crossing, clearance, hole clearance, hole to hole, copper to edge, zones intersecting, solder-mask bridge, creepage, annular width, track width, drill size.
- **Solder-mask minimum web** in the board's setup. It is a board property, not a project one.
- **`<project>.kicad_dru`**: a managed block between `# BEGIN pcb_rules` and `# END pcb_rules` markers. The block goes **first** in the file, so rules you add after it win. It holds:
  - PTH-pad annular ring;
  - pad hole to pad hole, different nets only (same-net thermal-via arrays inside a footprint are exempt);
  - PTH-pad hole to copper;
  - NPTH minimum drill;
  - inner-layer track width, where the fab has one (Seeed 4+ layers);
  - SMD pad-to-pad clearance, **only between net classes whose clearance is below it** (§4);
  - `track_angle (min 134)`: **45° corners only**. The 1° tolerance absorbs an autorouter's rounding: Freerouting's 45° bends land at 134.96°. KiCad reads the limit in whole degrees, so 134.5 would act as 135 (KiCad 10.0.8, 2026-11-22). No 90° or acute corners. No branches in the middle of a track or on a via (§4 lists exactly what KiCad flags).
- **`--netclasses`**: raises the Default net class to the profile's design values. It only raises, never lowers. You set the other classes (power, HV, USB) from the domain skill.
- **Teardrops** (unless `--no-teardrops`): KiCad 10 keeps a `(teardrops … (enabled yes|no))` block on every pad and via. `apply`:
  - turns it on for every netted copper pad and every via, and inserts KiCad's own default block where there is none;
  - turns it off for nets of the `--teardrop-classes` (default `DIFF_*,RF_*`) and nets matching `--teardrop-exclude`;
  - ticks SMD pads, PTH pads and vias in *Edit → Edit Teardrops*. KiCad 10 reads these targets only in that dialog: new items do not get teardrops from them [KICAD-SRC];
  - records the choice in the managed block. `check` and `teardrops` read it back.

  `teardrops` sets the flags again with the recorded choice, without the rest of `apply`. `--check` changes nothing and exits 1 when a flag is wrong. The kit's `.githooks/pre-commit` runs it on each staged `.kicad_pcb` and stages the result. A board with unstaged edits is only checked, so the hook never commits them. If KiCad has the board open, reload it after the commit: its next save writes the old flags back.

  Why: at drilled pads and vias, teardrops add mechanical strength and tolerate drill misregistration [KICAD-TD]. JLCPCB advises considering them where the annular ring is small [JLC-TD]. On SMD pads they are optional. They change the impedance of a matched line where it meets a pad or via.
- **Stack-up roles**: `# stackup: F.Cu=SIG In1.Cu=GND …` in the managed block, from `--stackup` or the template for the layer count (§3.2). `check` uses them to find each signal layer's reference plane and the layers that must be solid ground.
- Re-run `apply` after you change net classes or the layer count: the pad-to-pad rule depends on both. `apply` is idempotent: a second run changes nothing.

### 2.2 Shorts and clearance in `check`
`check` never trusts the project's own settings for these. With KiCad:
1. It copies the project to a temporary folder. In the copy, it forces every copper-safety check to error and **removes DRC exclusions of those checks**. A short that someone excluded or downgraded to a warning still fails.
2. It runs DRC with zones refilled, schematic parity and `--all-track-errors`. Without that flag, KiCad reports only the first error on each track, so a short can hide behind another violation.
3. **Fab floor:** a second DRC run with only the fab's absolute minimums as rules. These are clearance, track width, hole to copper, hole to hole, copper to edge, drill and via annular ring. The pass catches copper below what the fab can etch, even when a custom rule or net class allows it. It runs when `apply` recorded a fab in the rules file, or with `--fab`. `--no-floor` skips it.

Without KiCad (`--no-drc`), the script checks copper itself: tracks, arcs, vias and pads of different nets on a shared layer. Touching copper is a short. A gap below the fab minimum is a violation. With no fab known (no `--fab`, none recorded by `apply`), the minimum is the strictest of all profiles, and a warning says so. Arcs are split into chords within 1 µm of the arc. Round, oval and rounded-rectangle pads are exact; other pads use their rectangle. Zones, net-class clearances and custom-shaped pads need KiCad. On a real power-supply board, at a 0.2 mm limit, it flagged the same 32 net pairs as KiCad 10.0.6 DRC.

### 2.3 Gates

| Gate | Default | Kind | Meaning |
|---|---|---|---|
| DRC errors + schematic-parity errors + unconnected | 0 | hard | KiCad DRC; `--allow-unrouted` drops unconnected items while routing is in progress |
| `shorts` | 0 | hard | copper of different nets touching (`shorting_items`, `tracks_crossing`) |
| `clearance_violations` | 0 | hard | every other copper-safety violation (§2.1 list) |
| `below_fab_minimum` | 0 | hard | fab-floor pass |
| `dangling` | 0 | hard (soft with `--allow-unrouted`) | tracks or vias connected at one end only |
| `orphan_copper_nets` | 0 | hard | tracks, vias or pours on a net no pad has, e.g. left by a net renamed in the schematic after *Update PCB from Schematic* or `pcb-placement` `sync.py` (both update pads only). Re-net or delete that copper |
| `via_net_changes` | 0 | hard (with `--baseline`) | a via at the same position as in the reference board (a file, or `git:REV` for the same file at a git revision), now on another net. In CI, `--baseline git:origin/main` catches vias re-netted by an edit or a sync |
| `acute_corners` | 0 | hard | tracks meeting off a pad at < 90°: acid traps (the manufacturing concern; secondary sources [ACID]), doubled-back tracks, Y-branches |
| `any_angle_segments` | 0 | hard, house style | segments (≥ 0.05 mm) not within ±0.5° of 0/45/90/135° |
| `right_angle_corners` | 0 | hard, house style | two segments meeting off a pad at < 135°, i.e. 90° corners, including turns on a via |
| `track_junctions` | 0 | hard, house style | three or more tracks meeting off a pad: tees in mid-track or on a via |
| `jogs` | 0 | hard, house style | zero-length segments, and interior segments < 0.25 mm between **parallel** runs (sideways steps). A short 45° miter is not a jog |
| `diagonal_length_pct` | 20 % | soft, house style | share of the routed length that runs at 45°: most tracks run horizontal or vertical (§5) |
| `long_diagonals` | 0 | soft, house style | 45° segments longer than 2 mm (`DIAG_MM`): diagonals stay short, as miters and short escapes |
| `short_segment_pct` | 10 % | soft | interior segments < 0.5 mm |
| `segments_per_connection_p90` | 8 | soft | segments per pad-to-pad connection, 90th percentile over nets |
| `vias_per_connection_max` | 4 | soft | worst net |
| `detour_p90` | 1.6 | soft | routed length / Manhattan minimum spanning tree of the net's pads; nets with zones are skipped |

The report lists:
- every short and clearance violation, with item descriptions and coordinates;
- examples of each geometry failure;
- the worst nets;
- the H/V/other split of routed length per copper layer.

Exit status is 1 when a hard gate fails.

The copper gates and their kinds (hard or soft) are in the §2.4 table. `check` applies them the same way.

The two diagonal gates are calibrated on the owner's boards, which predate the instruction. A motor driver is 30.5 % diagonal, with 180 diagonals over 2 mm. A robot controller is 34.3 %, with 137 (2026-11-20). Expect warnings on escapes from rotated or fine-pitch parts and on copied vendor blocks (`reference-block`). Fix the rest.

Override a geometry gate only for a stated reason. Example: a footprint rotated 30° whose pads force off-grid escapes, `--gate any_angle_segments=4`. Write the reason in the PR. Never override `shorts`, `clearance_violations` or `below_fab_minimum`; fix the copper.

### 2.4 Copper: teardrops, pours, planes (`copper.py`)

Measured from the zone fills. With KiCad, `check` refills the zones on its project copy. If the installed `kicad-cli` has `pcb drc --save-board`, it measures that refilled copy. Otherwise, it measures the saved fills. A copper zone with no fill fails `zone_unfilled`: fill (*B*) and save.

| Gate | Default | Kind | Meaning |
|---|---|---|---|
| `teardrops_disabled` | 0 | hard | a via or plated-hole pad with a track ending on it whose teardrop flag is off (excluded nets and classes aside) |
| `teardrops_disabled_smd` | 0 | soft | the same for an SMD pad |
| `teardrops_missing` | 0 | soft | flag on, track narrower than `filter_ratio` × the pad, pad not in a pour of its own net, and no teardrop drawn. KiCad skips some itself (e.g. a bend too close to the pad), so it is a warning |
| `zone_unfilled` | 0 | hard | copper zones with a net and no fill |
| `zone_islands` | 0 | hard | fill pieces touching no pad, via or track of their net |
| `zone_necks` | 0 | hard | a fill piece that falls into several connected parts when opened at the net's track width (its net class; at least the zone's minimum width): the narrowest point sets the rating (`power-pcb-layout` §3). A ground part beyond the neck that has a via of its own is not counted: the plane carries its current |
| `gnd_plane_splits` | 0 | hard | a layer with role GND whose main ground net is not one piece (≥ 1 mm²), or has none. Another ground net on the same layer (a separate PGND) is a partition by design, not a split |
| `unstitched_ground` | 0 | hard | on multilayer boards, a ground piece (≥ 1 mm²) with no via or through-hole pad of its net: joined to the rest only through SMD pads |
| `gnd_via_max_distance_mm` | 3.6 | soft | largest distance from any point of a ground fill to the nearest ground via or THT pad. 3.6 mm is the worst case of a 200 mil (5.08 mm) grid *(derived)*, the widest stitching pitch the sources give (`high-speed-digital-layout` §11: 200 / 100 / 50 mil); RF areas need far less (`rf-layout` §2: 1–1.3 mm) |
| `signal_over_plane_gap_mm` | 0 | soft | routed length of non-poured, non-ground tracks with no fill under them on their reference layer (the nearest GND or PWR layer, §3.2). Fast signals must not cross a split or void [SPRAAR7J 2.4]; it becomes hard for fast net classes once `pcb-copper` defines them |

The report lists examples with coordinates for each.

### 2.5 CI
Run `check` on pull requests next to ERC/DRC. [kicad-bot](https://github.com/embedded-pro/kicad-bot) is one action: it installs KiCad 10, runs ERC/DRC and leaves `kicad-cli` on `PATH` for the steps after it.

Installing from the PPA by hand (`ppa:kicad/kicad-10.0-releases`) also works, with one catch. On `ubuntu-latest` (26.04), apt reads only the amd64v3 indexes. The KiCad PPA does not publish them, so apt quietly installs Ubuntu's KiCad 9 instead. Limit the PPA source to the machine's dpkg architecture, as kicad-bot's `scripts/install-kicad.sh` does. Then check `kicad-cli version`.
```yaml
- uses: actions/checkout@<sha>
- uses: embedded-pro/kicad-bot@<sha>   # v0.1.5 or later; pin actions to a commit
  with: {kicad-version: "10", run-verify: "true", project-dir: hardware/board}
- run: |                               # the skills are synced into .claude/skills/ by the kit
    pip install -r .claude/skills/requirements.txt
    python3 .claude/skills/pcb-design-rules/scripts/pcb_rules.py check \
      hardware/board/board.kicad_pcb --report pcb-quality.md
    python3 .claude/skills/pcb-design-rules/scripts/silk.py check hardware/board/board.kicad_pcb
```
Expect red CI while routing is in progress. Unconnected items, dangling tracks and quality gates fail until the layout is finished. Use `--allow-unrouted` on work-in-progress branches if the team wants that. Shorts and clearance still fail.

### 2.6 Silkscreen (`silk.py`)
The silkscreen carries the **references, one revision text and one logo**, and nothing else (D40, house style): no values, no other free text, no second copy of the reference. Footprint outlines and polarity marks stay.
- **Revision text:** one board-level text with `${REVISION}` (KiCad fills it from the board's title block), or the title block's revision written out. `hardware-project`'s `revision.py apply` writes `REV` into the title block and adds `Rev ${REVISION}`. It must sit inside the board, clear of pads, silkscreen lines and references, at the fab's minimum size.
- **Logo:** one footprint with silkscreen graphics and no pads (its reference may stay hidden). More than one is a finding. None is a note; `check --require-logo` makes it a finding.

Every reference must be readable:
- at the fab's minimum text height and stroke (JLCPCB 1.0 / 0.15 mm, from the profile);
- clear of every pad by the fab's silk-to-pad distance (JLCPCB 0.15 mm);
- off every silkscreen line and every other reference by KiCad's silk clearance (0.15 mm), and inside the board.
```bash
python3 scripts/silk.py apply hardware/board/board.kicad_pcb       # after placement, again after any move
python3 scripts/silk.py check hardware/board/board.kicad_pcb --report silk.md
```
`apply`:
- It hides each footprint's Value, every free text (the fab layer's `${REFERENCE}` copy included) and any other property on a silkscreen layer.
- It sets the references to the fab's minimum, on the footprint's own side.
- It moves each reference to the first clear spot around its part. The order is above, below, right, left, the corners, then farther out up to 6 mm. It tries upright first, then turned 90°. It avoids other parts' courtyards where it can. It places parts largest first.
- It drops optional layers that no item uses (`User.*`, `Eco*`, `Dwgs`, `Cmts`), so a fresh board opens without a stack of empty layers.

Text is measured with KiCad 10's stroke font: a table of each character's advance and ink, measured with pcbnew 10.0.8. A reference's box contains KiCad's own text box and is at most 0.03 mm larger. Clearance to lines and to other references is measured from one box per character. KiCad's DRC measures to the strokes, which is finer. So `check` can flag a reference that KiCad passes by a few hundredths of a millimetre. It does not pass one that KiCad flags. On the rebuilt example, the old single-width estimate passed three references that KiCad's DRC flagged at 0.10–0.146 mm (2026-11-22).

`apply` lists the references it could not place. A reference with no clear spot means the placement leaves no room for it. Give the part's neighbours a lane (`pcb-placement` §1). Do not shrink the text below the fab's minimum.

`check` fails on:
- any visible text other than a reference;
- a hidden or undersized reference;
- a reference on a pad, a silkscreen line or another reference, or off the board.

On the example board (102 parts, 0402 passives around a QFN-48), `apply` placed all 102 references and `check` passes. KiCad's DRC then reports no silkscreen findings. Before, it reported 199 overlaps and 199 silk-over-copper findings (KiCad 10.0.8, 2026-11-22). The first placement left no lanes; there, 11 references found no spot.

### 2.7 Clean-up (`cleanup.py`)

KiCad 10 has *Tools → Cleanup Tracks & Vias* in the GUI only; `kicad-cli` has no clean-up [KICAD-SRC]. `pcb_rules.py cleanup` does it on the board file, and it also straightens jogs. Needs shapely.

| Step | `--skip` | What it does |
|---|---|---|
| Null segments, duplicate vias | `tracks`, `vias` | deletes zero-length tracks, and all but one via of a net at one point |
| Dangling tracks | `tracks` | deletes a track with an end that touches no copper of its net on its layer within half its width, again until none is left. KiCad's rule (`TestTrackEndpointDangling`), so a whole unfinished route goes |
| Dangling vias | `vias` | deletes a via connected on fewer than two copper layers. A via connects to copper its pad overlaps, as in KiCad |
| Collinear merge | `merge` | joins two tracks of one net, layer and width that meet end to end in a straight line, with no pad, via or third track at the joint |
| Jogs | `jogs` | moves one run sideways onto the other's line, so the three tracks become one (§2.3 `jogs`). A run that ends on a via does not move. A far end stays inside its pad; a corner slides along its other track, so no angle changes. Refused when it brings copper closer to another net than the larger class clearance of the two. The report lists the jogs left and why |

Locked tracks and vias are never changed. Arcs are never changed and count as copper. Teardrops count as no copper: a refill draws them again. A zone with no fill counts as copper over its whole outline. `--check` writes nothing and exits 1 when there is something to do.

The dangling step deletes unfinished routes too. Run it with `--skip tracks,vias` while a route is in progress, or run `--check` first and read the list. After a write, refill the zones (*B*, or `kicad-cli pcb drc --refill-zones --save-board`), run DRC and reload the board if it is open.

## 3. Fab numbers (mm)

Minimums are the published capability. Design values are what `--netclasses` writes: inside the cheapest tier of both fabs, with margin.

| Rule | JLCPCB 2 L | JLCPCB 4+ L | Seeed | KiCad 10 default | Design value |
|---|---|---|---|---|---|
| Track / space | 0.10 / 0.10 | 0.09 / 0.09 | 0.1016 / 0.1016 (inner 0.15 on 4 L) | 0.2 / **0** | 0.15 / 0.15 |
| Via drill / diameter | 0.15 / 0.25 | 0.15 / 0.25 | 0.20 / 0.40 | 0.3 / 0.5 | 0.30 / 0.60 |
| Via annular ring | 0.05 | 0.05 | 0.10 | 0.1 | 0.15 *(derived)* |
| PTH-pad annular ring | 0.18 | 0.15 | 0.152 | none | — |
| Min drill / NPTH drill | 0.15 / 0.50 | 0.15 / 0.50 | 0.20 / 0.20 | 0.3 / — | — |
| Hole to hole / pad hole to pad hole | 0.20 / 0.45 | 0.20 / 0.45 | 0.30 / 0.45 | 0.25 / — | — |
| Hole to copper / PTH pad to track | 0.20 / 0.28 | 0.20 / 0.28 | 0.3048 / 0.3048 | 0.25 / — | — / 0.35 |
| SMD pad to pad | 0.15 | 0.15 | 0.1016 | — | — |
| Copper to edge | 0.20 (V-cut 0.40) | 0.20 (V-cut 0.40) | 0.30 | 0.5 | 0.50 *(derived)* |
| Solder-mask web | 0.10 | 0.10 | 0.10 option, default 0.32–0.35 | **0** | — |
| Silk line / text height / to pad | 0.15 / 1.0 / 0.15 | same | 0.1016 / 0.5842 / 0.1524 | 0.08 / 0.8 / 0 | — |

Sources and check dates are in `profiles/*.json`. Above its minimums, JLCPCB also recommends:
- a via 0.15 mm larger than its hole, and a 0.20 mm hole;
- a 0.20 mm PTH ring on multilayer boards at 1 oz.

Its average hole plating is 18 µm, which sets via current (`pcb-copper`). Impedance control (±10 %, 4 layers and up) and via-in-pad (filled and capped) are order options, not defaults [JLC-CAP].

### 3.2 Stack-up templates (`profiles/stackups.json`)

Layer roles top to bottom: SIG = signals with ground fill, GND = solid ground plane, PWR = power plane.

| Layers | Roles | Source |
|---|---|---|
| 2 | SIG / GND | *(derived)* from SPRAAR7J 2.4: the only reference a top-layer signal can have is an unbroken bottom ground fill |
| 4 | SIG / GND / GND / SIG | ADI's preferred 4-layer option: signals outside, both inner layers ground; fewer vias, and advantages for switch-mode supplies [ADI-EMI-4]. No signal references a power plane [SPRAAR7J 2.4]. Power runs as pours and wide tracks on the signal layers |
| 6 | SIG / GND / SIG / SIG / PWR / SIG | TI SPRAAR7J Table 3-1 (PWR is POWER/GROUND there; adjacent inner signal layers routed at 90° to each other) |
| 8 | SIG / GND / SIG / SIG / PWR / SIG / GND / SIG | TI SPRAAR7J Table 3-1 |

Each signal layer's reference is the nearest plane (GND on a tie).

**Alternative on 4 layers: SIG / GND / PWR / SIG** [SN75LVCP600S §11.1]: power plane next to ground. Use it with a stated reason, recorded with `apply --stackup SIG,GND,PWR,SIG`. The bottom layer then references the power plane. TI does not recommend that for fast signals [SPRAAR7J 2.4], so keep fast nets on top. Its usual argument is plane-pair bypass capacitance, which needs a thin dielectric. On JLC04161H-7628 the inner core is about 1.065 mm [JLC-STACK]. That gives about 3.8 pF/cm² *(derived: ε₀·4.6/1.065 mm)*: negligible next to the decoupling capacitors.

A board that departs from its template (e.g. power pours on an inner layer you call SIG) records its own roles with `apply --stackup`.

### 3.1 Where sources disagree

| Topic | Disagreement | Use |
|---|---|---|
| Via size | JLCPCB builds 0.15/0.25 mm but charges extra below a 0.30 mm hole (and for 0.20–0.25 mm holes below a 0.45 mm diameter); Seeed's standard minimum is 0.20/0.40 | 0.30/0.60 for general vias; smaller only under fine-pitch parts, and check the price |
| NPTH drill | JLCPCB 0.50, Seeed 0.20 | the profile you order from; 0.50 when portable |
| Silk text | JLCPCB 1.0 mm height, Seeed 0.58 mm | 1.0 mm (or 0.8 mm with the JLC warning accepted knowingly) |
| Mask web | both 0.10 mm, but Seeed only as an option; its default dam is 0.32 mm (green) / 0.35 mm (other colours) | 0.10 mm with LDI at JLCPCB (1:1 mask since June 2025); with Seeed, select the option or expect merged openings on fine pitch |
| Copper to edge | JLCPCB 0.20, Seeed 0.30, KiCad default 0.5 | 0.5 mm for routed edges; more near V-score |
| Inner copper | both default to 0.5 oz inner | state 1 oz on the order for inner power planes; it changes the stackup |

## 4. KiCad rule-engine facts (verified on KiCad 10.0.6)

- **A rules file that does not parse is silently ignored**. DRC then runs with no custom rules and reports nothing. So `apply` runs DRC on a temporary copy with a canary rule, and fails unless the canary fires. The fab-floor pass carries its own canary.
  - A unit in `track_angle` (`(min 135deg)`) makes the whole file invalid. Write a bare number, `(min 134)`.
  - `track_segment_length` is not in 10.0.6 (it is on KiCad's development branch). KiCad drops any file that contains it. `check` measures segment lengths instead.
- **`track_angle`** measures the angle between connected segments: straight = 180, a 45° bend = 135, a right angle = 90. Measured with `(min 135)`:
  - flagged: 90° corners, acute corners, tees (90°), Y-branches (45°), 90° turns on a via, and same-net tracks crossing mid-segment;
  - not flagged: 45° bends, and any number of tracks meeting on a pad.
  
  So "45° only" means branching happens on pads. `check` classifies the same cases as `right_angle_corners`, `track_junctions` and `acute_corners`.
- **By default DRC reports only the first error on each track**. `--all-track-errors` (kicad-cli) or *Report all errors for tracks* (GUI) shows the rest.
- **Copper that touches no pad takes its net from what it touches**. KiCad loads two overlapping floating tracks of different nets as one net, so it reports no short. Delete dangling copper; `check` gates it.
- **A custom-rule constraint replaces the net-class value and the Board Setup minimum, even when it is smaller**. Measured: with a 0.3 mm board minimum, a custom pad-to-pad `(min 0.05mm)` removed every board-minimum clearance violation between pads. The KiCad manual says more specific rules cannot override Constraints minimums; on 10.0.6 they did. So never write a blanket `clearance` rule: it lowers your HV and power classes too. Condition every clearance rule on the classes it is for. The fab-floor pass catches the damage.
- **When several rules match, the later one in the file wins**. That is why the managed block goes first.
- DRC lets gaps within 0.5 µm of the limit pass. The script's own copper check uses the same tolerance.
- `A.NetClass == 'X'` compares the net's effective class name. A net matching several class patterns has a composite effective class, so a condition on one class name may not match it.
- DRC truncates the violation list per type (a few hundred), so counts above that are lower bounds. Fix and re-run.
- Schematic parity reports nets whose sheet names contain `/`, because KiCad 10 escapes it. Avoid `/` in sheet names, then run *Update PCB from Schematic*.

## 5. Routing so the gate passes

- In the interactive router, set the corner style to **45°**: not 90°, and not arcs unless the design calls for arcs. Turn *Free angle mode* off. Turn *Optimize pad connections* and *Remove redundant tracks* on.
- **Branch on pads, not on tracks**. Start each branch from a pad (e.g., the decoupling capacitor pad, then on to the IC pin). Use a zone or a plane for nets with many branches (GND, supplies).
- Do not turn on a via. Enter and leave a via on different layers, or go straight through on the same layer.
- Set the grid to the pin pitch family (0.05 mm for metric parts, 0.0254/0.127 mm for inch parts) and route on it. Most jogs come from tracks ending off-grid on fine-pitch pads.
- **Most tracks run horizontal or vertical; diagonals are short** (house style). Use 45° only for corner miters and short escapes from pads, a few track widths long, not long runs across the board. A diagonal run is harder to review, packs worse next to its neighbours and blocks more routing channels. `check` measures it (`diagonal_length_pct`, `long_diagonals`), but the metric cannot see intent. Route clean, then read the report's longest diagonals. Straighten what has no reason.
- Give each outer layer a preferred direction (for example F.Cu mostly horizontal, B.Cu mostly vertical). For long crossings, change layer, not direction.
- After each phase, run `pcb_rules.py cleanup` (§2.7), refill the zones, then run `check`.
- Generated or scripted routing must emit only 0/45/90/135° segments with 45° corners. It must branch only on pads and merge collinear segments before it writes. Check it with `check --no-drc` before showing it to the user.

## 6. Pitfalls

- Ordering at the absolute minimum is possible, not free. Minimum vias and track/space trigger surcharges or lower yield. Route at the design values. Go to the minimum only locally, under a fine-pitch part.
- Footprint libraries ignore your fab: thermal-via arrays at 0.2 mm drill, PTH annular rings below 0.15 mm, mask webs below 0.1 mm. The `apply` rules find them. Fix the footprint, not the rule.
- Net-class clearances for mains, HV or isolation come from the safety standard (IPC-2221C, IEC 62368-1), never from the fab profile. The fab number is only the floor. KiCad's creepage check fires only with a creepage rule. No script writes one (`pcb-copper` §5).
- Copper weight changes the minimums: thicker copper needs wider track/space (Seeed: 2 oz needs 10/10 mil, 3 oz 15/15 mil). Re-check the profile when you order heavy copper.
- `--netclasses` only touches Default. Power and HV classes need explicit values from the domain skill.
- A DRC exclusion is a decision someone must be able to defend. `check` ignores exclusions of copper-safety checks on purpose.
- Run `check` on the saved board. DRC in a stale KiCad process can use cached project settings.

## 7. Checklist

- [ ] Fab chosen and `apply` run with the right `--fab` and layer count; output ends with `loads OK`.
- [ ] Stack-up roles right (template, or `--stackup` with its reason). Matched lines in a `DIFF_*` / `RF_*` class or in `--teardrop-exclude`.
- [ ] Impedance control ordered when any `DIFF_*` or `RF_*` class is used (JLCPCB: an order option, ±10 %).
- [ ] `git config core.hooksPath .githooks` run in the clone. Teardrops drawn after routing: zones filled (*B*) and saved.
- [ ] Net classes set: Default from `--netclasses`, power/HV/USB from the domain skills.
- [ ] Profile sources re-checked if the profile date is more than a few months old.
- [ ] Every routing phase followed by `pcb_rules.py cleanup` and `check --allow-unrouted`. Shorts and clearance at 0 after every phase.
- [ ] `silk.py apply` after placement and after any later move. `silk.py check` passes: references only, readable, on nothing.
- [ ] Final `check` exits 0. No shorts, no clearance violations, nothing below the fab minimum. DRC and schematic parity clean, no unconnected or dangling items. Every hard geometry and copper gate at 0.
- [ ] Soft-gate warnings explained or fixed; overrides justified in the PR.
- [ ] Report (`--report`) attached to the PR or sent to the user.
- [ ] Before ordering: the fab's own DFM analysis of the Gerbers reviewed (`hardware-project` Phase 4).

## 8. References

- JLCPCB, *PCB Manufacturing & Assembly Capabilities*: jlcpcb.com/capabilities/pcb-capabilities, and *Impedance calculation / stackups*: jlcpcb.com/impedance (checked 2026-11-04).
- Seeed Studio, *Fusion PCB Specification*: support.seeed.cc/portal/en/kb/articles/fusion-pcb-specification (checked 2026-11-04).
- KiCad 10 manual, *PCB Editor → Board Setup → Constraints* and *Custom design rules*: docs.kicad.org/10.0/en/pcbnew/pcbnew.html.
- [IPC-2221C] IPC-2221C, *Generic Standard on Printed Board Design* (Dec 2023, supersedes 2221B): §6.3 electrical clearance, creepage and dielectric spacing; no corner-angle rule in its contents. Table of contents: https://www.electronics.org/TOC/IPC-2221C-TOC.pdf
- [JLC-CAP] JLCPCB, *PCB Manufacturing Capabilities* (via recommendations, PTH ring 0.20 mm recommended on multilayer, 18 µm average hole plating, V-cut 0.4 mm, impedance ±10 %, via-in-pad), checked 2026-11-20. https://jlcpcb.com/capabilities/PCB-capabilities
- [JLC-TD] JLCPCB blog, *PCB Teardrop You Should Know*. https://jlcpcb.com/blog/pcb-teardrop-you-should-know
- [KICAD-TD] KiCad 10 manual, *PCB Editor → Teardrops*. https://docs.kicad.org/10.0/en/pcbnew/pcbnew.html
- [ACID] *(secondary)* T. Lockman (Cadence), *Make Acute Angles a Sharp Problem of the Past*, Semiconductor Engineering. https://semiengineering.com/make-acute-angles-a-sharp-problem-of-the-past
- [ADI-EMI-4] J. Niemann (ADI), *Passing EMI Compliance Testing the First Time, Part 4: Power Routing and Stack-Up Planning*. https://www.analog.com/en/resources/technical-articles/passing-emi-compliance-testing-first-time-part-4.html
- [JLC-STACK] JLCPCB, *PCB Stackup* FAQ (JLC04161H-7628 core thickness). https://jlcpcb.com/quote/pcbOrderFaq/PCB%20Stackup
- [SPRAAR7J] TI, *High-Speed Interface Layout Guidelines*, SPRAAR7J (Feb 2023), §2.4 reference planes and Table 3-1 stack-ups: ti.com/lit/pdf/SPRAAR7.
- [SN75LVCP600S] TI, SN75LVCP600S datasheet, §11.1 Layout Guidelines (4-layer stack-up).
- KiCad 10 teardrop format: the per-pad and per-via `teardrops` block and the `(attr (teardrop (type padvia)))` zones, as KiCad 10.0 writes them. Read from a real motor-driver board, 2026-11-20. `check`'s copper gates were run on a real motor-driver board and a real robot-controller board. `apply`'s teardrop edit was not yet reopened in KiCad.
- [KICAD-SRC] KiCad 10.0 source, read 2026-12-13: the router creates each via with default teardrop parameters, `m_Enabled( false )` (`pcbnew/router/pns_kicad_iface.cpp`, `pcbnew/teardrop/teardrop_parameters.h`). The `td_onvia`, `td_onpthpad` and `td_onsmdpad` targets are read only by `dialog_global_edit_teardrops.cpp`. *Fill All Zones* regenerates every teardrop (`zone_filler_tool.cpp`). gitlab.com/kicad/code/kicad, branch 10.0. Clean-up: `pcbnew/tracks_cleaner.cpp`; dangling ends: `TestTrackEndpointDangling` in `pcbnew/connectivity/connectivity_data.cpp`; items connect when their shapes collide (`CN_VISITOR`, `connectivity_algo.cpp`). `kicad-cli pcb` has `drc`, `export`, `import`, `render` and `upgrade` (10.0.8).
- Measurements in §2.2 and §4: KiCad 10.0.6 `kicad-cli pcb drc` on a real power-supply board, copies of it, and synthetic test boards, 2026-11-04.
