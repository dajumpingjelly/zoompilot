"""Comma 4 tires page. Settings shows a title-only card; this is the page it opens.

Pressure and temperature are the same 402×180 card with a measured 2×2 grid, so the
text stays inside the rounded border. Nothing is drawn on the driving screen.
"""
import raylib_nb as rl

from openpilot.common.params import Params
from openpilot.selfdrive.ui.mici.widgets.button import BigToggle
from openpilot.selfdrive.ui.mici.widgets.dialog import SettingDescriptionDialog
from openpilot.selfdrive.ui.sunnypilot.mici.widgets.button import BigParamControlSP
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.car.mazda_tpms import (
  CARD_H,
  CARD_W,
  MISSING_PSI,
  MISSING_TEMP_F,
  format_bar,
  format_c,
  format_f,
  format_footer,
  format_psi,
  grid_rows,
  layout_corner_card,
  swap_row,
)
from openpilot.system.ui.lib.application import FONT_SCALE, FontWeight, gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.scroller import NavScroller

_EMPTY_ROWS = grid_rows("--", "--", "--", "--")


def _live():
  sm = ui_state.sm
  if "customReserved18" not in sm.alive or not sm.alive["customReserved18"] or not sm.valid["customReserved18"]:
    return None
  msg = sm["customReserved18"]
  if not msg.valid or msg.readUnixMs <= 0:
    return None
  return msg


def _saved(params: Params):
  last = params.get("MazdaTpmsLast")
  if not isinstance(last, dict) or not last.get("valid") or not last.get("unixMs"):
    return None
  return last


class CornerGridCard(Widget):
  """One mici button with a title, a centered 2×2, and a time line. Text is measured to fit."""

  def __init__(self, title: str, description: str):
    super().__init__()
    self.set_rect(rl.Rectangle(0, 0, CARD_W, CARD_H))
    self._title = title
    self._rows = _EMPTY_ROWS
    self._footer = "--"
    self._bg = gui_app.texture("icons_mici/buttons/button_rectangle.png", CARD_W, CARD_H)
    self._font_title = gui_app.font(FontWeight.BOLD)
    self._font_value = gui_app.font(FontWeight.SEMI_BOLD)
    self._font_footer = gui_app.font(FontWeight.ROMAN)
    self.set_long_press_callback(lambda: gui_app.push_widget(SettingDescriptionDialog(self._title, description, self._bg)))

  def set_title(self, title: str) -> None:
    self._title = title

  def set_grid(self, rows: list[list[str]], footer: str) -> None:
    self._rows = rows
    self._footer = footer

  def _measure(self, text: str, size: int, role: str) -> tuple[float, float]:
    # draw_text_ex is patched to multiply by FONT_SCALE, so measure the size it will draw.
    box = rl.measure_text_ex(self._font_for(size, role), text, size * FONT_SCALE, 0)
    return box.x, box.y

  def _render(self, _):
    rl.draw_texture_ex(self._bg, rl.Vector2(self._rect.x, self._rect.y), 0, 1.0, rl.WHITE)
    placed = layout_corner_card(self._measure, self._title, self._rows, self._footer)
    for item in placed:
      font = self._font_for(item["size"], item["role"])
      color = rl.Color(255, 255, 255, int(255 * 0.9)) if item["role"] != "footer" else rl.Color(0xAA, 0xAA, 0xAA, 255)
      rl.draw_text_ex(font, item["text"], rl.Vector2(self._rect.x + item["x"], self._rect.y + item["y"]),
                      item["size"], 0, color)

  def _font_for(self, size: int, role: str = "value"):
    if role == "title":
      return self._font_title
    if role == "footer":
      return self._font_footer
    return self._font_value


class TireReadings(Widget):
  """Fills the two cards from the live message, or the last saved reading."""

  def __init__(self, params: Params, pressure: CornerGridCard, temperature: CornerGridCard):
    super().__init__()
    self._params = params
    self._pressure = pressure
    self._temperature = temperature

  def _update_state(self):
    super()._update_state()
    fl, fr, rl, rr, fl_f, fr_f, rl_f, rr_f, unix_s = self._values()
    footer = format_footer(unix_s, engaged=bool(ui_state.engaged), car_on=bool(ui_state.started))
    metric = self._params.get_bool("MazdaTpmsMetric")
    if metric:
      self._pressure.set_title("bar")
      self._temperature.set_title("celsius")
      pressure = grid_rows(format_bar(fl), format_bar(fr), format_bar(rl), format_bar(rr))
      temperature = grid_rows(format_c(fl_f), format_c(fr_f), format_c(rl_f), format_c(rr_f))
    else:
      self._pressure.set_title("psi")
      self._temperature.set_title("fahrenheit")
      pressure = grid_rows(format_psi(fl), format_psi(fr), format_psi(rl), format_psi(rr))
      temperature = grid_rows(format_f(fl_f), format_f(fr_f), format_f(rl_f), format_f(rr_f))
    self._pressure.set_grid(pressure, footer)
    self._temperature.set_grid(temperature, footer)

  def _values(self):
    # The daemon labels each reading with the swap setting it used. If the switch was flipped since,
    # show the mirror right away (FL<->RL, FR<->RR) instead of waiting for the next read.
    current = int(self._params.get("MazdaTpmsCornerMap", return_default=True) or 0)
    msg = _live()
    if msg is not None:
      row = {"fl": msg.flPsi, "fr": msg.frPsi, "rl": msg.rlPsi, "rr": msg.rrPsi,
             "flF": msg.flF, "frF": msg.frF, "rlF": msg.rlF, "rrF": msg.rrF}
      if int(msg.cornerMap) != current:
        row = swap_row(row)
      return (row["fl"], row["fr"], row["rl"], row["rr"], row["flF"], row["frF"], row["rlF"], row["rrF"],
              msg.readUnixMs / 1000.0)
    last = _saved(self._params)
    if last is not None:
      if int(last.get("map", current)) != current:
        last = swap_row(last)
      return (
        float(last.get("fl", MISSING_PSI)), float(last.get("fr", MISSING_PSI)),
        float(last.get("rl", MISSING_PSI)), float(last.get("rr", MISSING_PSI)),
        float(last.get("flF", MISSING_TEMP_F)), float(last.get("frF", MISSING_TEMP_F)),
        float(last.get("rlF", MISSING_TEMP_F)), float(last.get("rrF", MISSING_TEMP_F)),
        float(last["unixMs"]) / 1000.0,
      )
    return (MISSING_PSI, MISSING_PSI, MISSING_PSI, MISSING_PSI, -1000.0, -1000.0, -1000.0, -1000.0, None)

  def _render(self, _):
    return None


class SwapFrontRearToggle(BigToggle):
  """Off keeps the MX-5 measured map (param 0). On is the CX-5 database map (param 1)."""

  def __init__(self, params: Params):
    on = int(params.get("MazdaTpmsCornerMap", return_default=True) or 0) == 1
    super().__init__(
      "swap front to rear",
      "",
      initial_state=on,
      description=tr("Off uses the MX-5 measured labels, the default. On swaps front and rear, "
                     "which is the CX-5 database list. Neither list is confirmed on a CX-5. "
                     "Pressure and temperature use the same choice. Let a few psi out of one tire "
                     "and see which number moves."),
    )
    self._params = params

  def _get_label_font_size(self):
    # The full phrase is wider than the card at 48, and a wrap hits the pill.
    return 36

  def _update_state(self):
    super()._update_state()
    on = int(self._params.get("MazdaTpmsCornerMap", return_default=True) or 0) == 1
    self.set_checked(on)

  def _handle_mouse_release(self, mouse_pos):
    super()._handle_mouse_release(mouse_pos)
    self._params.put("MazdaTpmsCornerMap", 1 if self._checked else 0, block=True)


class TiresLayoutMici(NavScroller):
  """Horizontal cards, same navigation as the other comma 4 settings pages."""

  def __init__(self):
    super().__init__()
    params = Params()
    self._pressure = CornerGridCard(
      "psi",
      tr("Tire pressure. The title is the unit: psi, or bar if metric units is on. "
         "The comma asks the car only while this page is on screen, the car is on, and openpilot "
         "is not engaged. -- is no reading. The line under the numbers is how long ago the last good read was."),
    )
    self._temperature = CornerGridCard(
      "fahrenheit",
      tr("Tire temperature. The title is the unit: fahrenheit, or celsius if metric units is on. "
         "Unconfirmed on this car. The comma asks the cluster for DIDs 2A0A through 2A0D and treats "
         "each byte as degrees C plus an offset of 50. -- means that DID did not return a usable byte. "
         "Front and rear follow the same swap switch as the pressures."),
    )
    self._readings = TireReadings(params, self._pressure, self._temperature)
    self._params = params
    self._page_flag: bool | None = None
    self._swap = SwapFrontRearToggle(params)
    self._main_bus = BigParamControlSP(
      tr("steering bus"),
      "MazdaTpmsAllowMainBus",
      description=tr("Leave off. Turn on only if the discovery script was silent on bus 1 and answered "
                     "only with --allow-bus0. That bus also carries steering and cruise. "
                     "The comma reads this when the car starts, and still does not ask while engaged."),
    )
    self._main_bus.set_enabled(lambda: ui_state.is_offroad())
    self._metric = BigParamControlSP(
      tr("metric units"),
      "MazdaTpmsMetric",
      description=tr("Off shows psi and fahrenheit. On shows bar, to two decimals, and celsius, in whole degrees. "
                     "This only changes the page. The comma still stores the same reading."),
    )
    self._leak = BigParamControlSP(
      tr("leak alerts"),
      "MazdaLeakAlerts",
      description=tr("On by default. Once each drive, before openpilot engages, the comma reads the four pressures. "
                     "If one tire falls behind the other three, the home screen shows a note while you are parked. "
                     "Nothing pops up while you are driving. The name follows swap front to rear. The units follow metric units."),
    )
    self._scroller.add_widgets([self._pressure, self._temperature, self._swap, self._main_bus, self._metric, self._leak])

  def _set_page(self, on: bool) -> None:
    if self._page_flag is on:
      return
    self._page_flag = on
    self._params.put_bool("MazdaTpmsPageOpen", on)

  def show_event(self):
    super().show_event()
    self._set_page(True)

  def hide_event(self):
    self._set_page(False)
    super().hide_event()

  def _update_state(self):
    super()._update_state()
    # A dialog pushed on top of this page is the active widget. Stop asking until this page is back.
    self._set_page(gui_app.get_active_widget() is self)
    self._readings._update_state()
