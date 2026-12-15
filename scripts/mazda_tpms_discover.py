#!/usr/bin/env python3
"""Probe Mazda per-tire pressure and temperature DIDs from a comma device.

Park the car, leave ignition on, and stop openpilot first. This script opens
the panda itself, so pandad must not be running.

It transmits only ReadDataByIdentifier (UDS 0x22). With --tester-present it
also sends one TesterPresent (0x3E 0x80). It never changes diagnostic session,
never writes, and never starts a routine.

Default path: OBD multiplex on, requests to 0x720 on panda bus 1 (not the
steering bus). --allow-bus0 also transmits on bus 0, which carries steering
and cruise on this platform. Use that only if bus 1 is silent.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

REQUEST = 0x720
RESPONSE = 0x728
PRESSURE_DIDS = (0x2A05, 0x2A06, 0x2A07, 0x2A08)
# Same module, one byte, °C = count - 50. Pelican publishes 2025 CX-5 examples.
# Not confirmed on this car until a reply prints below.
TEMP_DIDS = (0x2A0A, 0x2A0B, 0x2A0C, 0x2A0D)
# Pelican marks the 0x726 block as the 2013-2014 body module, not a 2016-2025 CX-5.
EXTRA = (
  (0x726, 0x72E, (0xD922, 0xD923, 0xD924, 0xD925), "pressure"),
  (0x726, 0x72E, (0xD926, 0xD927, 0xD928, 0xD929), "temperature"),
)
ND2 = {0x2A05: "FL", 0x2A07: "FR", 0x2A06: "RL", 0x2A08: "RR"}
PELICAN = {0x2A06: "FL", 0x2A08: "FR", 0x2A05: "RL", 0x2A07: "RR"}
PSI_PER_COUNT = (1373 / 1000.0) * 0.145037738

ELM327 = 3
SILENT = 0


def _running_openpilot() -> list[str]:
  hits = []
  for name in os.listdir("/proc"):
    if not name.isdigit():
      continue
    try:
      raw = open(f"/proc/{name}/cmdline", "rb").read()
    except OSError:
      continue
    cmd = raw.replace(b"\x00", b" ").decode(errors="replace")
    if any(token in cmd for token in ("pandad", "system.manager", "launch_openpilot")):
      hits.append(cmd.strip()[:180])
  return hits


def _request(did: int, pad: int) -> bytes:
  if did > 0xFFFF or not 0 <= pad <= 0xFF:
    raise ValueError(did)
  frame = bytes([0x03, 0x22, (did >> 8) & 0xFF, did & 0xFF, pad, pad, pad, pad])
  if frame[1] != 0x22:
    raise RuntimeError("refusing to send a non-read")
  return frame


def _listen(panda, seconds: float) -> dict[int, dict[int, int]]:
  """Frame counts per bus and address. Drains whatever is already queued first."""
  panda.can_recv()
  counts: dict[int, dict[int, int]] = {}
  end = time.monotonic() + seconds
  while time.monotonic() < end:
    for addr, _dat, bus in panda.can_recv():
      counts.setdefault(bus, {})
      counts[bus][addr] = counts[bus].get(addr, 0) + 1
    time.sleep(0.01)
  return counts


def _collect(panda, bus: int, rx: int, seconds: float) -> list[bytes]:
  found = []
  end = time.monotonic() + seconds
  while time.monotonic() < end:
    for addr, dat, src in panda.can_recv():
      if src == bus and addr == rx:
        found.append(bytes(dat))
    time.sleep(0.005)
  return found


def _query(panda, bus: int, tx: int, rx: int, did: int, pad: int) -> list[bytes]:
  panda.can_recv()
  panda.can_send(tx, _request(did, pad), bus)
  return _collect(panda, bus, rx, 0.3)


def _corner(did: int) -> tuple[str, str]:
  """Pressure DID, or the temperature DID five above it, under both label sets."""
  pressure_did = did - 5 if did in TEMP_DIDS else did
  return ND2.get(pressure_did, "unmapped"), PELICAN.get(pressure_did, "unmapped")


def _describe(did: int, frames: list[bytes], kind: str) -> None:
  if not frames:
    print(f"    {did:#06x}: no response")
    return
  for frame in frames:
    print(f"    {did:#06x}: raw {frame.hex()}")
    if len(frame) >= 4 and frame[0] == 0x03 and frame[1] == 0x7F and frame[2] == 0x22:
      print(f"      negative response code {frame[3]:#04x}")
      if frame[3] == 0x7F:
        print("      service not supported in the active session; this script will not send DiagnosticSessionControl")
      continue
    if len(frame) >= 5 and (frame[0] & 0xF0) == 0 and frame[1] == 0x62:
      count = frame[4] if (frame[0] & 0x0F) >= 4 else None
      if count is None:
        print("      positive response shorter than one data byte")
        continue
      nd2, pelican = _corner(did)
      if kind == "temperature":
        temp_c = count - 50
        temp_f = temp_c * 9.0 / 5.0 + 32.0
        print(f"      count {count} ({count:#04x}) -> {temp_c} °C, {temp_f:.0f} °F if the count-minus-50 formula holds")
        print("      UNCONFIRMED on this car. A count of 0 is the bottom of that scale and the poller shows --.")
      else:
        psi = count * PSI_PER_COUNT
        print(f"      count {count} ({count:#04x}) -> {psi:.1f} psi if the 1.373 kPa/count formula holds")
      print(f"      ND2 deflation test would call this {nd2}; Pelican's CX-5 labels would call it {pelican}")


def _probe(panda, bus: int, tx: int, rx: int, dids: tuple[int, ...], pad: int, kind: str) -> bool:
  print(f"  tx {tx:#05x} rx {rx:#05x} bus {bus} pad {pad:#04x} ({kind})")
  any_positive = False
  for did in dids:
    frames = _query(panda, bus, tx, rx, did, pad)
    _describe(did, frames, kind)
    any_positive = any_positive or any(len(f) >= 2 and f[1] == 0x62 for f in frames)
  return any_positive


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--allow-bus0", action="store_true",
                      help="also transmit on bus 0 if bus 1 is silent. Bus 0 carries steering and cruise.")
  parser.add_argument("--extra", action="store_true",
                      help="also probe 0x726 pressure DIDs D922-D925 and temperature DIDs D926-D929 (2013-2014 module; Pelican says not on a 2016-2025 CX-5)")
  parser.add_argument("--tester-present", action="store_true",
                      help="send one TesterPresent 3E 80 before the reads. Not a session change.")
  parser.add_argument("--bitrate", type=int, choices=(500, 125), default=500,
                      help="bus 1 speed in kbps while muxed to OBD. 125 is unconfirmed MS-CAN and can error-frame that bus.")
  args = parser.parse_args()

  hits = _running_openpilot()
  if hits:
    print("openpilot or pandad is still running. Stop it before this script opens the panda:")
    for hit in hits:
      print(f"  {hit}")
    return 1

  if args.allow_bus0:
    print("WARNING: --allow-bus0 transmits on the steering/cruise bus. Stay parked.")
  if args.bitrate != 500:
    print("WARNING: --bitrate 125 changes bus 1 speed. Unconfirmed. It can error-frame the OBD bus.")

  sys.path.insert(0, "/data/openpilot")
  try:
    from panda import Panda
  except ImportError:
    print("could not import panda. Run this on the comma device from /data/openpilot, or set PYTHONPATH.")
    return 1

  panda = Panda()
  changed_speed = False
  try:
    # ELM327 param 0 multiplexes bus 1 to the OBD port and allows 0x700 reads.
    # This restarts the panda CAN controllers. Ignition can be on; openpilot must be stopped.
    print("setting ELM327 with OBD multiplexing (bus 1). The dash may flicker.")
    panda.set_safety_mode(ELM327, 0)
    time.sleep(0.3)
    if args.bitrate != 500:
      panda.set_can_speed_kbps(1, args.bitrate)
      changed_speed = True
      time.sleep(0.2)

    print("listening 2s, no transmits")
    counts = _listen(panda, 2.0)
    if not counts:
      print("  no CAN frames. Is ignition on?")
    for bus in sorted(counts):
      addrs = counts[bus]
      mark = ""
      if RESPONSE in addrs:
        mark = "  (0x728 seen with nobody asking: unexpected for a diagnostic-only pressure)"
      print(f"  bus {bus}: {sum(addrs.values())} frames, {len(addrs)} addresses{mark}")

    if args.tester_present:
      print("tester present 3E 80 on 0x720 bus 1")
      panda.can_send(REQUEST, bytes([0x02, 0x3E, 0x80, 0x00, 0x00, 0x00, 0x00, 0x00]), 1)
      time.sleep(0.1)

    print("probing pressure DIDs 2A05-2A08 on 0x720 bus 1 (OBD mux)")
    ok = _probe(panda, 1, REQUEST, RESPONSE, PRESSURE_DIDS, 0x00, "pressure")
    if not ok:
      print("no positive pressure reply with 0x00 padding; trying 0xAA padding once")
      ok = _probe(panda, 1, REQUEST, RESPONSE, PRESSURE_DIDS, 0xAA, "pressure")

    print("probing temperature DIDs 2A0A-2A0D. UNCONFIRMED until a count prints.")
    temp_ok = _probe(panda, 1, REQUEST, RESPONSE, TEMP_DIDS, 0x00, "temperature")
    if not temp_ok:
      print("no positive temperature reply with 0x00 padding; trying 0xAA padding once")
      temp_ok = _probe(panda, 1, REQUEST, RESPONSE, TEMP_DIDS, 0xAA, "temperature")
    if not temp_ok:
      print("temperature DIDs did not answer. The tires page will show -- for temperature.")

    if args.extra:
      print("extra probes (unconfirmed on a 2025 CX-5)")
      for tx, rx, dids, kind in EXTRA:
        _probe(panda, 1, tx, rx, dids, 0x00, kind)

    if not ok and args.allow_bus0:
      print("probing 0x720 on bus 0. This is the steering bus.")
      ok = (
        _probe(panda, 0, REQUEST, RESPONSE, PRESSURE_DIDS, 0x00, "pressure")
        or _probe(panda, 0, REQUEST, RESPONSE, PRESSURE_DIDS, 0xAA, "pressure")
      )
      _probe(panda, 0, REQUEST, RESPONSE, TEMP_DIDS, 0x00, "temperature")
    elif not ok:
      print("bus 1 did not answer. Re-run with --allow-bus0 only while parked if you want to try the steering bus.")

    if ok:
      print("got at least one positive response. Deflate one tire and run again to confirm which DID is which corner.")
    else:
      print("no positive response. See the README: the cluster may be on MS-CAN, which this harness may not reach.")
    return 0
  finally:
    if changed_speed:
      try:
        panda.set_can_speed_kbps(1, 500)
      except Exception as exc:
        print(f"could not restore bus 1 to 500 kbps: {exc}")
    try:
      panda.set_safety_mode(SILENT, 0)
      print("panda safety set back to silent")
    except Exception as exc:
      print(f"could not restore silent safety: {exc}")


if __name__ == "__main__":
  sys.exit(main())
