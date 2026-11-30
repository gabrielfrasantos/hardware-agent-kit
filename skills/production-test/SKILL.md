---
name: production-test
description: Plan and check the board's test access for production: test points per net for a bed-of-nails, flying-probe or programming-pads fixture, with pad size, spacing and clearance from the test house's published rules. Use when you place test points, before the layout gate, and before an order.
---

# Production test (KiCad 10+)

Use this skill to give the production test the access it needs. Choose the fixture type in `docs/requirements.md`
(`HW-MFG-002`, D42). Then place test points and check them with `scripts/testpoints.py`.

The rules below are one test house's published design rules [TC-ICT][TC-FP], not a standard. IPC-9252 is not
checked here. Where your test house publishes its own rules, they win: record the difference in `docs/decisions.md`.

## 1. Fixture types

| Fixture | When | Probe side | Access |
|---|---|---|---|
| `bed-of-nails` | Volume production: one fixture per board, fast test | One side, normally the bottom [TC-ICT] | A test point on every net |
| `flying-probe` | Prototypes and low volume: no fixture, slow test | Both sides, one side at a time [TC-FP §FP-1] | Test pads, SMD pads and vias |
| `programming` | Only programming and a supply check | Pogo pins or a cable | Debug land plus supply test points |

## 2. Test points

- A test point is the pad of a footprint whose reference starts with `TP`. Connect it to its net in the schematic:
  a pad without a net is not assigned a probe [TC-ICT, *Test Point Definition*].
- `scripts/testpoints.py check board.kicad_pcb --fixture <type>` checks the rules below. It exits 1 on an error.
- Nets with one pad are left out.

### 2.1 Bed of nails [TC-ICT]

- **Coverage** (*Accessibility*): one test point per signal net on the probe side.
  A power net needs 2 + (pads / 20), at most 8. A ground net needs 10 + (pads / 20).
- **Size** (*Test Point Size*): 0.035" (0.889 mm) preferred, 0.030" (0.762 mm) acceptable.
  Smaller needs a probe guide and costs repeatability.
- **Spacing** (*Test Point Spacing*): 0.100" centre to centre for 100 mil probes.
  0.070" (1.778 mm) with 0.035" pads is "a standard by many". 0.050" (1.27 mm) costs repeatability and fixture cost.
  `testpoints.py` gives an error below 0.050" and a warning below 0.070".
- **Clearance** (*Test Point to Feature Clearance*):
  - to the board edge 0.125" (3.175 mm);
  - to a part under 0.100" tall 0.040" (1.016 mm); to a taller part 0.065" (1.651 mm);
  - to a routing via 0.025"; to a tooling hole 0.125"; to silkscreen text 0.015".
  `testpoints.py` checks the edge and the 0.040" part clearance. The board has no part heights: check taller parts
  by review.
- Put the test points for clocks, programming, boundary scan and serial data on the probe side, not on the top
  [TC-ICT, *Spacing on the Top Side*].
- Two non-plated tooling holes in opposite corners, placed asymmetrically [TC-ICT, *Tooling Hole Requirement*].
- Spread the test points evenly: a cluster under a BGA can crack the board [TC-ICT, *Distribution*].

### 2.2 Flying probe [TC-FP]

- **Targets** (§FP-1): test pads, SMD pads and vias. Targets under 10 x 10 mil are not probed.
  Do not rely on fine-pitch IC pins.
- **Power and ground** (§FP-1): several targets on both sides. The tester probes one side at a time.
- **Size and spacing** (§FP-4, flying probe only): pad 10 mil (0.254 mm) minimum, 20 mil (0.5 mm) recommended.
  Spacing 16 mil (0.4 mm) minimum, 33 mil (0.84 mm) recommended.
- **Keep-out** (§FP-2): keep-out distance = 0.015" + 0.268 x part height, for a 16° probe. Check by review.
- **Via targets** (§FP-3): the pad is at least 20 mil larger than the drill. Up to 14 mil drill: a 20–25 mil pad.
- **Board clamps** (§FP-5): 0.120" (3.05 mm) free of parts and test points along the two longest edges.
  Else the test house quotes a carrier.
- **Fiducials** (§FP-5): at least two, in opposite corners.
- **Test time** (§FP-7): parts taller than 10 mm on the top side. Power and ground on large pads (> 45 mil) on the top.

### 2.3 Programming pads

- Each debug net (SWDIO, SWCLK, SWO, NRST; JTAG TMS, TCK, TDI, TDO, TRST) is on a test point or a debug land
  (Tag-Connect or a pogo footprint; `mcu-circuit-design` §5).
- Each supply and ground net has a test point, for the supply check before programming.

## 3. Programming, serial number, calibration

Write the plan in `docs/production-test.md` (the scaffold writes the template). It names the fixture, the steps,
the limits and what is written into each board.

- **Access:** the debug connector or land of `mcu-circuit-design` §5: the standard 10-pin 1.27 mm Cortex-M
  layout, or a Tag-Connect footprint with the same signals. Reset is on it. The fixture or cable reaches it on the
  probe side.
- **Image:** program a release build. Its version is in the test record. Verify each board after programming
  (read-back or checksum).
- **Hardware ID:** the end-of-line test reads the hardware ID through firmware and compares it with
  `hardware_id` in `pin-data/board.json` (`mcu-circuit-design` §11). A mismatch fails the board.
- **Serial number:** one per board, written at end of line. The test record links serial number, board revision,
  firmware version and test result *(house style)*.
- **Calibration constants:** measured on the fixture and written to memory that a firmware update does not erase:
  a reserved flash region, OTP or an external EEPROM. Take the region from the MCU's reference manual.
  Store a format version and a CRC with the constants. Firmware checks the CRC at start-up. On a bad CRC it uses
  safe defaults and reports the fault *(house style)*.
- **Lock last:** read-out protection or a debug lock, if the product needs it, is the last step. It can block a
  re-test and a re-program: write the unlock or the refurbish path in the plan.

## 4. Checklist

- [ ] Fixture type in `docs/requirements.md` (`HW-MFG-002`), and the test house named.
- [ ] `testpoints.py check --fixture <type>` passes.
- [ ] Clearances to tall parts, tooling holes and silkscreen checked by review.
- [ ] The test house's own rules, where it publishes them, compared and recorded.
- [ ] `docs/production-test.md`: access, image and verify, hardware-ID check, serial number, calibration storage and CRC, lock step.

## 5. References

- **[TC-ICT]** Test Coach Corporation, *DFT Guidelines: "DFT" for CAD Layout*, Rev 1.02 (bed-of-nails fixtures).
  Sections cited by title.
- **[TC-FP]** Test Coach Corporation, *Flying Probe Guidelines*, Rev C (2015-10-22), guidelines FP-1 to FP-8.
- docs/design.md D42 (support all three fixture types; the board chooses).
