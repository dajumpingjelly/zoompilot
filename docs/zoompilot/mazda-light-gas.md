# Light gas alert

## How it works, in plain English

With cruise on, resting your foot lightly on the gas tells the car you are overriding cruise, so
cruise stops braking for you, even though you are barely pressing. If a light press (up to about
10 % of the pedal) lasts about 1 second, the driving screen says **Foot on gas / car won't brake**
and chimes once. Letting off clears it. A harder press, the kind you use to speed up on purpose,
does not alert.

The switch is **Settings > driving > light gas alert**, on by default. It only shows on a Mazda.

## Pieces

| Piece | File |
|---|---|
| The rule (what counts as light) and the pedal read | openpilot/sunnypilot/selfdrive/car/mazda_light_gas.py |
| Raising the event | openpilot/sunnypilot/selfdrive/car/car_specific.py (block marked "light gas") |
| The alert text and chime | openpilot/sunnypilot/selfdrive/selfdrived/events_zp.py (EventNameZP.lightGas) |
| The pedal count on carStateSP | openpilot/sunnypilot/selfdrive/car/card_ext.py (lines marked "light gas") |
| Settings > driving switch | openpilot/selfdrive/ui/sunnypilot/mici/layouts/driving.py |
| Tests | tests/test_mazda_light_gas.py |

Param: MazdaLightGas. Schema: OnroadEventZP.lightGas, CarStateZP.pedalGas (custom.capnp).

## Details

- gasPressed is the gate (on above 32 raw, held down to 16). The count must also be 1-400 raw:
  PEDAL_GAS is 12 bits where full throttle is about 4000 (opendbc PR 4183), so 400 is about 10 %.
- card reads ENGINE_DATA PEDAL_GAS from its own Mazda CAN parser (PedalCount). No opendbc change.
- The alert waits creation_delay = 1.0 s, so a quick tap does not raise it.
- Not tried on a car: the 400 cutoff and the 1 s hold come from logged CX-5 routes, not this car.
