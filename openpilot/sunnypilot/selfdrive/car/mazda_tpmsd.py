#!/usr/bin/env python3
"""Poll Mazda tire pressures while the comma 4 tires page is on screen.

Diagnostic reads only, and only while openpilot is not steering or cruising.
The UI sets MazdaTpmsPageOpen for as long as that page is the visible one.
Opening it reads immediately (or as soon as the panda's 10 s burst window
allows). The page then asks about every 15 s until it closes. Always Offroad
forces no-output and this process does not run. Bus 1 is the OBD multiplexor.
Bus 0 is the steering bus and is used only when the driver turned that on
before this drive.
"""
import time

import openpilot.cereal.messaging as messaging
from opendbc.car.structs import car
from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot.selfdrive.car.mazda_tpms import (
  ALL_DIDS,
  CANONICAL_MAP,
  DID_GAP_S,
  DID_TIMEOUT_S,
  MISSING_PSI,
  MISSING_TEMP_F,
  MUX_WAIT_S,
  PAGE_OPEN_MIN_GAP_S,
  POLL_PERIOD_S,
  REQUEST_ADDR,
  RESPONSE_ADDR,
  TEMP_DIDS,
  PollBackoff,
  Pressures,
  TireState,
  bus_from_safety_param,
  in_map,
  parse_count,
  read_request,
  swap_row,
)

FINGERPRINT = "MAZDA_CX5_2022"

# card sets ControlsReady, then pandad still has to switch the panda into the Mazda safety mode.
# Frames sent before that are dropped, so every read in that gap would fail and count against the backoff.
READY_SETTLE_S = 4.0
# The old backoff stopped for the rest of the drive. One bad start (car not ready) left the
# page dashed until the next ignition, so a stopped poller tries again after this long.
RETRY_AFTER_STOP_S = 60.0
# Say why nothing is being sent, at most this often (swaglog "mazda tpms idle: ...").
IDLE_LOG_S = 30.0


def _quiet_reason(sm: messaging.SubMaster) -> str:
  """"" when it is safe to ask, else why not.

  Deliberately the same rule the panda and pandad apply (pandad.cc update_tpms_obd_mux drops the
  OBD mux while selfdriveState.enabled or mads.enabled, and mazda.h rejects the frame while
  controls_allowed or controls_allowed_lateral). mads.enabled also covers MADS paused, for
  example parked with cruise main on, so that case cannot be read until the firmware rule changes."""
  sm.update(0)
  if not (sm.alive["selfdriveState"] and sm.valid["selfdriveState"]
          and sm.alive["selfdriveStateSP"] and sm.valid["selfdriveStateSP"]):
    return "selfdriveState not live yet"
  if sm["selfdriveState"].enabled:
    return "openpilot is engaged"
  mads = sm["selfdriveStateSP"].mads
  if mads.enabled or mads.active:
    return "MADS is enabled (cruise main on, even paused): the panda blocks tire reads"
  return ""


def _quiet(sm: messaging.SubMaster) -> bool:
  """True only when both cruise and MADS lateral are off and those messages are live."""
  return _quiet_reason(sm) == ""


def _fingerprint_and_bus(params: Params) -> tuple[str, int | None]:
  raw = params.get("CarParams")
  if not raw:
    return "", None
  with car.CarParams.from_bytes(raw) as cp:
    fingerprint = str(cp.carFingerprint)
    if not cp.safetyConfigs:
      return fingerprint, None
    return fingerprint, bus_from_safety_param(int(cp.safetyConfigs[0].safetyParam))


def _publish(pm: messaging.PubMaster, sample: Pressures, bus: int, map_index: int, sample_unix_ms: int) -> None:
  msg = messaging.new_message("customReserved18")
  msg.valid = True
  body = msg.customReserved18
  body.valid = sample.valid
  body.flPsi = sample.fl
  body.frPsi = sample.fr
  body.rlPsi = sample.rl
  body.rrPsi = sample.rr
  raw = sample.raw or {}
  body.raw2a05 = raw.get(0x2A05, -1)
  body.raw2a06 = raw.get(0x2A06, -1)
  body.raw2a07 = raw.get(0x2A07, -1)
  body.raw2a08 = raw.get(0x2A08, -1)
  body.flF = sample.fl_f
  body.frF = sample.fr_f
  body.rlF = sample.rl_f
  body.rrF = sample.rr_f
  raw_temp = sample.raw_temp or {}
  body.raw2a0a = raw_temp.get(0x2A0A, -1)
  body.raw2a0b = raw_temp.get(0x2A0B, -1)
  body.raw2a0c = raw_temp.get(0x2A0C, -1)
  body.raw2a0d = raw_temp.get(0x2A0D, -1)
  body.bus = bus if bus is not None else 0
  body.cornerMap = map_index
  body.readUnixMs = int(sample_unix_ms)
  pm.send("customReserved18", msg)


def _empty() -> Pressures:
  return Pressures(False, MISSING_PSI, MISSING_PSI, MISSING_PSI, MISSING_PSI, raw={})


class Poller:
  def __init__(self, params: Params):
    self.params = params
    # card is the only sendcan publisher: msgq lets one process publish a service, and a
    # second PubMaster("sendcan") makes card's next send raise MultiplePublishersError.
    # The request goes to card, which forwards it (CardExt.tpms_can_sends).
    self.pm = messaging.PubMaster(["customReservedRawData0", "customReserved18"])
    self.can = messaging.sub_sock("can", timeout=20)
    self.sm = messaging.SubMaster(["selfdriveState", "selfdriveStateSP"])
    # A fresh SubMaster has seen nothing, so the first check would read "not live". Wait for a message.
    self.sm.update(250)
    self.backoff = PollBackoff()
    self._logged_hold = False
    # readings by sensor, in CANONICAL_MAP labels; the swap setting is applied only when shown
    self.tires = TireState()
    self._map_seen: int | None = None
    self.pad = 0x00
    self.pad_locked = False
    self.last_unix_ms = 0
    self.last_poll = 0.0
    self._next_poll = 0.0
    self._page_was_open = False
    self._startup_done = False
    self._last_alert = ""
    self._ready_since = 0.0
    self._stopped_at = 0.0
    self._idle_logged: dict[str, float] = {}
    self._leak_noted = False

  def _say(self, key: str, text: str) -> None:
    now = time.monotonic()
    if now - self._idle_logged.get(key, -IDLE_LOG_S) >= IDLE_LOG_S:
      self._idle_logged[key] = now
      cloudlog.warning(text)

  def _idle(self, reason: str) -> None:
    self._say(reason, f"mazda tpms idle: {reason}")

  def _engaged(self) -> bool:
    """True only when the state messages are live and say openpilot is steering or cruising."""
    if not self.sm.alive["selfdriveState"] or not self.sm.alive["selfdriveStateSP"]:
      return False
    mads = self.sm["selfdriveStateSP"].mads
    return bool(self.sm["selfdriveState"].enabled or mads.enabled or mads.active)

  def _controls_ready(self) -> bool:
    """card has initialized and the panda has had time to take the car safety mode."""
    if not self.params.get_bool("ControlsReady"):
      self._ready_since = 0.0
      return False
    if self._ready_since == 0.0:
      self._ready_since = time.monotonic()
    return time.monotonic() - self._ready_since >= READY_SETTLE_S

  def _recv_did(self, bus: int, did: int, deadline: float) -> tuple[int | None, int | None]:
    while time.monotonic() < deadline:
      for msg in messaging.drain_sock(self.can, wait_for_one=True):
        for frame in msg.can:
          if frame.src != bus or frame.address != RESPONSE_ADDR:
            continue
          count, nrc = parse_count(bytes(frame.dat), did)
          if nrc == 0x78:  # response pending: the real answer follows
            continue
          if count is not None or nrc is not None:
            return count, nrc
        if time.monotonic() >= deadline:
          break
    return None, None

  def _read_one(self, bus: int, did: int, pad: int) -> int | None:
    if not _quiet(self.sm):
      return None
    messaging.drain_sock(self.can, wait_for_one=False)
    frame = read_request(did, pad)
    self.pm.send("customReservedRawData0", messaging.new_message(None, customReservedRawData0=bytes([bus]) + frame))
    count, nrc = self._recv_did(bus, did, time.monotonic() + DID_TIMEOUT_S)
    if nrc is not None:
      cloudlog.warning(f"mazda tpms DID {did:#06x} negative response {nrc:#04x}")
      return None
    return count

  def _set_mux(self, on: bool) -> bool:
    self.params.put_bool("MazdaTpmsObdRequest", on)
    if not on:
      return True
    deadline = time.monotonic() + MUX_WAIT_S
    while time.monotonic() < deadline:
      if self.params.get_bool("MazdaTpmsObdActive"):
        return True
      if not _quiet(self.sm):
        return False
      time.sleep(0.05)
    return False

  @property
  def last(self) -> Pressures:
    """The merged reading, canonical labels."""
    return self.tires.canonical

  def poll_once(self, bus: int, require_page: bool = True) -> tuple[dict[int, int], dict[int, int]] | None:
    """None when openpilot is controlling: not a failed read, and the mux is dropped.

    require_page is False for the once-a-drive startup read, which runs with the tires page closed."""
    counts: dict[int, int] = {}
    temp_counts: dict[int, int] = {}
    mux = bus == 1
    try:
      if not _quiet(self.sm):
        return None
      if mux and not self._set_mux(True):
        self._idle("OBD multiplexer did not switch on (pandad MazdaTpmsObdActive)")
        return {}, {}
      if not _quiet(self.sm):
        return None
      pad = self.pad
      for did in ALL_DIDS:
        if require_page and not self.params.get_bool("MazdaTpmsPageOpen"):
          return None
        if not _quiet(self.sm):
          return None
        count = self._read_one(bus, did, pad)
        if count is not None:
          if did in TEMP_DIDS:
            temp_counts[did] = count
          else:
            counts[did] = count
        time.sleep(DID_GAP_S)
    finally:
      if mux:
        self.params.put_bool("MazdaTpmsObdRequest", False)
    # By DID: which corner a DID is depends on the swap setting, applied only when shown.
    return counts, temp_counts

  def _remember(self, bus: int, map_index: int) -> None:
    shown = in_map(self.last, map_index)
    payload = {
      "fl": shown.fl, "fr": shown.fr, "rl": shown.rl, "rr": shown.rr,
      "flF": shown.fl_f, "frF": shown.fr_f, "rlF": shown.rl_f, "rrF": shown.rr_f,
      "unixMs": self.last_unix_ms, "valid": shown.valid, "map": int(map_index),
    }
    self.params.put("MazdaTpmsLast", payload)
    _publish(self.pm, shown, bus, map_index, self.last_unix_ms)

  def _history(self, map_index: int) -> list[dict]:
    """MazdaTireHistory in canonical labels. Rows saved before the swap fix carry no "canon" mark;
    they were saved in whatever labels were set then, taken to be the current setting."""
    history = self.params.get("MazdaTireHistory")
    if not isinstance(history, list):
      return []
    rows = []
    for row in history:
      if not isinstance(row, dict):
        continue
      if not row.get("canon"):
        row = swap_row(row) if int(map_index) != CANONICAL_MAP else dict(row)
        row["canon"] = 1
      rows.append(row)
    return rows

  def _map_changed(self, old: int, new: int) -> None:
    """swap front to rear was flipped. Saved readings and the leak note move to the mirrored corner."""
    from openpilot.sunnypilot.selfdrive.car.mazda_leak import swap_alert_corner
    saved = self.params.get("MazdaTpmsLast")
    if isinstance(saved, dict) and int(saved.get("map", old)) != new:
      saved = swap_row(saved)
      saved["map"] = int(new)
      self.params.put("MazdaTpmsLast", saved)
    dismissed = self.params.get("MazdaLeakDismissed") or ""
    if dismissed:
      self.params.put("MazdaLeakDismissed", swap_alert_corner(dismissed))
    if self._last_alert:
      self._last_alert = swap_alert_corner(self._last_alert)
    if self.params.get("Offroad_TireLeak") is not None and self._last_alert:
      from openpilot.selfdrive.selfdrived.alertmanager import set_offroad_alert
      set_offroad_alert("Offroad_TireLeak", True, extra_text=self._last_alert)
    if self.last.valid:
      fingerprint, bus = _fingerprint_and_bus(self.params)
      _publish(self.pm, in_map(self.last, new), bus if bus is not None else 0, new, self.last_unix_ms)

  def _note_leak(self) -> None:
    if not self.params.get_bool("MazdaLeakAlerts") or not self.last.valid:
      return
    from openpilot.sunnypilot.selfdrive.car.mazda_leak import alert_text, worst
    from openpilot.selfdrive.selfdrived.alertmanager import set_offroad_alert
    map_index = int(self.params.get("MazdaTpmsCornerMap", return_default=True) or 0)
    history = self._history(map_index)
    history.append({
      "t": time.time(), "fl": self.last.fl, "fr": self.last.fr, "rl": self.last.rl, "rr": self.last.rr, "canon": 1,
    })
    history = history[-40:]
    self.params.put("MazdaTireHistory", history)
    # the leak check names a corner, so it runs in the labels the driver chose
    shown = history if map_index == CANONICAL_MAP else [swap_row(row) for row in history]
    hit = worst(shown, time.time())
    if hit is None:
      return
    corner, drop, days = hit
    text = alert_text(corner, drop, days, self.params.get_bool("MazdaTpmsMetric"))
    if text == (self.params.get("MazdaLeakDismissed") or ""):
      return
    if self.params.get("Offroad_TireLeak") is None and self._last_alert == text:
      self.params.put("MazdaLeakDismissed", text)
      return
    self._last_alert = text
    set_offroad_alert("Offroad_TireLeak", True, extra_text=text)

  def step(self) -> None:
    map_now = int(self.params.get("MazdaTpmsCornerMap", return_default=True) or 0)
    if self._map_seen is not None and map_now != self._map_seen:
      self._map_changed(self._map_seen, map_now)
    self._map_seen = map_now
    page = self.params.get_bool("MazdaTpmsPageOpen")
    startup = self.params.get_bool("MazdaLeakAlerts") and not self._startup_done
    if not page and not startup:
      self._page_was_open = False
      return
    just_opened = page and not self._page_was_open
    self._page_was_open = page
    fingerprint, bus = _fingerprint_and_bus(self.params)
    map_index = int(self.params.get("MazdaTpmsCornerMap", return_default=True) or 0)
    bus_i = bus if bus is not None else 0
    if self.backoff.stopped:
      if self._stopped_at == 0.0:
        self._stopped_at = time.monotonic()
      elif time.monotonic() - self._stopped_at >= RETRY_AFTER_STOP_S:
        self.backoff.failures = self.backoff.limit - 1
        self._stopped_at = 0.0
        self._next_poll = 0.0
    if fingerprint != FINGERPRINT or bus is None or self.backoff.stopped:
      if bus is None and fingerprint == FINGERPRINT and not self._logged_hold:
        cloudlog.warning("mazda tpms page is open but the safety bit was not latched this drive")
        self._logged_hold = True
      self._idle(f"fingerprint={fingerprint!r} bus={bus} stopped={self.backoff.stopped}")
      _publish(self.pm, in_map(self.last, map_index) if self.last.valid else _empty(), bus_i, map_index, self.last_unix_ms)
      return
    # Engaged, or the control state is not live yet: do not transmit.
    why = _quiet_reason(self.sm)
    if why:
      self._idle(why)
      if startup and self._engaged():
        self._startup_done = True
      return
    # card not initialized yet, or the panda is not in the car safety mode yet: a read now cannot work.
    if not self._controls_ready():
      self._idle("waiting for card (ControlsReady) and the panda safety mode")
      return
    if startup and not page and self.last_poll == 0.0:
      due = True
    else:
      if just_opened:
        # Read now, unless the previous burst is still inside the panda's window.
        self._next_poll = 0.0 if self.last_poll == 0.0 else self.last_poll + PAGE_OPEN_MIN_GAP_S
      due = time.monotonic() >= self._next_poll
    if not due:
      return
    now = time.monotonic()
    self.last_poll = now
    self._next_poll = now + POLL_PERIOD_S
    polled = self.poll_once(bus, require_page=page)
    if polled is None:
      return
    counts, temp_counts = polled
    replied = bool(counts) or bool(temp_counts)
    if replied:
      # The car answered. A sensor that is asleep answers with zero, so a partial read is a good read:
      # fill in the sensors that were heard and keep what an earlier cycle got.
      sample = self.tires.update(counts, temp_counts)
      fresh = sample.valid or any(v > MISSING_TEMP_F / 2 for v in sample.temps())
      if fresh:
        self.last_unix_ms = int(time.time() * 1000)
      self.pad_locked = True
      self.backoff.success()
    else:
      if not self.pad_locked:
        self.pad = 0xAA if self.pad == 0x00 else 0x00
      self.backoff.failure()
      if self.backoff.stopped:
        cloudlog.warning("mazda tpms stopped after repeated failed reads")
    self._say("cycle", f"mazda tpms read: replies={len(counts) + len(temp_counts)}/{len(ALL_DIDS)} "
                       f"known={[round(v, 1) for v in in_map(self.last, map_index).as_tuple()]} map={map_index}")
    if startup:
      self._startup_done = True
    self._remember(bus, map_index)
    # Leak history: once a drive, and only with all four tires really read (never a zero or a dash).
    if not self._leak_noted and all(v > 0 for v in self.last.as_tuple()):
      self._leak_noted = True
      self._note_leak()


def main() -> None:
  poller = Poller(Params())
  while True:
    try:
      poller.step()
    except Exception:
      cloudlog.exception("mazda tpms poll")
      poller.backoff.failure()
      try:
        poller.params.put_bool("MazdaTpmsObdRequest", False)
      except Exception:
        pass
    time.sleep(1.0)


if __name__ == "__main__":
  main()
