"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.vehicle.brands.base import BrandSettings
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.sunnypilot.widgets.list_view import multiple_button_item_sp, toggle_item_sp


class MazdaSettings(BrandSettings):
  def __init__(self):
    super().__init__()
    self.main_bus_toggle = toggle_item_sp(
      tr("Tire Pressures on the Steering Bus"),
      "",
      param="MazdaTpmsAllowMainBus",
      callback=self._on_toggle_changed,
    )
    self.corner_map = multiple_button_item_sp(
      tr("Tire Corner Labels"),
      "",
      [tr("MX-5 measured"), tr("CX-5 database")],
      param="MazdaTpmsCornerMap",
    )
    self.items = [self.corner_map, self.main_bus_toggle]

  def _on_toggle_changed(self, _):
    self.update_settings()

  def update_settings(self):
    offroad = ui_state.is_offroad()
    offroad_msg = "" if offroad else tr("Turn the car off to change this. It is read when the car starts.")
    self.main_bus_toggle.action_item.set_enabled(offroad)
    self.main_bus_toggle.set_description(
      "<br>".join(part for part in (
        f"<b>{offroad_msg}</b>" if offroad_msg else "",
        tr("Off by default. Turn on only if the discovery script got answers on the camera harness "
           "(bus 0) and none on the OBD port. That bus also carries steering and cruise. "
           "Requests still stop while openpilot is engaged."),
      ) if part)
    )
    self.corner_map.set_description(
      tr("MX-5 measured was checked by deflating tires on an ND Miata, not on a CX-5. "
         "CX-5 database is the Pelican label set, which swaps front and rear relative to that. "
         "On a comma 4 this is the swap front to rear switch. Unconfirmed on this car either way.")
    )
