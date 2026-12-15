# Tires (CX-5 tire pressures on the comma 4)

## How it works, in plain English

The CX-5 does not broadcast each tire's pressure on the bus openpilot listens to. The instrument
cluster knows them, and answers when asked. So while the **tires** page in Settings is on screen
(and the car is on, and openpilot is not engaged), the comma asks the cluster for the four
pressures and the four tire temperatures, one at a time, about every 15 seconds. It shows them in
a 2x2 grid: front on top, rear below, left and right as you sit in the car. `--` means that tire's
sensor has not sent a sample yet (they wake up once the wheels turn).

Once each drive, before openpilot engages, the comma also takes one reading in the background for
**leak alerts**: if one tire keeps falling behind the other three over a day or a few days, the
home screen shows a note like `RL down 2.1 psi today` while you are parked. Nothing pops up while
driving.

**swap front to rear** decides which sensor is called front and which is rear. Turning it on moves
every number to the mirrored corner: front-left and rear-left trade places, and so do front-right
and rear-right. Pressures, temperatures, the saved last reading and the leak note all move
together, right away. Nothing is copied: each tire's value is on exactly one corner.

Tire values appear only on the Settings > tires page. Nothing is drawn on the driving screen.

## Pieces

| Piece | File |
|---|---|
| Request IDs, decoding, corner labels, the swap, card layout | openpilot/sunnypilot/selfdrive/car/mazda_tpms.py |
| The reader process (mazdatpmsd) | openpilot/sunnypilot/selfdrive/car/mazda_tpmsd.py |
| card forwarding the reads onto sendcan | openpilot/sunnypilot/selfdrive/car/mazda_tpms_send.py |
| Leak check | openpilot/sunnypilot/selfdrive/car/mazda_leak.py |
| Settings > tires page | openpilot/selfdrive/ui/sunnypilot/mici/layouts/tires.py |
| Panda allow-list for the reads | opendbc_repo: opendbc/safety/modes/mazda.h (dajumpingjelly/opendbc e442dc4c) |
| OBD-port multiplexer | openpilot/selfdrive/pandad/pandad.cc, panda.cc, panda.h |
| Tests | tests/test_mazda_tpms.py, test_mazda_tpms_swap.py, test_mazda_leak.py |

Params: MazdaTpms*, MazdaLeak*, MazdaTireHistory (params_keys.h, the block marked "Tire pressures").
Message: customReserved18 (custom.capnp CustomReserved18, cereal/services.py).

## The swap, and the bug it had

The cluster answers by sensor ID (DID 2A05-2A08), not by corner. Two published label sets exist:
measured on an ND2 MX-5 (2A05 FL, 2A07 FR, 2A06 RL, 2A08 RR, the default) and the CX-5 database
list (OBDb / Pelican: 2A06 FL, 2A08 FR, 2A05 RL, 2A07 RR). They are exact front/rear mirrors.

Before the fix, the reader decoded each read straight into corner names using whichever set was
chosen, and merged it by corner name with what it already had (a sleeping sensor answers 0, so a
partial read keeps earlier values). After flipping the switch, the next read put the front sensors
under the rear names while the old front names kept their old values: the front numbers showed up
twice. The saved reading and the leak history were also stored by corner name.

Now the reader keeps every value in one fixed label set (the MX-5 one, CANONICAL_MAP), and the
switch is applied only when a reading is shown or a leak note is named. The page also mirrors a
reading that was labelled before a flip, so the change shows immediately. History rows are marked
"canon"; rows saved before this fix are taken to be in the labels that were set at the time of the
upgrade. test_mazda_tpms_swap.py reproduces the old duplication (read, flip, partial read).

## Not confirmed on this car

Which label set matches a CX-5, and the temperature DIDs (2A0A-2A0D, count - 50 = C). Let a few
psi out of one tire and see which number moves. Sources are listed in mazda_tpms.py.
