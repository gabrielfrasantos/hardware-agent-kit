---
name: power-pcb-layout
description: Lay out, route or review KiCad PCBs with power stages (switching converters, half-bridges, linear pass FETs, high-current copper, shunts, thermal, isolation), following the parts the user has placed.
---

# Power PCB layout (KiCad)

Place, route or review power boards: buck/boost converters, half-bridges, motor drives, linear pass elements, high-current paths, shunts, relays, isolated sections.
This skill gives the **workflow** (the user places the main parts; you follow), the **layout rules**, the **KiCad mechanics** and the **quality bar**.
The target is a board a senior layout engineer signs, not a board that only passes DRC.

## 1. Working agreement: the user places, you follow

1. **The user's placement is the anchor set.**
   - Read anchors from the board: locked footprints (`fp.IsLocked()`), or a list from the user. If neither exists, ask which parts are fixed before you change anything.
   - **Never move, rotate or flip an anchor.**
   - If the anchors prevent a rule, stop. Examples: a hot loop that can't close, a shunt facing the wrong way, a heatsink part away from the edge.
   - Report the conflict, the move that fixes it and why. Then wait.
2. **The board outline, mounting holes, connector positions and keepouts belong to the user.** Do not change them.
3. **Tell the user what to anchor.** When asked what to pre-place, list:
   - connectors and terminals;
   - parts on heatsinks or at the board edge;
   - power switches, inductors and transformers;
   - bulk and input/output capacitors;
   - shunts;
   - isolation parts (isolators, isolated DC/DCs, optocouplers, relays);
   - the MCU and anything mechanical (buttons, LEDs, displays).
   
   You place all other parts.
4. **Deliver in phases.** Show each phase as per-layer renders (§6.4), so the user can redirect early:
   1. support-part placement;
   2. power copper;
   3. critical routes;
   4. remaining routing;
   5. final fills and DRC.
5. **Before you start, ask for any of these that are unknown:**
   - current per power path (continuous and peak);
   - voltage between nets and between domains;
   - stackup and copper weights (outer/inner);
   - fab house and its tier;
   - assembly sides;
   - heatsink and mechanical constraints;
   - the switching frequency of each converter.

## 2. Intake: turn the netlist into a power map

Before you place anything, build this table in the work notes:

| Net / group | Kind | I cont / peak | V max | Rule |
|---|---|---|---|---|
| e.g. VIN→Q1.D | high current | 10 A / 15 A | 30 V | pour, 3 layers, ≥ N vias per transition |
| SW_BUCK | switch node | 3 A | 30 V | minimal copper, keep away from sense |
| R1 Kelvin taps | sense | µA | 30 V cm | differential pair from the inner pad edges |
| GND_ISO vs GND | isolation | — | 60 V | gap ≥ X mm on every layer |

Classify every net as one of: **high-current, switch node, hot-loop member, gate drive, sense/Kelvin, feedback, analog reference, digital, isolation boundary**.
Derive the net classes from this table, never the other way round.

## 3. Rules for power devices

### 3.1 Hot loops: the first thing to get right
Find each converter's **high-di/dt loop**. Make it the smallest physical loop on the board.
Put its HF capacitor (100 nF–1 µF, 0402/0603) **closest to the switch pins**, before the bulk caps.

| Topology | Hot loop |
|---|---|
| Buck | input cap → high-side switch → low-side switch/diode → input cap GND |
| Boost | output cap → diode/high-side → low-side switch → output cap GND |
| Half-bridge / motor phase | bus HF cap → HS FET → LS FET → (shunt) → cap GND |
| Flyback | primary: bulk cap → transformer → switch → (sense R) → cap; secondary: winding → diode → cap |

- On 4+ layers, put an unbroken GND plane **directly under** the loop (layer 2). The return then flows under the top-layer path: a "vertical loop" of minimal area.
- **Switch node:** use only the copper the current needs. It is an antenna. Keep sense, feedback and analog traces away from it on every layer. Never route them under it.
- Follow the regulator datasheet's **layout section exactly**: pin-out driven cap placement, exposed-pad via pattern, AGND/PGND tie. It overrides generic rules.

### 3.2 Gate drive
- Place the driver within a few mm of the FET.
- **Gate loop:** driver out → R_gate → gate → source → driver return. Keep it small. Route it as a pair with the return.
- Use the **Kelvin source** pin when the package has one.
- Put the gate resistor and the gate-source pull-down at the FET.
- Put bootstrap capacitors next to BOOT/SW. Put the bootstrap diode next to the VCC cap.

### 3.3 Feedback and compensation
- Place the FB divider and compensation network **at the IC pins**. Route only the high-impedance node short.
- Take the sense line from the regulation point (output cap or load), not from the inductor pad.
- Return the divider to quiet AGND.

### 3.4 Grounding
- Prefer **one solid ground plane**. Split AGND/PGND only when the datasheet tells you to. Tie them at the single point it names (usually the exposed pad).
- **Never cut a plane under a trace that carries return current.** Return current follows the path of least inductance, directly under the trace.
- Each isolated domain gets its own plane. Signals stay over their own domain's plane.

### 3.5 High-current copper
- Use **pours, not tracks**. Duplicate them on several layers. Stitch them with via arrays at every transition and along the length.
- Size them with IPC-2152, which replaced the IPC-2221 current charts [IPC-2152].
- For a formula, use the fit to the historical IPC-2221 external chart: $I = 0.048 \cdot \Delta T^{0.44} \cdot A^{0.725}$, A in mil².
  Apply it **on every layer** with the copper thickness of that layer.
  IPC-2152 has one chart for internal and external conductors. The old internal factor (k = 0.024) was not based on tests [PCDF-2152].
  1 oz = 35 µm = 1.378 mil. `pcb-copper` calculates the widths per net class.

  ```python
  def width_mm(I, dT=10, copper_um=35):
      area_mil2 = (I / (0.048 * dT ** 0.44)) ** (1 / 0.725)
      return area_mil2 / (copper_um / 25.4) * 0.0254
  # 10 A, 10 °C: 1 oz outer ≈ 7.2 mm; 0.5 oz inner (17.5 µm) ≈ 14.4 mm
  ```

- **Vias:** a 0.3 mm via with 18 µm plating (JLCPCB's average [JLC-CAP]) carries about 1.4 A at ΔT 10 °C. This uses the same fit *(derived: wall area π·d·t)*.
  Budget 1 A continuous per via for margin. Use at least I/1 A vias at each layer change. More vias decrease resistance and heat. IPC-2152 Appendix A covers vias.
- **Necks.** The narrowest point sets the rating. Check pad entries, spoke connections and gaps between pours. Connect power-device pads and exposed pads **solid**.
  Give small passives on a pour **thermal reliefs**. JLCPCB uses four 0.254 mm spokes for most connections, against tombstoning [JLC-SMT].
  Widen the spokes when the part carries current. On THT pins, spoke width × count must be ≥ the required width.
- **Specify inner copper weight** to the fab. Many fabs default to 0.5 oz inner.
- Where possible, give high-current connectors copper on all layers and multiple vias per pin.

### 3.6 Current sensing
- **Kelvin sense.** Take the sense traces from the **inner edges** of the shunt pads (or the sense pads of 4-terminal shunts).
  Route them as a tight differential pair to the amplifier. Put the filter at the amplifier. No load current may flow in them.
- Turn the shunt so current flows straight through it, with no bend at the pads. Keep the amplifier out of the shunt's heat.
- For high-ohm ranges, keep guard spacing around the high-impedance node. Keep leakage paths (flux, nearby high-voltage copper) away.

### 3.7 Linear pass elements and thermal
- Put heatsink-mounted parts at the board edge, tab toward the heatsink. Leave mounting-hardware clearance. A live tab needs an insulator or a clearance note.
- **Exposed pads:** use the datasheet via pattern. Otherwise use 0.3 mm vias at 1.0–1.2 mm pitch, connected solid to planes on every layer. Make the paste pattern (windowpane) suit the via treatment.
- SMD dissipation needs copper area on several layers. Estimate $R_{\theta JA}$ from the datasheet's copper-area curves. Never assume the 25 °C rating.
- Keep electrolytics, voltage references, precision dividers and crystals away from hot parts.

### 3.8 Isolation and clearance
- **Functional clearance**, IPC-2221C Table 6-1 (Dec 2023, supersedes rev B), in mm. Values come from a secondary transcription of rev C [IPC-2221C-T]. For a product, check the purchased standard:

  | V (DC/peak) | Internal (B1) | External, uncoated (B2) | External, solder mask (B4) | External, conformal coat (B5) | Component terminations, uncoated (A7) |
  |---|---|---|---|---|---|
  | 0–15 | 0.05 | 0.10 | 0.075 | 0.075 | 0.13 |
  | 16–30 | 0.05 | 0.10 | 0.075 | 0.075 | 0.25 |
  | 31–50 | 0.10 | 0.64 | 0.30 | 0.13 | 0.40 |
  | 51–100 | 0.10 | 0.64 | 0.30 | 0.13 | 0.50 |
  | 101–150 | 0.20 | 0.64 | 0.80 | 0.40 | 0.80 |
  | 151–300 | 0.20 | 1.25 | 0.80 | 0.40 | 0.80 |
  | 301–500 | 0.25 | 2.50 | 1.60 | 0.80 | 1.50 |

  B2 and A7 apply up to 3050 m; B3 and A8 above. Rev B named the uncoated-termination column A6 and the conformal-coat column A5.
  Pads are terminations. A net-class clearance covers pads and tracks, so it takes the larger of B2 and A7 (`pcb-copper` does).
- **Safety isolation** (mains, user-touchable) follows IEC 62368-1 / IEC 60664-1 creepage and clearance, plus the isolator's datasheet. It is a separate, larger requirement. Use slots to increase creepage.
- **Nothing crosses an isolation gap on any layer**, inner planes and pours included. Only the isolator, the isolated converter, optocouplers and an intended Y-cap may straddle it. Mark the gap on silkscreen.

### 3.9 Decoupling and support parts (what you place)
- Put each decoupling cap on the **same side** as its IC, next to the pin it serves. Give it its own via to the plane at the pad.
  Put the smallest value nearest the pin.
- **Put bulk capacitors at the stage they feed.** Put a bridge's electrolytic and ceramics at its high-side drains, not at the input connector.
  They supply the switching current locally. A far cap adds the trace inductance it must cancel.
- Put snubbers (RC across the switch node or FET) at the device. Put input filters at the connector, before the converter.
- Put pull-ups and pull-downs that set a safe state (gate holds, enables) near the device they hold.

## 4. Routing order

1. **Power copper:** zones with explicit priorities, stitching vias, the solid-vs-relief choice per net.
2. **Hot loops and switch nodes:** close any that placement did not close.
3. **Critical routes, by hand or by script:**
   - Kelvin pairs;
   - gate loops;
   - feedback;
   - crystal;
   - USB or other differential pairs;
   - reference and ADC lines.
4. **Fine-pitch fan-out:** short escapes in a regular pattern, with vias on a grid.
5. **All other nets.** Use an autorouter **only** for non-critical nets, and only with:
   - every pour and critical route locked;
   - keepouts on the pours (Freerouting treats pours as routable conduction areas and will cross them);
   - a clean-up pass afterwards (§5).
   
   For a professional-looking board, prefer to route these nets by script with layer-direction discipline.
   Alternatively, leave them to the user in KiCad's interactive router, and say so.
6. **Fills, GND stitching** (about every 5 mm along plane edges and around RF/switching areas), **then DRC**.

## 5. Quality bar: "it passes DRC" is not done

Check each item. Fix or report every miss:
- **Layer-direction discipline** (house style, `pcb-design-rules` §5). On 2-layer and outer layers, run mostly horizontal on one side and vertical on the other.
  Most tracks run horizontal or vertical. Use 45° only for corner miters and short escapes, never long diagonal runs.
  No acute angles (acid traps: the one manufacturing concern among these).
- **Directness.** Routed length / Manhattan distance ≤ 1.3 for most nets. Flag any net above 1.6.
- **Via economy.** At most 2 vias per signal connection, unless justified. No via in a pad without a reason. No via-in-pad without filled/capped vias.
- **Few segments.** No staircase or jagged segments. Merge collinear segments. Remove sub-0.5 mm jogs. No stubs or dangling ends.
- **Grouping.** Buses and pairs routed together with consistent spacing; parallel runs aligned.
- **Pour quality.** No slivers under 0.5 mm, no isolated islands, no starved thermals. Pour edges follow the parts, not a raster.
- **Silkscreen.** References readable, on the side and orientation of their part, not on pads, not hidden by default. Polarity and pin-1 marks visible. Connector labels and the isolation-gap outline present.

You can measure the metrics by script, per net: segment count, vias, length/Manhattan ratio, acute angles. Report the worst ten.

## 6. KiCad mechanics

### 6.1 Versions and APIs
- **SWIG `pcbnew` Python** (KiCad 7–10) is deprecated since KiCad 9. Its removal is planned for KiCad 11.
- The **IPC API** (`kicad-python`, KiCad 9+) talks to a running KiCad.
- Before you choose, check what is installed (`python3 -c "import pcbnew"`, `kicad-cli version`).
- **`kicad-cli`:**
  - `sch erc` and `pcb drc` exist from KiCad 8. On KiCad 7, run DRC through `pcbnew.WriteDRCReport`; there is no ERC.
  - `pcb export gerbers/drill/pos/svg/pdf` work from KiCad 7.
- Newer KiCad reads older files, but saving upgrades them. Keep the project's format unless the user asks.

### 6.2 Gotchas
- **Saving a board from SWIG Python (KiCad 7) rewrites the `.kicad_pro` and drops net-class patterns.** Re-write the net classes after each save.
  Run DRC in a **fresh process**, because KiCad caches the project in memory.
- **Refill zones before DRC and before plotting:** `kicad-cli pcb drc --refill-zones --save-board`. `pcbnew.ZONE_FILLER(board).Fill(board.Zones())` segfaulted on KiCad 10.0.8.
- **SWIG traps seen on KiCad 10.0.8 (2026-11-22):**
  - `ZONE.SetOutline(poly)` crashes on save unless `poly.thisown = False` first; the zone takes ownership.
  - `board.Remove(footprint)` segfaults on save; use `board.Delete(footprint)`.
  - The stack-up isn't exposed to Python. Write the `(stackup …)` block into the saved file as text.
  - Footprint fields: `fp.SetField(name, value)`; `GetFieldByName` isn't there.
- Never delete items while iterating connectivity. Collect them first, dedupe by `m_Uuid.AsString()`, then call `board.Delete()`.
- Some vendor footprints set pads to "no zone connection" (e.g., SO-8FL drain pads). Pours then skip them silently. Check `pad.GetZoneConnection()` and set INHERITED.
- Before routing, check footprint drills, annular rings and pad-to-pad gaps against the fab.
  Example: thermal vias drawn at 0.25 mm drill on a 0.3 mm process. Two found in KiCad 10's libraries (2026-11-22):
  - the TI NexFET VSON-8 land leaves 0.14 mm between gate and source, under JLCPCB's 0.15 mm design clearance.
    TI's own land pattern in the MOSFET's datasheet doesn't;
  - the TI SWRA117D antenna's via pad has a 0.10 mm annular ring, under JLCPCB's 0.15 mm.
  Copy the footprint into the project library and fix it there. Do not relax the rules.
- Zone priority (`SetAssignedPriority`) decides which pour wins where they overlap. Set it explicitly.

### 6.3 Reading the user's placement
```python
import pcbnew
b = pcbnew.LoadBoard(path)
anchors = {f.GetReference(): (pcbnew.ToMM(f.GetPosition().x), pcbnew.ToMM(f.GetPosition().y),
                              f.GetOrientationDegrees(), f.IsFlipped())
           for f in b.GetFootprints() if f.IsLocked()}
```
Lock every footprint you place yourself only after the user approves that phase.

### 6.4 Look at the result
After each phase, render **every copper layer separately** plus a composite of each side. View every render:
- `kicad-cli pcb export svg -l <layer>,Edge.Cuts --exclude-drawing-sheet --page-size-mode 2`;
- rasterize with cairosvg or PyMuPDF.

Zoom crops on the hot loops, the shunts and the fine-pitch parts. Most layout defects are clear in a picture and invisible in a DRC report.

## 7. Done checklist

- [ ] Anchors untouched; every conflict reported to the user with a proposed move.
- [ ] Power map table complete; net classes derived from it.
- [ ] Hot loops minimal, with the HF cap closest; switch-node copper minimal; GND plane unbroken under the loops.
- [ ] Gate loops short, with gate R and pull-down at the FET; bootstrap parts at the pins.
- [ ] FB divider and compensation at the IC; sense taken at the regulation point.
- [ ] High-current pours sized (IPC-2152, or the chart fit per layer) on each layer's copper; via count per transition ≥ I/1 A.
- [ ] No necks; inner copper weight stated; small passives on pours with thermal reliefs.
- [ ] Kelvin taps from the inner pad edges, routed as pairs; amplifier filter at the amplifier.
- [ ] Exposed-pad via arrays per datasheet; hot parts at the edge or heatsink; sensitive parts away from heat.
- [ ] Isolation gaps ≥ the requirement on every layer; nothing crosses; gap marked on silk.
- [ ] Quality bar (§5) met; metrics report attached.
- [ ] Zones refilled; DRC clean with schematic parity (KiCad 8+); ERC clean.
- [ ] Per-layer renders delivered to the user.

## 8. References

- [IPC-2152] IPC-2152, *Standard for Determining Current-Carrying Capacity in Printed Board Design* (2009): replaces the IPC-2221 current charts; Fig. 5-1 internal and external conductors; App. A vias. Contents: https://www.electronics.org/TOC/IPC-2152.pdf
- [PCDF-2152] M. Jouppi, *The New IPC-2152*, Printed Circuit Design & Fab (2009). https://pcdandf.com/pcdesign/index.php/2009-archive-articles/5305-the-new-ipc-2152
- IPC-2221C, *Generic Standard on Printed Board Design* (Dec 2023): §6.3 Table 6-1. Contents: https://www.electronics.org/TOC/IPC-2221C-TOC.pdf
- [IPC-2221C-T] *(secondary)* pcb-toolkit `spacing.rs`, transcription of IPC-2221C Table 6-1. https://docs.rs/crate/pcb-toolkit/latest/source/src/spacing.rs
- [JLC-CAP] JLCPCB, *PCB Manufacturing Capabilities* (18 µm average hole plating). https://jlcpcb.com/capabilities/PCB-capabilities
- [JLC-SMT] JLCPCB, *Top 10 PCB Design Tips for High-Quality SMT Soldering* (thermal reliefs, orientation, edge keep-outs). https://jlcpcb.com/blog/pcb-design-tips-to-improve-smt-soldering-quality
- TI SLYT614, *Five steps to a great PCB layout for a step-down converter*.
- TI SNVA021, *AN-1149 Layout Guidelines for Switching Power Supplies*.
- Analog Devices AN-136, *PCB Layout Considerations for Non-Isolated Switching Power Supplies*.
- TI SLUP169, *Design and Application Guide for High Speed MOSFET Gate Drive Circuits* (gate-loop layout).
- The datasheet layout section of every regulator, driver and current-sense amplifier on the board. It takes precedence over this skill.
- KiCad Python API status: dev-docs.kicad.org/en/apis-and-binding/pcbnew/ (SWIG deprecated in 9.0, removal planned for 11.0).
