import unittest
from pathlib import Path

from openpilot.sunnypilot.selfdrive.car.mazda_light_gas import (
  GAS_PRESSED_ON,
  HOLD_S,
  LIGHT_GAS_MAX,
  PedalCount,
  light_press,
)


class TestLightGas(unittest.TestCase):
  def test_only_a_light_press(self):
    self.assertFalse(light_press(False, 60))
    self.assertFalse(light_press(True, 0))
    # Mazda holds gasPressed down to 16, so the 17-32 band is still a press while gasPressed is true.
    self.assertTrue(light_press(True, GAS_PRESSED_ON))
    self.assertTrue(light_press(True, 20))
    self.assertTrue(light_press(True, 16))
    # ...but never without gasPressed, and never at raw 0.
    self.assertFalse(light_press(False, 20))
    self.assertFalse(light_press(False, 0))
    self.assertTrue(light_press(True, 60))
    self.assertTrue(light_press(True, LIGHT_GAS_MAX))
    self.assertFalse(light_press(True, LIGHT_GAS_MAX + 1))

  def test_alert_waits_then_chimes_once(self):
    # The event table imports the messaging stack, which this desk does not build.
    path = Path(__file__).resolve().parents[2] / "selfdrived" / "events_zp.py"
    text = path.read_text()
    start = text.index("EventNameZP.lightGas")
    block = text[start:text.index("},", start)]
    self.assertIn('"Foot on gas"', block)
    self.assertIn('"car won\'t brake"', block)
    self.assertIn("AudibleAlert.prompt", block)
    self.assertEqual(HOLD_S, 1.0)
    self.assertIn(f"creation_delay={HOLD_S}", block)
    self.assertEqual(LIGHT_GAS_MAX, 400)

  def test_settings_text_matches_the_hold(self):
    # the switch lives on Settings > driving (layouts/driving.py), not on a page of its own
    layouts = Path(__file__).resolve().parents[4] / "selfdrive" / "ui" / "sunnypilot" / "mici" / "layouts"
    text = (layouts / "driving.py").read_text()
    self.assertIn('"MazdaLightGas"', text)
    self.assertIn("about 1 second", text)
    self.assertNotIn("2.5", text)
    self.assertFalse((layouts / "gas.py").exists())
    self.assertLessEqual(len("Foot on gas"), 16)

  def test_pedal_count_from_cards_parser(self):
    from types import SimpleNamespace
    from opendbc.car import Bus
    parser = SimpleNamespace(vl={"ENGINE_DATA": {"PEDAL_GAS": 412.0}})
    CI = SimpleNamespace(can_parsers={Bus.pt: parser})
    self.assertEqual(PedalCount("mazda", CI).read(), 412)
    self.assertEqual(PedalCount("toyota", CI).read(), 0)
    self.assertEqual(PedalCount("mazda", SimpleNamespace(can_parsers={Bus.pt: SimpleNamespace(vl={})})).read(), 0)


if __name__ == "__main__":
  unittest.main()
