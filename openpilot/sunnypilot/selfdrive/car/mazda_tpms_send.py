"""Tires: card's side of the Mazda tire reads.

mazdatpmsd queues one UDS 0x22 request at a time on customReservedRawData0 (a bus byte plus the
8-byte frame). msgq allows one publisher per service, and card is the only sendcan publisher, so
card forwards the request here (CardExt.tpms_can_sends). Nothing in this file is used by any other
zoompilot feature.
"""
import time

from opendbc.car.can_definitions import CanData
from openpilot.sunnypilot.selfdrive.car.mazda_tpms import ALL_DIDS, REQUEST_ADDR

# a tire request older than this was queued before card could send it; the daemon has given up on it
TPMS_MAX_AGE_S = 1.0


def request_to_send(dat: bytes, age_s: float, lat_active: bool, long_active: bool) -> CanData | None:
  """The frame to put on sendcan, or None. Dropped while openpilot steers or controls speed (the
  panda checks every frame again), when stale, and when it is not exactly a tire DID read."""
  if lat_active or long_active or age_s > TPMS_MAX_AGE_S or len(dat) != 9 or dat[0] not in (0, 1):
    return None
  if dat[1:3] != bytes([0x03, 0x22]) or ((dat[3] << 8) | dat[4]) not in ALL_DIDS:
    return None
  return CanData(REQUEST_ADDR, dat[1:], dat[0])


class TpmsForwarder:
  def __init__(self, brand: str):
    # messaging is imported here, not at the top, so request_to_send stays testable without msgq
    import openpilot.cereal.messaging as messaging
    self.messaging = messaging
    self.sock = messaging.sub_sock("customReservedRawData0", conflate=False) if brand == "mazda" else None

  def can_sends(self, CC) -> list[CanData]:
    """The daemon asks for one DID at a time and waits for the answer, so only the newest request
    matters. Older ones (queued while card was not running controls yet) are dropped, and at most
    one frame goes out per call, which keeps the panda's 50 ms gap between tire frames."""
    if self.sock is None:
      return []
    latest = None
    from openpilot.cereal import log
    for raw in self.messaging.drain_sock_raw(self.sock):
      latest = raw
    if latest is None:
      return []
    with log.Event.from_bytes(latest) as evt:
      dat = bytes(evt.customReservedRawData0)
      age_s = (time.monotonic() * 1e9 - evt.logMonoTime) / 1e9
    frame = request_to_send(dat, age_s, CC.latActive, CC.longActive)
    return [frame] if frame is not None else []
