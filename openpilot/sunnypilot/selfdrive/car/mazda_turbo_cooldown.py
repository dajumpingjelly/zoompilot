"""Turbo cooldown estimate for the Mazda 2.5T (CX-5 MAZDA_CX5_2022).

No turbo temperature exists for openpilot to read on this car:
  * nothing on the CAN bus the car broadcasts names a turbo, exhaust, oil or charge-air
    temperature (opendbc dbc/mazda_2017.dbc). The one engine temperature it does broadcast is
    coolant, CHECK_AND_TEMP (0x420) byte 0.
  * the engine computer (PCM, 0x7E0) answers oil, charge-air, boost and catalyst reads on
    request, but no public PID list shows a turbo or exhaust gas temperature for this engine,
    and the panda's Mazda safety (opendbc safety/modes/mazda.h) only lets the tire reads to
    0x720 out. Reading the PCM would need new panda firmware.

So this estimates heat from what the engine is actually doing, every 10 ms:
  load    how hard the engine works, 0 to 1. The larger of the gas pedal (ENGINE_DATA
          PEDAL_GAS, read from card's own parser, 4000 is a full press) and the road power the car needs to hold its speed
          and acceleration (mass, drag and rolling resistance), divided by the engine's ~190 kW
          and doubled (ROAD_GAIN, fitted to logged CX-5 drives). The second one covers cruise
          control, when the pedal is up but the engine still works.
  heat    a 0 to 1 "how heat-soaked is the turbo" number. It moves toward the load with a
          1 minute lag while working hard and falls back with a 1 minute lag at idle, the
          way a metal part heats and cools. It only climbs while the engine turns (RPM > 300).
  coolant hotter coolant cools the turbo bearing housing slower, so above 100 C the idle cooling
          lag grows (up to 2x at 120 C). Cold coolant (under 60 C) means the engine never got
          warm and the estimate is capped low.

When the car is in Park after a drive, the countdown is the time this cooling lag needs to bring
heat down to SAFE_HEAT at idle, capped at MAX_WAIT_S. City driving stays under SAFE_HEAT and shows
nothing. Steady freeway driving (65-70 mph, heat about 0.2) asks for about 40-50 s, which covers the
owner's manual: "After driving at freeway speeds or up a long hill, trailer towing for a long time,
idle the engine at least 30 seconds before stopping it" (Mazda CX-5 owner's manual, Turbocharger
Information (SKYACTIV-G 2.5T)). Hard driving asks for up to MAX_WAIT_S. The numbers are an
engineering estimate, not a measured turbo temperature. A hill climbed on cruise control with the
pedal up is under-counted: the car's acceleration does not include the slope.
"""
import math

MASS_KG = 1750.0          # CX-5 2.5T curb weight ~1700 kg plus a driver
CDA_M2 = 0.86             # Cd 0.33 x ~2.6 m2 frontal area
CRR = 0.012               # rolling resistance
RHO = 1.2                 # air density, kg/m3
G = 9.81
ENGINE_KW = 190.0         # 2.5T: 227 hp on regular, 256 hp on premium (~170-191 kW)
PEDAL_FULL = 4000.0       # PEDAL_GAS raw at full throttle (see mazda_light_gas.py)
# Road power understates what the engine burns: at steady 58-74 mph on 137 public MAZDA_CX5_2022
# segments, the driver's pedal read a median 0.199 of full while the road power above read 0.099.
# Doubling the road power makes a drive on cruise (pedal up) count like the same drive by foot.
ROAD_GAIN = 2.0

TAU_HEAT_S = 60.0         # heat soaks in over about a minute of hard work
TAU_COOL_S = 60.0         # and drains out over about a minute at idle
SAFE_HEAT = 0.10          # at or below this, shutting off is fine (city driving stays under it)
MAX_WAIT_S = 180.0        # never ask for more than 3 minutes
MIN_SHOW_S = 5.0          # shorter than this is not worth a countdown
RUNNING_RPM = 300.0
DRIVE_M = 200.0           # a "drive": at least this far since the engine started
COLD_COOLANT_C = 60.0
COLD_HEAT_CAP = 0.2
DONE_SHOW_S = 4.0         # how long "safe to shut off" stays up

COOLANT_ADDR = 0x420      # CHECK_AND_TEMP
COOLANT_OFFSET = 40       # raw - 40 = deg C (inferred: warm CX-5 logs read 127-135 raw, i.e. 87-95 C)


def coolant_c(raw: int) -> float:
  return float(raw) - COOLANT_OFFSET


def engine_load(pedal_gas: float, v_ego: float, a_ego: float) -> float:
  pedal = max(0.0, min(1.0, float(pedal_gas) / PEDAL_FULL))
  v = max(0.0, float(v_ego))
  force = MASS_KG * float(a_ego) + 0.5 * RHO * CDA_M2 * v * v + CRR * MASS_KG * G
  road = max(0.0, min(1.0, ROAD_GAIN * force * v / (ENGINE_KW * 1000.0)))
  return max(pedal, road)


def cool_tau(coolant: float | None) -> float:
  if coolant is None or coolant <= 100.0:
    return TAU_COOL_S
  return TAU_COOL_S * (1.0 + min(1.0, (coolant - 100.0) / 20.0))


def wait_s(heat: float, coolant: float | None) -> float:
  """Seconds of idling until heat falls to SAFE_HEAT."""
  if heat <= SAFE_HEAT:
    return 0.0
  return min(MAX_WAIT_S, cool_tau(coolant) * math.log(heat / SAFE_HEAT))


class TurboCooldown:
  def __init__(self):
    self.heat = 0.0
    self.coolant: float | None = None
    self.distance_m = 0.0
    self.remaining_s = 0.0
    self.counting = False      # a countdown is on the screen
    self.done_s = 0.0          # time left on "safe to shut off"

  def update(self, dt: float, rpm: float, pedal_gas: float, v_ego: float, a_ego: float,
             parked: bool, coolant: float | None = None) -> None:
    if coolant is not None:
      self.coolant = coolant
    running = rpm > RUNNING_RPM
    if not running:
      # engine off: nothing left to cool with oil, and nothing to show
      self.heat = 0.0
      self.distance_m = 0.0
      self.remaining_s = 0.0
      self.counting = False
      self.done_s = 0.0
      return

    self.distance_m += max(0.0, v_ego) * dt
    load = engine_load(pedal_gas, v_ego, a_ego)
    if load > self.heat:
      self.heat += (load - self.heat) * min(1.0, dt / TAU_HEAT_S)
    else:
      self.heat += (load - self.heat) * min(1.0, dt / cool_tau(self.coolant))
    if self.coolant is not None and self.coolant < COLD_COOLANT_C:
      self.heat = min(self.heat, COLD_HEAT_CAP)

    self.remaining_s = wait_s(self.heat, self.coolant)
    self.done_s = max(0.0, self.done_s - dt)

    if not (parked and self.distance_m >= DRIVE_M):
      self.counting = False
      self.done_s = 0.0
      return
    if self.counting and self.remaining_s <= 0.0:
      self.counting = False
      self.done_s = DONE_SHOW_S
    elif not self.counting and self.remaining_s >= MIN_SHOW_S:
      self.counting = True

  @property
  def show_wait_s(self) -> float:
    """Seconds to show on the countdown, 0 when there is none."""
    return math.ceil(self.remaining_s) if self.counting else 0.0

  @property
  def safe_now(self) -> bool:
    return self.done_s > 0.0


class TurboCard:
  """card's side: coolant from the raw frames, RPM and pedal from card's Mazda parser, the
  estimate every frame, and the result on carStateSP.zoompilot (coolantTemp, turboWaitS,
  turboSafe). Toggled by MazdaTurboCooldown. A bug here stops the estimate, never card."""

  def __init__(self, brand: str, CI, params):
    self.params = params
    self.model = TurboCooldown() if brand == "mazda" else None
    self.parser = None
    if self.model is not None:
      from opendbc.car import Bus
      self.parser = getattr(CI, "can_parsers", {}).get(Bus.pt)
    self.on = True
    self.coolant_raw: int | None = None
    self.t: float | None = None
    self.error_logged = False

  def observe_can(self, can_list) -> None:
    """Coolant from CHECK_AND_TEMP (0x420, bus 0), which the Mazda carstate does not parse."""
    if self.model is None:
      return
    for _, frames in can_list:
      for address, dat, src in frames:
        if address == COOLANT_ADDR and src == 0 and len(dat) >= 1:
          self.coolant_raw = dat[0]

  def update(self, CS, CS_SP) -> None:
    import time
    from opendbc.car import structs
    CS_SP.zoompilot.coolantTemp = coolant_c(self.coolant_raw) if self.coolant_raw is not None else -100.0
    if self.model is None:
      return
    try:
      now = time.monotonic()
      dt = 0.01 if self.t is None else min(0.1, max(0.0, now - self.t))
      self.t = now
      if not self.on or self.parser is None:
        self.model.update(dt, 0.0, 0.0, 0.0, 0.0, False)
        return
      engine = self.parser.vl["ENGINE_DATA"]
      parked = CS.gearShifter == structs.CarState.GearShifter.park and CS.standstill
      coolant = coolant_c(self.coolant_raw) if self.coolant_raw is not None else None
      self.model.update(dt, float(engine["RPM"]), float(engine["PEDAL_GAS"]), CS.vEgo, CS.aEgo, parked, coolant)
      CS_SP.zoompilot.turboWaitS = float(self.model.show_wait_s)
      CS_SP.zoompilot.turboSafe = self.model.safe_now
    except Exception:
      if not self.error_logged:
        self.error_logged = True
        from openpilot.common.swaglog import cloudlog
        cloudlog.exception("mazda turbo cooldown: estimate stopped")
      self.model = None

  def update_params(self) -> None:
    if self.model is None:
      return
    try:
      self.on = self.params.get_bool("MazdaTurboCooldown")
    except Exception:
      self.on = True  # a missing key before the param list is rebuilt reads as on
