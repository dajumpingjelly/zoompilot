"""Comma 4 page for the turbo cooldown. Settings shows a title card; this is the page it opens."""
from openpilot.selfdrive.ui.sunnypilot.mici.widgets.button import BigParamControlSP
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.widgets.scroller import NavScroller


class TurboToggle(BigParamControlSP):
  def _get_label_font_size(self):
    # "turbo cooldown" is as wide as "light gas alert", which needs 36 to stay inside the card.
    return 36


class TurboLayoutMici(NavScroller):
  def __init__(self):
    super().__init__()
    toggle = TurboToggle(
      tr("turbo cooldown"),
      "MazdaTurboCooldown",
      description=tr("On by default. After a drive, when you shift into Park with the engine running, "
                     "the driving screen counts down how long to idle before shutting off, then chimes "
                     "once and says Safe to shut off. The time is an estimate from how hard the engine "
                     "worked and the coolant temperature. This car has no turbo temperature sensor "
                     "openpilot can read. City driving usually needs no wait."),
    )
    self._scroller.add_widget(toggle)
