import unittest

from openpilot.sunnypilot.selfdrive.car.mazda_turbo_cooldown import (
  MAX_WAIT_S,
  SAFE_HEAT,
  TurboCooldown,
  coolant_c,
  engine_load,
  wait_s,
)

DT = 0.01
IDLE_RPM = 700.0


def drive(model, seconds, v, pedal=0.0, a=0.0, rpm=2500.0, coolant=90.0):
  for _ in range(int(seconds / DT)):
    model.update(DT, rpm, pedal, v, a, False, coolant)


def park(model, seconds, coolant=90.0):
  shown = []
  safe = False
  for _ in range(int(seconds / DT)):
    model.update(DT, IDLE_RPM, 0.0, 0.0, 0.0, True, coolant)
    shown.append(model.show_wait_s)
    safe = safe or model.safe_now
  return shown, safe


class TestTurboCooldown(unittest.TestCase):
  def test_coolant_scale(self):
    # warm CX-5 logs read 127-135 raw on 0x420 byte 0
    self.assertEqual(coolant_c(130), 90.0)

  def test_load(self):
    self.assertEqual(engine_load(0, 0.0, 0.0), 0.0)
    self.assertAlmostEqual(engine_load(4000, 0.0, 0.0), 1.0)
    # 65 mph steady on cruise, pedal up: the road load still counts
    self.assertGreater(engine_load(0, 29.0, 0.0), 0.15)
    self.assertLess(engine_load(0, 29.0, 0.0), 0.3)

  def test_freeway_meets_owners_manual(self):
    # the manual asks for at least 30 s of idle after freeway driving
    m = TurboCooldown()
    drive(m, 900, 29.0)  # 65 mph on cruise, pedal up
    shown, safe = park(m, 120)
    self.assertGreaterEqual(shown[0], 30)
    self.assertTrue(safe)

  def test_wait(self):
    self.assertEqual(wait_s(SAFE_HEAT, 90.0), 0.0)
    self.assertEqual(wait_s(1.0, 120.0), MAX_WAIT_S)
    self.assertGreater(wait_s(0.5, 115.0), wait_s(0.5, 90.0))

  def test_city_drive_needs_no_wait(self):
    m = TurboCooldown()
    for _ in range(10):
      drive(m, 20, 12.0, pedal=300, a=0.5)
      drive(m, 20, 0.0, rpm=IDLE_RPM)
    shown, safe = park(m, 5)
    self.assertEqual(max(shown), 0)
    self.assertFalse(safe)

  def test_hard_drive_counts_down_then_chimes(self):
    m = TurboCooldown()
    drive(m, 600, 33.0, pedal=1400, a=0.0)  # long fast pull
    shown, safe = park(m, MAX_WAIT_S + 10)
    self.assertGreater(shown[0], 30)
    self.assertLessEqual(shown[0], MAX_WAIT_S)
    # counts down, never up
    self.assertTrue(all(b <= a for a, b in zip(shown, shown[1:], strict=False)))
    self.assertEqual(shown[-1], 0)
    self.assertTrue(safe)

  def test_not_parked_no_countdown(self):
    m = TurboCooldown()
    drive(m, 600, 33.0, pedal=1400)
    for _ in range(100):
      m.update(DT, IDLE_RPM, 0.0, 0.0, 0.0, False, 90.0)  # stopped in Drive at a light
    self.assertEqual(m.show_wait_s, 0)

  def test_no_drive_no_countdown(self):
    m = TurboCooldown()
    # revving in Park without moving is not a drive
    for _ in range(3000):
      m.update(DT, 4000, 3000, 0.0, 0.0, True, 90.0)
    self.assertEqual(m.show_wait_s, 0)

  def test_engine_off_clears(self):
    m = TurboCooldown()
    drive(m, 600, 33.0, pedal=1400)
    park(m, 1)
    self.assertGreater(m.show_wait_s, 0)
    m.update(DT, 0.0, 0.0, 0.0, 0.0, True, 90.0)
    self.assertEqual(m.show_wait_s, 0)
    self.assertFalse(m.safe_now)

  def test_cold_engine_capped(self):
    m = TurboCooldown()
    drive(m, 120, 30.0, pedal=3000, coolant=40.0)
    self.assertLessEqual(m.heat, 0.2)


if __name__ == "__main__":
  unittest.main()
