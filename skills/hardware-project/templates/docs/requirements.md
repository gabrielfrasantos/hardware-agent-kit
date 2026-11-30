# Hardware requirements

Every requirement traces to a firmware requirement (`REQ-*` in {{FIRMWARE}}), a firmware design fact (file:line in
that repo), a skill section, or a decision in `docs/decisions.md`. `trace.py` checks the table.

Verification methods:
- **R**: design review against the schematic or layout;
- **S**: simulation in `simulation/` (S0, S1, ... in `docs/plan.md`);
- **B**: bring-up test in `docs/bringup.md`;
- **T**: a test on the assembled board beyond bring-up.

## Power

| ID | Requirement | Source | Verify |
|---|---|---|---|
| HW-PWR-001 | ASSUMPTION: input range and the abnormal voltage it must survive. | D-001 | R, S1 |

## Interfaces

| ID | Requirement | Source | Verify |
|---|---|---|---|

## Mechanics

| ID | Requirement | Source | Verify |
|---|---|---|---|
| HW-MEC-001 | ASSUMPTION: board outline, mounting holes, and the enclosure envelope (height allowed above and below the board, keep-outs). The release's STEP model is checked against it. | D-xxx | R |
| HW-MEC-002 | ASSUMPTION: position and orientation of each connector, switch, LED and antenna that meets the enclosure, from the enclosure drawing. | D-xxx | R |

## Environment

| ID | Requirement | Source | Verify |
|---|---|---|---|
| HW-ENV-001 | ASSUMPTION: operating and storage ambient temperature range. Every part is rated for it, derated where its datasheet says. | D-xxx | R, T |
| HW-ENV-002 | ASSUMPTION: humidity (non-condensing or condensing), and whether the board needs conformal coating (then: which areas stay uncoated). | D-xxx | R |

## Manufacturing

| ID | Requirement | Source | Verify |
|---|---|---|---|
| HW-MFG-001 | ASSUMPTION: fab and assembler, layer count and stack-up, and the IPC acceptance class the board is designed and ordered to (Class 2 unless the product needs 3). | D-xxx | R |
| HW-MFG-002 | ASSUMPTION: test access: the fixture type (`bed-of-nails`, `flying-probe` or `programming`, `production-test`), the test house, and the EMC and safety standards the product must meet. | D-xxx | R, T |

## Open items

- ASSUMPTION rows above are placeholders: replace them from the firmware's requirements at Phase 0.
