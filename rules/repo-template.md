## Domain *(repo)*

- Board: <title>.
- Firmware: <firmware>.
- Fab and assembler: <fab>, <layers> layers.

<Board rules an agent must know. Bullets only.>

## Build *(repo)*

```bash
HW=.claude/skills
B=hardware/<board>/<board>.kicad_pcb
python3 $HW/schematic-capture/scripts/schgen.py build scripts/schgen/config.py
python3 $HW/schematic-capture/scripts/schgen.py check scripts/schgen/config.py
python3 $HW/schematic-capture/scripts/library_check.py $B
python3 $HW/pcb-design-rules/scripts/pcb_rules.py apply hardware/<board>/<board>.kicad_pro --fab <fab> --netclasses
python3 $HW/pcb-copper/scripts/netclasses.py apply hardware/<board>/<board>.kicad_pro
python3 $HW/pcb-placement/scripts/sync.py $B
python3 $HW/pcb-placement/scripts/place.py gate $B
python3 $HW/pcb-placement/scripts/pins.py check $B --mcu <U?> --needs pin-data/pin-needs.txt
python3 $HW/pcb-placement/scripts/pins.py export $B --mcu <U?> --needs pin-data/pin-needs.txt --check   # without --check: write it
python3 $HW/pcb-design-rules/scripts/pcb_rules.py check $B --report pcb-quality.md
python3 $HW/pcb-copper/scripts/netclasses.py check $B
python3 $HW/production-test/scripts/testpoints.py check $B --fixture flying-probe   # the fixture HW-MFG-002 names
python3 $HW/hardware-project/scripts/revision.py check
python3 $HW/hardware-project/scripts/trace.py           # add --firmware <firmware checkout>
python3 $HW/hardware-project/scripts/export_bom.py && python3 $HW/hardware-project/scripts/jlc_stock.py bom/bom.csv --boards 5
python3 $HW/hardware-project/scripts/export_review.py   # add --voltage NET=V, --allow-unrouted before routing
python3 $HW/hardware-project/scripts/export_jlcpcb.py
```

## Exceptions *(repo)*

<Deviations from a shared rule, one line each, with the reason. Empty if none.>
