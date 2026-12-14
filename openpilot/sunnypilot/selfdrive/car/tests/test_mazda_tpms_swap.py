"""Tires: "swap front to rear" must mirror the corners, never copy one end onto the other."""
import unittest

from openpilot.sunnypilot.selfdrive.car.mazda_leak import alert_text, swap_alert_corner, worst
from openpilot.sunnypilot.selfdrive.car.mazda_tpms import (
  CANONICAL_MAP,
  CORNER_MAP_ND2,
  CORNER_MAP_PELICAN,
  FRONT_REAR,
  MISSING_PSI,
  TireState,
  in_map,
  reading_from_counts,
  swap_row,
)
from openpilot.sunnypilot.selfdrive.car.mazda_tpms_send import request_to_send

# one distinct count per sensor, so a value showing up twice is easy to see
COUNTS = {0x2A05: 200, 0x2A06: 210, 0x2A07: 220, 0x2A08: 230}
TEMPS = {0x2A0A: 70, 0x2A0B: 71, 0x2A0C: 72, 0x2A0D: 73}


def corners(p):
  return {"fl": p.fl, "fr": p.fr, "rl": p.rl, "rr": p.rr}


class TestSwapFrontRear(unittest.TestCase):
  def test_the_two_label_sets_are_mirrors(self):
    for corner, did in CORNER_MAP_ND2.items():
      self.assertEqual(CORNER_MAP_PELICAN[FRONT_REAR[corner]], did)

  def test_swap_moves_front_to_rear_and_rear_to_front(self):
    state = TireState()
    state.update(COUNTS, TEMPS)
    off, on = state.view(0), state.view(1)
    self.assertEqual((on.fl, on.fr, on.rl, on.rr), (off.rl, off.rr, off.fl, off.fr))
    self.assertEqual((on.fl_f, on.fr_f, on.rl_f, on.rr_f), (off.rl_f, off.rr_f, off.fl_f, off.fr_f))
    self.assertEqual(sorted(corners(on).values()), sorted(corners(off).values()))
    # the same answer as decoding the counts in the other label set directly
    self.assertEqual(corners(on), corners(reading_from_counts(COUNTS, TEMPS, 1)))

  def test_flip_then_partial_read_does_not_duplicate(self):
    # The reported bug: read with the switch off, flip it, and the next read hears only the front
    # sensors (the rear ones asleep, answering 0). The old daemon decoded that read in the new labels
    # and merged it by corner name, so the front values landed on the rear AND stayed on the front.
    state = TireState()
    state.update(COUNTS, TEMPS)
    before = corners(state.view(0))
    front_dids = {CORNER_MAP_ND2["fl"]: COUNTS[CORNER_MAP_ND2["fl"]], CORNER_MAP_ND2["fr"]: COUNTS[CORNER_MAP_ND2["fr"]]}
    partial = {did: (front_dids.get(did, 0)) for did in COUNTS}
    state.update(partial, {})
    shown = corners(state.view(1))
    values = [v for v in shown.values() if v != MISSING_PSI]
    self.assertEqual(len(values), len(set(values)), f"a value is on two corners: {shown}")
    self.assertEqual(shown, {"fl": before["rl"], "fr": before["rr"], "rl": before["fl"], "rr": before["fr"]})

  def test_flip_back_is_the_original(self):
    state = TireState()
    state.update(COUNTS, TEMPS)
    self.assertEqual(corners(in_map(in_map(state.view(0), 1), 1)), corners(state.view(0)))
    self.assertEqual(corners(state.view(CANONICAL_MAP)), corners(state.canonical))

  def test_saved_reading_and_history_rows_swap(self):
    row = {"fl": 30.0, "fr": 31.0, "rl": 32.0, "rr": 33.0, "flF": 70.0, "frF": 71.0, "rlF": 72.0, "rrF": 73.0,
           "unixMs": 5, "valid": True}
    out = swap_row(row)
    self.assertEqual((out["fl"], out["fr"], out["rl"], out["rr"]), (32.0, 33.0, 30.0, 31.0))
    self.assertEqual((out["flF"], out["frF"], out["rlF"], out["rrF"]), (72.0, 73.0, 70.0, 71.0))
    self.assertEqual((out["unixMs"], out["valid"]), (5, True))
    self.assertEqual(swap_row(out), row)

  def test_leak_note_follows_the_swap(self):
    day = 86400.0
    history = [{"t": 0.0, "fl": 35.0, "fr": 35.0, "rl": 35.0, "rr": 35.0},
               {"t": 0.5 * day, "fl": 32.0, "fr": 35.0, "rl": 35.0, "rr": 35.0}]
    off = worst(history, 0.5 * day)
    on = worst([swap_row(r) for r in history], 0.5 * day)
    self.assertEqual(off[0], "fl")
    self.assertEqual(on[0], "rl")
    text = alert_text(off[0], off[1], off[2], False)
    self.assertEqual(swap_alert_corner(text), alert_text(on[0], on[1], on[2], False))
    self.assertEqual(swap_alert_corner(swap_alert_corner(text)), text)


class TestForwarder(unittest.TestCase):
  def test_only_tire_reads_while_not_engaged(self):
    frame = bytes([1, 0x03, 0x22, 0x2A, 0x05, 0, 0, 0, 0])
    self.assertIsNotNone(request_to_send(frame, 0.1, False, False))
    self.assertIsNone(request_to_send(frame, 0.1, True, False))
    self.assertIsNone(request_to_send(frame, 0.1, False, True))
    self.assertIsNone(request_to_send(frame, 2.0, False, False))
    self.assertIsNone(request_to_send(bytes([1, 0x03, 0x22, 0xF1, 0x90, 0, 0, 0, 0]), 0.1, False, False))


if __name__ == "__main__":
  unittest.main()
