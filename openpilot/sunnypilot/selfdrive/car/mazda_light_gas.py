"""A light foot on the gas while Mazda cruise is engaged.

carState.gasPressed is already the press. On this platform it is ENGINE_DATA
PEDAL_GAS above GAS_PRESSED_ON (32 raw), held down to 16. That press is an
override, not a cancel: cruise stays on, and the PCM uses the larger of the
pedal and the cruise command and drops its brake request while the pedal is
the larger one. A foot resting on the pedal reads about 4-20 and is not a
press. A light press that moves the car reads about 52-84. Those numbers are
from logged CX-5 routes in opendbc car/mazda/values.py, not from this car.

The DBC labels PEDAL_GAS as "%" with a max of 255. The signal is 12 bits and
the code treats it as a raw count from 0 to 4095. There is no confirmed
conversion from that count to pedal travel.

A press at or under LIGHT_GAS_MAX is the accidental one. Above that, the
driver is asking for acceleration and this stays quiet. The alert itself is
OnroadEventZP.lightGas, which waits HOLD_S before it draws. gasPressedOverride
stays the silent override.
"""

GAS_PRESSED_ON = 32
LIGHT_GAS_MAX = 120
HOLD_S = 2.5


def light_press(gas_pressed: bool, pedal: int) -> bool:
  """True when cruise should treat this as a light, not a deliberate, press."""
  try:
    raw = int(pedal)
  except (TypeError, ValueError):
    return False
  return bool(gas_pressed) and GAS_PRESSED_ON < raw <= LIGHT_GAS_MAX
