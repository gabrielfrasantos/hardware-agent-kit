# Bring-up: {{NAME}}

Do the steps in order. Do not start a step before the previous one passes. Each step names:
- the requirements it closes (`HW-*` with verify `B`): `trace.py` warns on a `B` requirement that no step closes;
- the instrument;
- the pass criterion, with its source (requirement, datasheet section or simulation);
- the result, with the date and the board serial number.

On a failure, stop. Record the failure in `docs/changes.md` (Errata) before the next board is powered.

Replace each ASSUMPTION with the board's values. Delete a step the board does not need, and say why in its row.

| # | Step | Closes | Instrument | Pass criterion | Result (date, serial) |
|---|---|---|---|---|---|
| B1 | Visual and resistance check before power: orientation of polarized parts, no bridges; each rail to ground | | microscope, ohmmeter | no short; each rail above ASSUMPTION Ω | |
| B2 | Input power, current-limited: nominal input, then maximum, then reversed (if the board has reverse protection) | | bench supply with current limit | input current below ASSUMPTION mA with no load; nothing warm | |
| B3 | Each rail in power-up order: voltage, ripple, start-up sequence | | multimeter, oscilloscope | each rail within its tolerance; sequence as designed (ASSUMPTION) | |
| B4 | Debug connect: probe the MCU, read its ID; reset works | | debug probe | the ID reads; reset restarts the core | |
| B5 | Clocks: main crystal and low-speed crystal start; trim if the radio needs it | | frequency counter | within the ppm budget (ASSUMPTION) after trim | |
| B6 | Firmware smoke test: the bring-up image toggles each GPIO and reads each ADC channel | | test image, multimeter | each pin and channel as in `pin-data/pinmap.txt` | |
| B7 | Each peripheral and interface: buses, USB, sensors, actuators at low load first | | logic analyser, load | each interface per its requirement | |
| B8 | Radio, if any: conducted or antenna match, then the radio test mode (DTM or equivalent) | | VNA, radio tester | match and output power per the requirement | |
| B9 | Full load and thermal: maximum current, longest duty, maximum ambient where possible | | thermocouple or thermal camera | each part below its rating with the margin of the requirement | |
| B10 | Protection and safe state: faults, brown-out, reset during load | | supply, oscilloscope | outputs reach the safe state the requirement defines | |
