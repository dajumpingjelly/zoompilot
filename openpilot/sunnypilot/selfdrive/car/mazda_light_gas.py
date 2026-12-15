"""A light foot on the gas while Mazda cruise is engaged.

carState.gasPressed is already the press. On this platform it is ENGINE_DATA
PEDAL_GAS above GAS_PRESSED_ON (32 raw), held down to 16. That press is an
override, not a cancel: cruise stays on, and the PCM uses the larger of the
pedal and the cruise command and drops its brake request while the pedal is
the larger one. A foot resting on the pedal reads about 4-20 and is not a
press. A light press that moves the car reads about 52-84. Those numbers are
from logged CX-5 routes in opendbc car/mazda/values.py, not from this car.

The DBC labels PEDAL_GAS as "%" with a max of 255. The signal is 12 bits and
the code treats it as a raw count from 0 to 4095. card reads it from its own
Mazda CAN parser (PedalCount), which already parses ENGINE_DATA, and logs it as
carStateSP.zoompilot.pedalGas. Nothing in opendbc changes for this. Full throttle is about 3600-4000
of that count (see LIGHT_GAS_MAX).

A press at or under LIGHT_GAS_MAX (1000 raw, 25 % of the pedal) is the one this
watches for. Above that, the driver is asking for real acceleration and this stays
quiet. The alert itself is OnroadEventZP.lightGas, which waits HOLD_S before it
draws and then chimes on repeat (AudibleAlert.promptRepeat) for as long as the
press lasts. gasPressedOverride stays the silent override.
"""

GAS_PRESSED_ON = 32
# 25 % of full throttle. PEDAL_GAS is a 10-bit value at 0.1 % per bit in the top 10 of the
# 12 bits the DBC reads (commaai/opendbc PR 4183: 100 % is raw 1000 there, 4000 in this 12-bit count),
# and 137 public MAZDA_CX5_2022 segments topped out at 3588 raw during hard acceleration.
# 25 % of 4000 is exactly 1000 (about 28 % of that logged 3588 peak, so a hard pull never alerts).
LIGHT_GAS_MAX = 1000
HOLD_S = 1.0


def light_press(gas_pressed: bool, pedal: int) -> bool:
  """True when cruise should treat this as a light, not a deliberate, press."""
  try:
    raw = int(pedal)
  except (TypeError, ValueError):
    return False
  # gasPressed is the gate: it turns on above 32 and stays on down to 16, so a press that eases
  # into the 17-32 band is still a press. Raw alone is not enough: a resting foot reads 4-20.
  return bool(gas_pressed) and 0 < raw <= LIGHT_GAS_MAX


class PedalCount:
  """The ENGINE_DATA PEDAL_GAS raw count from card's own Mazda pt parser. 0 on other brands."""

  def __init__(self, brand: str, CI):
    self.parser = None
    if brand == "mazda":
      from opendbc.car import Bus
      self.parser = getattr(CI, "can_parsers", {}).get(Bus.pt)

  def read(self) -> int:
    if self.parser is None:
      return 0
    try:
      return int(self.parser.vl["ENGINE_DATA"]["PEDAL_GAS"]) & 0xFFFF
    except (KeyError, TypeError, ValueError):
      return 0
