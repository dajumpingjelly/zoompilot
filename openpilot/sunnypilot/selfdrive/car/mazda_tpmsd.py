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
  DID_GAP_S,
  DID_TIMEOUT_S,
  MISSING_PSI,
  MUX_WAIT_S,
  PAGE_OPEN_MIN_GAP_S,
  POLL_PERIOD_S,
  REQUEST_ADDR,
  RESPONSE_ADDR,
  TEMP_DIDS,
  PollBackoff,
  Pressures,
  bus_from_safety_param,
  parse_count,
  reading_from_counts,
  read_request,
)

FINGERPRINT = "MAZDA_CX5_2022"


def _quiet(sm: messaging.SubMaster) -> bool:
  """True only when both cruise and MADS lateral are off and those messages are live."""
  sm.update(0)
  if not sm.alive["selfdriveState"] or not sm.valid["selfdriveState"]:
    return False
  if not sm.alive["selfdriveStateSP"] or not sm.valid["selfdriveStateSP"]:
    return False
  if sm["selfdriveState"].enabled:
    return False
  mads = sm["selfdriveStateSP"].mads
  return not mads.enabled and not mads.active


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
    self.backoff = PollBackoff()
    self._logged_hold = False
    self.last = _empty()
    self.pad = 0x00
    self.pad_locked = False
    self.last_unix_ms = 0
    self.last_poll = 0.0
    self._next_poll = 0.0
    self._page_was_open = False
    self._startup_done = False
    self._last_alert = ""

  def _recv_did(self, bus: int, did: int, deadline: float) -> tuple[int | None, int | None]:
    while time.monotonic() < deadline:
      for msg in messaging.drain_sock(self.can, wait_for_one=True):
        for frame in msg.can:
          if frame.src != bus or frame.address != RESPONSE_ADDR:
            continue
          count, nrc = parse_count(bytes(frame.dat), did)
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

  def poll_once(self, bus: int, map_index: int) -> Pressures | None:
    """None when openpilot is controlling: not a failed read, and the mux is dropped."""
    counts: dict[int, int] = {}
    temp_counts: dict[int, int] = {}
    mux = bus == 1
    try:
      if not _quiet(self.sm):
        return None
      if mux and not self._set_mux(True):
        return _empty()
      if not _quiet(self.sm):
        return None
      pad = self.pad
      for did in ALL_DIDS:
        if not self.params.get_bool("MazdaTpmsPageOpen"):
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
    # A missing temperature must not throw away a good pressure cycle.
    return reading_from_counts(counts, temp_counts, map_index)

  def _remember(self, bus: int, map_index: int) -> None:
    payload = {
      "fl": self.last.fl, "fr": self.last.fr, "rl": self.last.rl, "rr": self.last.rr,
      "flF": self.last.fl_f, "frF": self.last.fr_f, "rlF": self.last.rl_f, "rrF": self.last.rr_f,
      "unixMs": self.last_unix_ms, "valid": self.last.valid,
    }
    self.params.put("MazdaTpmsLast", payload)
    _publish(self.pm, self.last, bus, map_index, self.last_unix_ms)

  def _note_leak(self) -> None:
    if not self.params.get_bool("MazdaLeakAlerts") or not self.last.valid:
      return
    from openpilot.sunnypilot.selfdrive.car.mazda_leak import alert_text, worst
    from openpilot.selfdrive.selfdrived.alertmanager import set_offroad_alert
    history = self.params.get("MazdaTireHistory")
    if not isinstance(history, list):
      history = []
    history.append({
      "t": time.time(), "fl": self.last.fl, "fr": self.last.fr, "rl": self.last.rl, "rr": self.last.rr,
    })
    history = history[-40:]
    self.params.put("MazdaTireHistory", history)
    hit = worst(history, time.time())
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
    if fingerprint != FINGERPRINT or bus is None or self.backoff.stopped:
      if bus is None and fingerprint == FINGERPRINT and not self._logged_hold:
        cloudlog.warning("mazda tpms page is open but the safety bit was not latched this drive")
        self._logged_hold = True
      _publish(self.pm, self.last if self.last.valid else _empty(), bus_i, map_index, self.last_unix_ms)
      return
    # Engaged, or the control state is not live yet: do not transmit.
    if not _quiet(self.sm):
      if startup:
        self._startup_done = True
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
    sample = self.poll_once(bus, map_index)
    if sample is None:
      return
    if sample.pressure_complete and sample.valid:
      self.last = sample
      self.last_unix_ms = int(time.time() * 1000)
      self.pad_locked = True
      self.backoff.success()
    else:
      if not self.pad_locked:
        self.pad = 0xAA if self.pad == 0x00 else 0x00
      self.backoff.failure()
      if self.backoff.stopped:
        cloudlog.warning("mazda tpms stopped after repeated failed reads")
        self.last = _empty()
        self.last_unix_ms = 0
    if startup:
      self._startup_done = True
    self._remember(bus, map_index)
    if sample is not None and sample.pressure_complete and sample.valid:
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
