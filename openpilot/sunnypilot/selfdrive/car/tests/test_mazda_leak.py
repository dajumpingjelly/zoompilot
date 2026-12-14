import unittest

from openpilot.sunnypilot.selfdrive.car.mazda_leak import alert_text, residual, worst


class TestLeak(unittest.TestCase):
  def test_one_tire_falling_behind(self):
    self.assertAlmostEqual(residual({"fl": 36, "fr": 36, "rl": 36, "rr": 32}, "rr"), 32 - 36)
    now = 10 * 86400
    history = [
      {"t": now - 4 * 86400, "fl": 36, "fr": 36, "rl": 36, "rr": 36},
      {"t": now - 3600, "fl": 35, "fr": 35, "rl": 35, "rr": 32},
    ]
    hit = worst(history, now)
    self.assertIsNotNone(hit)
    self.assertEqual(hit[0], "rr")
    self.assertGreaterEqual(hit[1], 2)
    self.assertIn("RR down", alert_text("rr", 2.4, 3, False))
    self.assertIn("bar", alert_text("rr", 2.4, 3, True))

  def test_zero_or_missing_never_counts(self):
    self.assertIsNone(residual({"fl": 36, "fr": 36, "rl": 36, "rr": 0}, "rr"))
    self.assertIsNone(residual({"fl": 36, "fr": 36, "rl": 0, "rr": 36}, "fl"))
    now = 10 * 86400
    history = [
      {"t": now - 4 * 86400, "fl": 36, "fr": 36, "rl": 36, "rr": 36},
      {"t": now - 3600, "fl": 36, "fr": 36, "rl": 36, "rr": 0},
    ]
    self.assertIsNone(worst(history, now))


if __name__ == "__main__":
  unittest.main()
