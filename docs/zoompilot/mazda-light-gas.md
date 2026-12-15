# Light gas alert

## How it works, in plain English

With cruise on, resting your foot on the gas tells the car you are overriding cruise, so cruise
stops braking for you, even when you are only pressing a little. If you hold a press of up to a
quarter of the pedal for about 1 second, the driving screen says **Foot on gas / car won't brake**
and the car chimes over and over. The moment you let off, the chime stops and the message clears.
A harder press (more than a quarter of the pedal), the kind you use to speed up on purpose, does
not alert.

The switch is **Settings > driving > light gas alert**, on by default. It only shows on a Mazda.

## Pieces

| Piece | File |
|---|---|
| The rule (what counts as light) and the pedal read | openpilot/sunnypilot/selfdrive/car/mazda_light_gas.py |
| Raising the event | openpilot/sunnypilot/selfdrive/car/car_specific.py (block marked "light gas") |
| The alert text and repeating chime | openpilot/sunnypilot/selfdrive/selfdrived/events_zp.py (EventNameZP.lightGas) |
| The pedal count on carStateSP | openpilot/sunnypilot/selfdrive/car/card_ext.py (lines marked "light gas") |
| Settings > driving switch | openpilot/selfdrive/ui/sunnypilot/mici/layouts/driving.py |
| Tests | tests/test_mazda_light_gas.py |

Param: MazdaLightGas. Schema: OnroadEventZP.lightGas, CarStateZP.pedalGas (custom.capnp).

## Details

- gasPressed is the gate (on above 32 raw, held down to 16). The count must also be 1-1000 raw
  (LIGHT_GAS_MAX = 1000): PEDAL_GAS is 12 bits where full throttle is about 4000 (opendbc PR 4183),
  so 1000 is exactly 25 %. The highest value in 137 logged CX-5 segments was 3588 (about 90 %), so
  a hard pull is far above the cutoff.
- card reads ENGINE_DATA PEDAL_GAS from its own Mazda CAN parser (PedalCount). No opendbc change.
- The alert waits creation_delay = 1.0 s, so a quick tap does not raise it.
- The sound is AudibleAlert.promptRepeat, the same looping warning.wav that other openpilot alerts
  use. soundd plays a looping sound while selfdriveState carries it. The event is re-raised every
  frame while the press lasts and holds only 0.1 s past its last frame, so on release the alert
  clears and soundd stops the chime (it finishes the loop it is in at most, never starts another).
- Not tried on a car: the 1000 cutoff and the 1 s hold come from public logged CX-5 data and desk
  tests, not from this car. At 25 % you are really accelerating, so expect the alert on gentle
  deliberate presses too; turn the switch off if that is not what you want.
