"""
Copyright (c) 2026-, Zeph Leggett.

This file is part of zoompilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from opendbc.car import structs
from opendbc.sunnypilot.car.stock_ecu import StockEcuState
from openpilot.cereal import custom
from openpilot.common.params import Params
from openpilot.sunnypilot.selfdrive.car.stock_ecu_handback import StockEcuHandBackServer
from openpilot.sunnypilot.selfdrive.car.mazda_tpms_send import TpmsForwarder  # tires

ANGLE_EPS_CAUSES = set(custom.CarStateZP.AngleEps.Cause.schema.enumerants)


def angle_eps_cause_name(cause) -> str:
  """opendbc's angle.Cause (an IntEnum, SNAKE_CASE) as the schema's enumerant: mapped by name, so
  a cause added on the car side before the schema names it is logged as other, never as a
  different cause that happens to share its value."""
  name = getattr(cause, "name", None)
  if name is None:
    return "none" if not cause else "other"
  head, *rest = name.lower().split("_")
  camel = head + "".join(part.title() for part in rest)
  return camel if camel in ANGLE_EPS_CAUSES else "other"


def fill_angle_eps(angle_eps, car_state, controller) -> None:
  """CarStateZP.angleEps from a carstate that has an angle EPS (angle_eps true); untouched otherwise.
  The sender's cause is the controller's (angle_sender.cause), the EPS's own the carstate's
  feedback. Read by attribute, as lkasArming is: nothing brand-specific is imported here."""
  if not getattr(car_state, "angle_eps", False):
    return
  sender = getattr(controller, "angle_sender", None)
  angle_eps.cause = angle_eps_cause_name(getattr(sender, "cause", None))
  fb = getattr(car_state, "angle_fb", None)
  angle_eps.feedbackCause = angle_eps_cause_name(getattr(fb, "cause", 0))
  reason = getattr(fb, "reason", None)
  angle_eps.epsReason = int(reason) if reason is not None else 0
  angle_eps.authorityLimited = bool(getattr(car_state, "angle_auth_clipped", False))
  # whether the angle path's steerFaultTemporary may go behind the silent banner (car_specific)
  angle_eps.faultSelfClearing = bool(getattr(car_state, "angle_fault_self_clearing", False))
  seeds = getattr(fb, "seeds", None)
  angle_eps.seeds = int(seeds) & 0xFF if seeds is not None else 0
  delay = getattr(fb, "steer_actuator_delay", None)
  angle_eps.steerActuatorDelay = float(delay) if delay is not None else 0.0
  firmware = getattr(fb, "firmware", None)
  angle_eps.firmwareBuild, angle_eps.firmwareCalId = (int(firmware[0]) & 0xFF, int(firmware[1]) & 0xFFFF) if firmware else (0, 0)


def fill_coast_model(coast_model, car_state) -> None:
  """CarStateZP.coastModel from a carstate that models the PCM's coast line (coast is not None); untouched
  otherwise. Read by attribute: nothing brand-specific is imported here."""
  coast = getattr(car_state, "coast", None)
  if coast is None:
    return
  coast_model.valid = bool(coast.valid)
  coast_model.coastFlat = float(coast.coast_flat)
  coast_model.grade = float(coast.grade)
  coast_model.coast = float(coast.coast)
  coast_model.brakeLine = float(coast.brake_line)
  coast_model.gear = int(coast.gear) & 0xFF
  coast_model.fuelCut = bool(coast.fuel_cut)
  coast_model.observerFrozen = bool(coast.observer_frozen)


class CardExt:
  """sunnypilot's per-frame hooks into card, one object so card.py carries one-line call sites.

  Ordering contract with card.state_update: update_v_cruise_post runs after update_v_cruise
  and initialize_v_cruise and before CS.vCruise is read, so the reconciled setpoint is the
  one published. sm is card's SubMaster, already updated this frame.
  """

  def __init__(self, CP: structs.CarParams, CP_SP: structs.CarParamsSP, params: Params, sm, v_cruise_helper, CI) -> None:
    self.sm = sm
    self.v_cruise_helper = v_cruise_helper
    # light gas (mazda_light_gas.py): Mazda's raw PEDAL_GAS count, from card's own CAN parser
    from openpilot.sunnypilot.selfdrive.car.mazda_light_gas import PedalCount
    self.light_gas_pedal = PedalCount(CP.brand, CI)
    # The stock ECU transition contract (opendbc/sunnypilot/car/stock_ecu.py): a controller that
    # silences a stock ECU under openpilot longitudinal exposes `stock_ecu_state`; nothing
    # brand-specific is read here. The hand-back server answers the lifecycle's requests off it.
    self.controller = CI.CC
    self.car_state = CI.CS
    self.handback = StockEcuHandBackServer(params)
    # tires: mazdatpmsd's reads go out on card's sendcan (mazda_tpms_send.py)
    self.tpms = TpmsForwarder(CP.brand)
    # turbo cooldown (mazda_turbo_cooldown.py): Mazda only, toggled by MazdaTurboCooldown
    from openpilot.sunnypilot.selfdrive.car.mazda_turbo_cooldown import TurboCard
    self.turbo = TurboCard(CP.brand, CI, params)

  def update_v_cruise_post(self, CS, CS_SP) -> None:
    helper = self.v_cruise_helper
    # the regime the reconciler gates on, from the same messages this frame saw
    helper.update_plan_regime(self.sm['longitudinalPlanSP'], self.sm['carControlSP'])
    helper.reconcile_setpoint_with_dash(CS)
    # publish the arbiter's session (plannerd mirrors it; the ICBM servo freezes on a prompt)
    helper.cruise_arbiter.fill_msg(CS_SP)
    # whether ICBM drives the set speed: card's call, read by every other process
    CS_SP.zoompilot.icbmActivation = helper.icbm_latch.activation
    # the driver's view of the stock ECU, for the engage-press alert (stockEcuNotReady)
    CS_SP.zoompilot.stockEcu = str(self.stock_ecu_state)
    # a second, opposite-direction distance button, on the brands whose carstate exposes one
    CS_SP.zoompilot.distanceFarther = bool(getattr(self.car_state, "distance_more_button", 0))
    # the stock cruise's own distance setting, on the brands where it still follows the wheel
    CS_SP.zoompilot.stockGapBars = int(getattr(self.car_state, "gap_bars", 0))
    # the EPS re-arming after the car's lane keep came back on, on the brands that track it
    CS_SP.zoompilot.lkasArming = bool(getattr(self.car_state, "lkas_arming", False))
    # an angle EPS's state, on the brands whose carstate has one
    fill_angle_eps(CS_SP.zoompilot.angleEps, self.car_state, self.controller)
    # the PCM's coast line, on the brands whose carstate models it (logged only)
    fill_coast_model(CS_SP.zoompilot.coastModel, self.car_state)
    # light gas: the raw pedal count the alert reads (0 on other brands)
    CS_SP.zoompilot.pedalGas = self.light_gas_pedal.read()
    # turbo cooldown: the estimate and its countdown
    self.turbo.update(CS, CS_SP)

  def observe_can(self, can_list) -> None:
    """turbo cooldown: card's raw frames, for the coolant byte the carstate does not parse."""
    self.turbo.observe_can(can_list)

  @property
  def stock_ecu_state(self) -> StockEcuState:
    return getattr(self.controller, "stock_ecu_state", StockEcuState.NOT_NEEDED)

  def controls_update(self, CS, CC, CC_SP: structs.CarControlSP) -> structs.CarControlSP:
    """Runs just before CI.apply on the converted CarControlSP struct, which it may edit."""
    self.v_cruise_helper.cruise_arbiter.gate_send_button(CC_SP)
    self.handback.update(CC.enabled, self.stock_ecu_state, CC_SP)
    return CC_SP

  def tpms_can_sends(self, CC) -> list:
    """tires: the newest queued tire read, if openpilot is not steering or cruising."""
    return self.tpms.can_sends(CC)

  def update_params(self) -> None:
    # rides card's params thread, keeping param reads off the 100 Hz path
    self.handback.update_params()
    self.turbo.update_params()  # turbo cooldown
