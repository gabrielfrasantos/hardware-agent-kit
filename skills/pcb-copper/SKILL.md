---
name: pcb-copper
description: Give each net of a KiCad 10 board a class from one standard set (PWR_4A, GND, DIFF_90, RF_50, ...), size width from current and clearance from voltage (IPC-2221), and gate unclassed or undersized copper. Use when you set or check net classes.
---

# PCB copper: net classes (KiCad 10+)

Use this skill to set net classes before routing and to check the copper against them. It sits between the schematic and `pcb-design-rules`: the fab profile sets what the fab can build, this skill sets what each net needs.

The script is `scripts/netclasses.py`. It shares the board parser and class resolver of `pcb-design-rules` (`../pcb-design-rules/scripts`). Sync the `core` bundle, not this folder alone. KiCad 10 or later only.

## 1. The class set

The class name tells what sizes the net. Put the name on a **net-class directive label** in the schematic. KiCad resolves each label to its net and writes the assignment into the project (`netclass_assignments` in the `.kicad_pro`). No netlisting is necessary.

| Class | For | Track width | Clearance |
|---|---|---|---|
| `PWR_<I>A` | power nets carrying I amps (`PWR_4A`, `PWR_0p5A`, `PWR_2.5A`) | the IPC-2221 chart fit for I at ΔT 10 °C on each layer's copper (§2); at or above the width of 3 A on 1 oz outer copper, the net must be a pour (project rule) | fab design value |
| `GND`, `GND_<I>A` | ground; with a current, sized like `PWR` | signal value, or as `PWR` | fab design value |
| `SIGNAL`, `ANALOG`, `SENSE`, `CLK` | everything else, by role | fab design value | fab design value |
| `DIFF_90`, `DIFF_100`, `RF_50` | impedance-controlled | from the fab's impedance calculator for your stack-up (JLCPCB: jlcpcb.com/impedance); set it in *Board Setup → Net Classes* | fab design value |
| any of the above `+ _<V>V` | nets at V volts DC or peak (`PWR_2A_48V`, `SIGNAL_100V`) | as above | IPC-2221C Table 6-1: the larger of external uncoated conductors (B2) and uncoated component terminations (A7), at least the fab design value (§2) |

- **Every net gets a class** (a project rule, not a standard's). Default is an error, not a fallback: nobody examined a net in Default. Label buses and signal groups, or add a deliberate pattern in *Board Setup → Net Classes* (e.g. `/MCU/*` → `SIGNAL`).
- Fab design values come from the board's `pcb-design-rules` profile (`pcb_rules.py apply` records it; default JLCPCB): track 0.15 mm, clearance 0.15 mm, via 0.3/0.6 mm.
- The script refuses a class above 500 V. Clearance and creepage then come from the safety standard (IEC 62368-1 / IEC 60664-1), see `power-pcb-layout` §3.8.
- `SENSE` is for Kelvin sense lines. Route them as a pair from the inner edges of the shunt pads (`power-pcb-layout` §3.6).
- The script reports other class names and leaves them alone. Rename them, or accept them with `--allow NAME`.

## 2. Sizing

- **Width:** the fit to the historical IPC-2221 (IPC-D-275) external chart, $I = 0.048 \cdot \Delta T^{0.44} \cdot A^{0.725}$, A in mil² (`power-pcb-layout` §3.5).
  - It uses **each layer's own copper thickness** from the stack-up: thinnest outer, thinnest inner; 35 µm / 17.5 µm when the board has none.
  - IPC-2152 replaced those charts; IPC-2221B and C no longer contain them [IPC-2221C][IPC-2152].
  - The same fit serves inner layers. IPC-2152 has one chart for internal and external conductors. Its tests found them close in temperature rise (internal ones cooler) [PCDF-2152].
  - The old internal chart (k = 0.024, half the current) had no tests of internal conductors [PCDF-2152].
  - Inner widths are still wider, because inner copper is usually thinner (JLCPCB: 15.2 µm finished).
- **ΔT = 10 °C** by default (D21). `--dt` changes it for the whole board.
- **Pours:** a class whose outer width reaches that of 3 A on 1 oz (1.37 mm at 10 °C) must be a pour. This is a project decision (D21), not a standard's threshold.
- **Vias:** a 0.3 mm via with JLCPCB's 18 µm average plating carries about 1.4 A at ΔT 10 °C. *(Derived from the same fit: wall area π·d·t.)*
  - Budget 1 A per via for margin: at least I/1 A vias at each layer change (`power-pcb-layout` §3.5).
  - `size` prints the count. IPC-2152 Appendix A gives more data on vias.
- IPC-2152 itself gives only charts; this skill uses the fit because it is computable and citable. No comparison of the fit with IPC-2152's chart at these currents has been made. Verify critical power nets against IPC-2152 or a thermal simulation.
- **Clearance by voltage** (`_<V>V`): the larger of IPC-2221C Table 6-1 columns B2 and A7.
  - B2: external conductors, uncoated, up to 3050 m.
  - A7: external component leads and terminations, uncoated (A6 in rev B).
  - A net-class clearance applies to the net's pads too. A7 is the larger one up to 30 V.
  - The values come from a secondary transcription of rev C [IPC-2221C-T]. Check them against the purchased standard before you use them for a product:

  | V (DC or peak) | 0–15 | 16–30 | 31–100 | 101–150 | 151–300 | 301–500 |
  |---|---|---|---|---|---|---|
  | clearance, mm | 0.13 | 0.25 | 0.64 | 0.80 | 1.25 | 2.5 |

  Above 3050 m altitude, B3 and A8 apply (larger). These are functional clearances. Creepage and safety isolation come from IEC 62368-1 / IEC 60664-1 (`power-pcb-layout` §3.8).

| Current | Outer, 35 µm | Inner, 15.2 µm | Pour |
|---|---|---|---|
| 0.5 A | 0.15 (fab design value; 0.12 computed) | 0.27 | |
| 1 A | 0.30 | 0.69 | |
| 2 A | 0.78 | 1.80 | |
| 3 A | 1.37 | 3.15 | yes |
| 5 A | 2.77 | 6.37 | yes |

*(derived, ΔT 10 °C)*

## 3. Workflow

1. **Schematic:** put a net-class directive label on each power and ground net with its `PWR_<I>A` / `GND` class. Also label impedance nets and signal groups. The current is the designed continuous worst case (fuse, current limit or the load's maximum), not the typical current.
2. **KiCad:** *Tools → Update PCB from Schematic*. KiCad writes the assignments into the project.
   - **Without KiCad's window** (CI, a headless agent), `netclasses.py assign hardware/board/board.kicad_pro` does the same from the schematic files.
   - Each directive resolves to the label or power symbol it sits on or reaches along wires. `schematic-capture`'s class table wires each net's label to its flag.
   - Global labels and power symbols resolve by name. Local labels resolve with their sheet path, as KiCad names them.
   - The script reports a directive that reaches no label and leaves it to KiCad.
   - On the example board, it assigns all 72 named nets with KiCad's exact net names (checked against `kicad-cli sch export netlist`, KiCad 10.0.8, 2026-11-22).
3. **You:**
   ```bash
   python3 scripts/netclasses.py apply hardware/board/board.kicad_pro
   ```
   It adds or updates each standard class in use (width, clearance, vias). It prints the table, with pours and impedance classes flagged. Run it again after you add a label or change the stack-up. Then set the impedance classes' width and gap from the fab's calculator.
4. **Route** (`pcb-design-rules` §1, `power-pcb-layout`). Route each net at its class width. On inner layers, use the inner width from the table. Make each power net marked "POUR required" a zone.
5. **Check** before review, together with `pcb_rules.py check`:
   ```bash
   python3 scripts/netclasses.py check hardware/board/board.kicad_pcb --report netclasses.md
   ```

The `zone_necks` gate of `pcb_rules.py check` measures pours against these class widths. The two agree after `apply` runs.

## 4. Gates (`check`)

| Gate | Kind | Meaning |
|---|---|---|
| `nets_in_default` | hard | nets with two or more pads left in the Default class |
| `unknown_classes` | hard | classes in use that are not in the set (accept with `--allow`) |
| `class_values_stale` | hard | a standard class whose width, clearance or vias differ from what `apply` writes, or that is not defined. An impedance class keeps the width and gap you set from the calculator; only a clearance below the fab design value is stale |
| `tracks_below_class_width` | hard | a track narrower than its class on its layer (inner width on inner layers). A track that necks into a pad narrower than the class is allowed if it is at least as wide as the pad; the report counts them |
| `required_pours_missing` | hard | a net whose class must be a pour has no copper zone |
| `impedance_unset` | soft | a `DIFF_*` / `RF_50` class still at the Default width |

Exit status 1 when a hard gate fails. `--gate NAME=LIMIT` overrides a limit. Write the reason in the PR.

## 5. Pitfalls

- KiCad gives a composite class to a net that matches several patterns. The script takes the assignment, else the first matching pattern. Keep one class per net.
- KiCad's router starts with the class width on **every** layer. On inner layers, widen power tracks to the inner width yourself, or pour them. `check` finds the narrow ones.
- KiCad's DRC does not enforce a net class's track width as a minimum; `check` does.
- A new copper weight in the stack-up changes every power width. Run `apply` and `check` again.
- **Fault current.** Continuous sizing does not cover a short. A track carries the fault current until the fuse or current limit opens. IPC-2221C adds a surge-current clause (§6.2.1, not read here). Make sure the protection opens before the narrowest track of the path fuses. Keep the protection near the source.
- **Creepage.** KiCad's creepage check operates only with a creepage rule, and no script writes one. For mains or isolation, write creepage rules from the safety standard (`power-pcb-layout` §3.8).

## 6. Checklist

- [ ] Every power and ground net labelled with its class and current; impedance and signal groups labelled.
- [ ] `apply` run after *Update PCB from Schematic*. Impedance classes set from the fab's calculator; impedance control ordered (JLCPCB: an option, ±10 %).
- [ ] Power nets marked "POUR required" are zones; via count per layer change ≥ I/1 A.
- [ ] `check` exits 0.

## 7. References

- [PCDF-2152] M. Jouppi, *The New IPC-2152*, Printed Circuit Design & Fab (2009): internal and external conductors reach close to the same temperature rise; IPC-2221's internal chart was not based on tests. pcdandf.com/pcdesign/index.php/2009-archive-articles/5305-the-new-ipc-2152.
- [IPC-2221C] IPC-2221C, *Generic Standard on Printed Board Design* (Dec 2023, supersedes 2221B): §6.2 current (refers to IPC-2152), §6.2.1 surge current, §6.3 Table 6-1. Contents: https://www.electronics.org/TOC/IPC-2221C-TOC.pdf
- [IPC-2221C-T] *(secondary)* pcb-toolkit, `spacing.rs`: a transcription of IPC-2221C Table 6-1. https://docs.rs/crate/pcb-toolkit/latest/source/src/spacing.rs
- [IPC-2152] IPC-2152, *Standard for Determining Current-Carrying Capacity in Printed Board Design* (2009): Fig. 5-1, one chart for internal and external conductors; Appendix A, vias. Contents: https://www.electronics.org/TOC/IPC-2152.pdf
- JLCPCB, *PCB Manufacturing Capabilities*: 18 µm average hole plating. https://jlcpcb.com/capabilities/PCB-capabilities
- KiCad 10: net-class directive labels resolve to `netclass_assignments` in the `.kicad_pro` (read from a KiCad 10 motor-driver project, 2026-11-20).
- D9 and D21 in the kit's `docs/design.md`.
