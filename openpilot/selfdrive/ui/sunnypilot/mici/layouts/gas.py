"""Comma 4 page for the light-gas alert. Settings shows a title card; this is the page it opens."""
from openpilot.selfdrive.ui.sunnypilot.mici.widgets.button import BigParamControlSP
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.widgets.scroller import NavScroller


class GasToggle(BigParamControlSP):
  def _get_label_font_size(self):
    # The phrase is wider than the card at the default 48.
    return 36


class GasLayoutMici(NavScroller):
  def __init__(self):
    super().__init__()
    toggle = GasToggle(
      tr("light gas alert"),
      "MazdaLightGas",
      description=tr("On by default. While cruise is on, a light press held for about 2.5 seconds shows "
                     "Foot on gas on the driving screen and chimes once. Letting off clears it. "
                     "A harder press, the kind you use to speed up, does not alert."),
    )
    self._scroller.add_widget(toggle)
