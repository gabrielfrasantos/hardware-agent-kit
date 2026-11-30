# Production test: stepper-ble

The end-of-line test of each assembled board (`production-test` §3). Bring-up (`docs/bringup.md`) proves the design;
this proves each board. Replace each ASSUMPTION.

## Fixture

| Item | Value |
|---|---|
| Fixture type (`HW-MFG-002`) | ASSUMPTION: `programming` for the prototypes (placed, not routed: D-027); no decision yet. `testpoints.py` fails today: no supply test points, and RF_IN pads under 10 mil for `flying-probe` |
| Test house | ASSUMPTION |
| Test-point check | `testpoints.py check hardware/stepper-ble/stepper-ble.kicad_pcb --fixture <type>` |
| Programming access | Tag-Connect TC2030 land J701 (SWDIO, SWCLK, SWO, NRST, +3V3, GND), top side (HW-DBG-001) |

## Steps

In order. A failed step stops the board. Each limit names its source (requirement, datasheet or `docs/bringup.md`).

| # | Step | Closes | Limit | Instrument |
|---|---|---|---|---|
| P1 | Supply current at power-up, current-limited | | ASSUMPTION | supply |
| P2 | Each rail on its test point | | each rail within its tolerance | DMM |
| P3 | Program the release image; verify (read-back or checksum) | | verify passes | programmer |
| P4 | Read the hardware ID; compare with `hardware_id` in `pin-data/board.json` | | not applicable: the board has no ID circuit (`hardware_id: null`) | test image |
| P5 | Functional test of each interface | | per requirement | fixture |
| P6 | Measure and write the calibration constants | | ASSUMPTION | fixture |
| P7 | Write the serial number | | unique | test station |
| P8 | Lock (read-out protection), if the product needs it | | lock confirmed | programmer |

## Data written into each board

| Item | Region (reference manual) | Format | Integrity |
|---|---|---|---|
| Serial number | ASSUMPTION | ASSUMPTION | CRC |
| Calibration constants | ASSUMPTION: not erased by a firmware update | version + values | CRC |

## Records

One record per board: serial number, board revision (`REV`), firmware version, each step's result and measured
value, date, station. ASSUMPTION: where the records are kept.

## Lock and re-test

ASSUMPTION: how a locked board is re-tested or re-programmed (unlock procedure or refurbish path).
