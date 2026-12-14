import unittest

from openpilot.sunnypilot.selfdrive.car.mazda_tpms import (
  ALL_DIDS,
  CARD_H,
  CARD_PAD_X,
  CARD_PAD_Y,
  CARD_W,
  CORNER_MAP_ND2,
  CORNER_MAP_PELICAN,
  DIDS,
  MISSING_PSI,
  MISSING_TEMP_F,
  PSI_PER_KPA,
  TEMP_DIDS,
  PollBackoff,
  bus_from_safety_param,
  count_to_c,
  count_to_f,
  counts_to_kpa,
  counts_to_psi,
  format_age,
  format_bar,
  format_c,
  format_f,
  format_footer,
  format_psi,
  format_readout,
  grid_rows,
  layout_corner_card,
  merge_known,
  parse_count,
  plausible_count,
  plausible_temp_count,
  pressures_from_counts,
  read_request,
  reading_from_counts,
  safety_param_bits,
  temp_did_for_pressure,
)


class TestMazdaTpmsProtocol(unittest.TestCase):
  def test_request_is_the_safety_allowlist_shape(self):
    for did in ALL_DIDS:
      frame = read_request(did)
      self.assertEqual(frame, bytes([0x03, 0x22, 0x2A, did & 0xFF, 0, 0, 0, 0]))
      padded = read_request(did, pad=0xAA)
      self.assertEqual(padded[4:], b"\xaa\xaa\xaa\xaa")
      self.assertEqual(padded[1], 0x22)

  def test_refuses_other_dids_and_services(self):
    with self.assertRaises(ValueError):
      read_request(0x10)
    with self.assertRaises(ValueError):
      read_request(DIDS[0], pad=0xFF)

  def test_pelican_2025_examples(self):
    # Pelican: 0xB4 -> 2.4714 bar, 0xAC -> 2.36156 bar, 0xA8 -> 2.30664 bar.
    self.assertAlmostEqual(counts_to_kpa(0xB4) / 100.0, 2.4714, places=4)
    self.assertAlmostEqual(counts_to_kpa(0xAC) / 100.0, 2.36156, places=4)
    self.assertAlmostEqual(counts_to_kpa(0xA8) / 100.0, 2.30664, places=4)
    self.assertAlmostEqual(counts_to_psi(0xB4), 2.4714 * 100 * PSI_PER_KPA, places=3)
    self.assertAlmostEqual(counts_to_psi(0xB4), 35.845, places=2)

  def test_parse_single_frame_and_nrc(self):
    count, nrc = parse_count(bytes([0x04, 0x62, 0x2A, 0x05, 0xB4, 0, 0, 0]), 0x2A05)
    self.assertEqual((count, nrc), (0xB4, None))
    count, nrc = parse_count(bytes([0x03, 0x7F, 0x22, 0x7F, 0, 0, 0, 0]), 0x2A05)
    self.assertEqual((count, nrc), (None, 0x7F))
    # a first frame is not accepted: answering it would take a flow-control transmit
    self.assertEqual(parse_count(bytes([0x10, 0x04, 0x62, 0x2A, 0x05, 0xB4, 0, 0]), 0x2A05), (None, None))
    self.assertEqual(parse_count(bytes([0x04, 0x62, 0x2A, 0x06, 0xB4, 0, 0, 0]), 0x2A05), (None, None))

  def test_zero_count_is_not_a_pressure(self):
    self.assertFalse(plausible_count(0))
    self.assertTrue(plausible_count(0xB4))

  def test_corner_maps_disagree_and_cover_every_did(self):
    self.assertEqual(set(CORNER_MAP_ND2.values()), set(DIDS))
    self.assertEqual(set(CORNER_MAP_PELICAN.values()), set(DIDS))
    self.assertNotEqual(CORNER_MAP_ND2, CORNER_MAP_PELICAN)
    counts = {0x2A05: 0xB4, 0x2A06: 0xAC, 0x2A07: 0xA8, 0x2A08: 0xB0}
    nd2 = pressures_from_counts(counts, 0)
    pelican = pressures_from_counts(counts, 1)
    self.assertTrue(nd2.valid and pelican.valid)
    self.assertNotEqual(nd2.as_tuple(), pelican.as_tuple())
    self.assertAlmostEqual(nd2.fl, counts_to_psi(0xB4), places=3)
    self.assertAlmostEqual(pelican.fl, counts_to_psi(0xAC), places=3)

  def test_missing_corner_stays_missing(self):
    sample = pressures_from_counts({0x2A05: 0xB4}, 0)
    self.assertTrue(sample.valid)
    self.assertEqual(sample.fr, MISSING_PSI)
    self.assertEqual(format_psi(sample.fl), "35.8")
    self.assertEqual(format_psi(sample.fr), "--")
    self.assertEqual(format_bar(36.2), "2.50")
    self.assertEqual(format_bar(sample.fr), "--")
    self.assertEqual(format_c(68.0), "20")
    self.assertEqual(format_c(-1000.0), "--")
    self.assertEqual(format_age(None), "--")
    self.assertEqual(format_age(1000.0, now=1012.4), "12s ago")
    self.assertEqual(format_footer(1000.0, engaged=False, car_on=True, now=1012.4), "12s ago")
    self.assertEqual(format_footer(1000.0, engaged=True, car_on=True, now=1012.4), "engaged · 12s ago")
    self.assertEqual(format_footer(None, engaged=False, car_on=False), "car off")
    self.assertIn("FL 35.8", format_readout(sample.fl, MISSING_PSI, MISSING_PSI, MISSING_PSI, 1000.0, now=1012.4))

  def test_temperature_scale_and_pairing(self):
    # Pelican 2025 CX-5: 0x3D -> 11 °C. ND list: °F = 9/5 * (A - 50) + 32.
    self.assertEqual(count_to_c(0x3D), 11)
    self.assertAlmostEqual(count_to_f(0x3D), 51.8, places=1)
    self.assertEqual(format_f(count_to_f(0x3D)), "52")
    self.assertFalse(plausible_temp_count(0))
    self.assertTrue(plausible_temp_count(0x3D))
    self.assertEqual([temp_did_for_pressure(did) for did in DIDS], list(TEMP_DIDS))
    # Pelican's CX-5 labels: pressure 2A06 is FL, temperature 2A0B is FL.
    counts = {0x2A05: 0xB4, 0x2A06: 0xAC, 0x2A07: 0xA8, 0x2A08: 0xB0}
    temps = {0x2A0A: 0x3F, 0x2A0B: 0x3D, 0x2A0C: 0x3E, 0x2A0D: 0x3D}
    pelican = reading_from_counts(counts, temps, 1)
    self.assertTrue(pelican.pressure_complete and pelican.valid)
    self.assertAlmostEqual(pelican.fl_f, count_to_f(0x3D), places=2)
    self.assertEqual(format_f(pelican.fr_f), format_f(count_to_f(0x3D)))
    missing = reading_from_counts(counts, {}, 0)
    self.assertEqual(missing.fl_f, MISSING_TEMP_F)
    self.assertEqual(format_f(missing.fl_f), "--")
    self.assertTrue(missing.pressure_complete)

  def test_card_text_stays_inside_the_padding(self):
    def measure(text, size, _role):
      return (len(text) * size * 0.62, size * 1.25)

    for title, rows, footer in (
      ("psi", grid_rows("36.2", "35.8", "35.1", "35.5"), "12s ago"),
      ("fahrenheit", grid_rows("68", "69", "66", "67"), "12s ago"),
      ("bar", grid_rows("2.50", "2.47", "2.42", "2.45"), "12s ago"),
      ("celsius", grid_rows("20", "21", "19", "19"), "12s ago"),
      ("pressure", grid_rows("36.2", "35.8", "35.1", "35.5"), "engaged · 12s ago"),
      ("pressure", grid_rows("36.2", "35.8", "35.1", "35.5"), "car off · 120m ago"),
    ):
      placed = layout_corner_card(measure, title, rows, footer)
      self.assertGreaterEqual(len(placed), 6)
      for item in placed:
        self.assertGreaterEqual(item["x"], CARD_PAD_X - 0.01, item)
        self.assertGreaterEqual(item["y"], CARD_PAD_Y - 0.01, item)
        self.assertLessEqual(item["x"] + item["w"], CARD_W - CARD_PAD_X + 0.01, item)
        self.assertLessEqual(item["y"] + item["h"], CARD_H - CARD_PAD_Y + 0.01, item)

  def test_safety_bits_pick_one_bus(self):
    self.assertEqual(safety_param_bits(False), 128)
    self.assertEqual(safety_param_bits(True), 256)
    self.assertEqual(bus_from_safety_param(0), None)
    self.assertEqual(bus_from_safety_param(128), 1)
    self.assertEqual(bus_from_safety_param(256), 0)
    self.assertEqual(bus_from_safety_param(128 | 256), None)
    self.assertEqual(bus_from_safety_param(128 | 2), 1)  # other Mazda bits may be set

  def test_backoff_stops_and_a_success_clears_it(self):
    backoff = PollBackoff()
    self.assertFalse(backoff.stopped)
    backoff.failure()
    backoff.failure()
    self.assertFalse(backoff.stopped)
    backoff.failure()
    self.assertTrue(backoff.stopped)
    backoff.success()
    self.assertFalse(backoff.stopped)

  def test_partial_read_fills_only_what_was_heard(self):
    # Only 2A07 and 2A0C carry data (the rest answer 0): that is a good partial read.
    first = reading_from_counts({0x2A05: 0, 0x2A06: 0, 0x2A07: 100, 0x2A08: 0}, {0x2A0C: 75}, 0)
    self.assertTrue(first.valid)
    self.assertEqual(sum(1 for v in first.as_tuple() if v >= 0), 1)
    # Next cycle another sensor wakes and 2A07 now answers 0: the known value stays, the new one is added.
    second = reading_from_counts({0x2A05: 0, 0x2A06: 110, 0x2A07: 0, 0x2A08: 0}, {}, 0)
    merged = merge_known(first, second)
    self.assertEqual(merged.fr, first.fr)
    self.assertGreater(merged.rl, 0)
    self.assertEqual(merged.fl, MISSING_PSI)
    self.assertEqual(merged.rr, MISSING_PSI)
    self.assertGreater(merged.fr_f, MISSING_TEMP_F) 
    self.assertEqual(format_psi(merged.fl), "--")

  def test_nothing_known_merges_to_nothing(self):
    empty = reading_from_counts({}, {}, 0)
    merged = merge_known(empty, reading_from_counts({0x2A05: 0}, {}, 0))
    self.assertFalse(merged.valid)
    self.assertEqual(merged.as_tuple(), (MISSING_PSI,) * 4)


if __name__ == "__main__":
  unittest.main()
