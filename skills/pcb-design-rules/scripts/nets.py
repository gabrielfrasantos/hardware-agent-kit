"""Net names: ground, and the voltage a power net's name or net class states. Shared core (D13): design-review's
checks and pcb-placement's board description read voltages the same way."""
import re

GROUND = re.compile(r"^(GND|AGND|DGND|PGND|SGND|GNDA|GNDD|GNDPWR|GNDREF|VSS|VSSA|GND_\w+|\w+_GND|EARTH|0V)$", re.I)
VOLT_NAME = re.compile(r"(?<![0-9A-Z.])\+?(\d{1,3})V(\d{1,2})?(?![0-9A-Z])", re.I)
VOLT_DEC = re.compile(r"(?<![0-9A-Z.])\+?(\d{1,3}\.\d{1,3})V(?![0-9A-Z])", re.I)
CLASS_VOLT = re.compile(r"_(\d+(?:[.p]\d+)?)V$")


def base(net):
    return (net or "").rsplit("/", 1)[-1]


def is_ground(net):
    return bool(net) and bool(GROUND.match(base(net)))


def name_voltage(net):
    """Voltage implied by a power net's name: +3V3 -> 3.3, 5V -> 5, 12V_IN -> 12, +1.8V -> 1.8, VBUS -> 5."""
    b = base(net).upper()
    if is_ground(net):
        return 0.0
    if b in ("VBUS", "USB_VBUS"):
        return 5.0
    m = VOLT_DEC.search(b)
    if m:
        return float(m.group(1))
    m = VOLT_NAME.search(b)
    if m:
        return float(f"{m.group(1)}.{m.group(2)}") if m.group(2) else float(m.group(1))
    return None


def class_voltage(class_name):
    """The voltage a pcb-copper class name states (`PWR_2A_24V` -> 24, `_3p3V` -> 3.3), or None."""
    m = CLASS_VOLT.search(class_name or "")
    return float(m.group(1).replace("p", ".")) if m else None
