"""Light gas: the comma 4 Driving page, plus the light-gas alert switch on a Mazda.

Settings > driving opens this page (settings.py swaps it in for the upstream one). The switch is
the MazdaLightGas param, on by default. Nothing else of zoompilot's is on this page.
"""
from openpilot.selfdrive.ui.mici.layouts.settings.driving import DrivingLayoutMici
from openpilot.selfdrive.ui.sunnypilot.mici.widgets.button import BigParamControlSP
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.multilang import tr


class LightGasToggle(BigParamControlSP):
  def _get_label_font_size(self):
    # "light gas alert" is 321 px in Inter Bold 48, against a 322 px label area beside nothing:
    # too close to the card edge. 36 is 241 px, well inside the card margins.
    return 36


class DrivingLayoutMiciSP(DrivingLayoutMici):
  def __init__(self):
    super().__init__()
    self._light_gas = LightGasToggle(
      tr("light gas alert"),
      "MazdaLightGas",
      description=tr("On by default. While cruise is on, a press of up to a quarter of the pedal held "
                     "for about 1 second shows Foot on gas on the driving screen and chimes "
                     "repeatedly. Letting off stops the chime and clears it. A harder press, the "
                     "kind you use to speed up, does not alert."),
    )
    self._light_gas.set_visible(lambda: ui_state.offroad_brand() == "mazda")
    self._scroller.add_widget(self._light_gas)
    # refreshed from params with the page's other switches (show_event, engage transitions)
    self._refresh_toggles = (*self._refresh_toggles, ("MazdaLightGas", self._light_gas))
