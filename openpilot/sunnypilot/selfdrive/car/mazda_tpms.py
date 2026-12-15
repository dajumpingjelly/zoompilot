"""Mazda instrument-cluster tire pressures.

The counts and the corner labels are community diagnostic data, not something
this tree has measured on a CX-5. See the patch README. This module only builds
the read, decodes a reply, and decides when to stop asking.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

# THE ONE PLACE to change what is asked. card_ext.py and mazda_tpmsd.py both read these.
# The panda safety hook (opendbc/safety/modes/mazda.h: MAZDA_TPMS_REQ and mazda_tpms_payload_ok)
# repeats the address and the DID ranges, and the panda firmware must be rebuilt to change them.
#
# Instrument cluster ("IC" in FORScan). Request 0x720, response 0x728, service 0x22.
# Same request IDs as the Torque Pro / Car Scanner custom PIDs for Skyactiv Mazdas:
#   mazdas247.com AA-Torque thread (2025 CX-5 T): header 720, 222A05-08 kPa = A*1.373, 222A0A-0D deg C = A-50
#   OBDb Mazda-CX-5 signalset (github.com/OBDb/Mazda-CX-5): hdr 720 / rax 728, same DIDs, A*1373/100000 bar
#   drive2.ru 2025 CX-5 (2G) write-up: Car Scanner profile "Mazda SKYACTIV", FORScan module IC, same PIDs
# Not confirmed on this car's comma harness.
REQUEST_ADDR = 0x720
RESPONSE_ADDR = 0x728

# One byte of pressure. Community formula, identical on the ND MX-5 Torque list
# and on Pelican's 2025 CX-5 examples: kPa = count * 1.373.
DIDS = (0x2A05, 0x2A06, 0x2A07, 0x2A08)
# One byte of temperature, five above the matching pressure DID. Pelican's 2025
# CX-5 page and the ND Torque list both use count - 50 for °C. Not measured here.
TEMP_DIDS = (0x2A0A, 0x2A0B, 0x2A0C, 0x2A0D)
ALL_DIDS = DIDS + TEMP_DIDS
KPA_NUMERATOR = 1373
KPA_DENOMINATOR = 1000.0
PSI_PER_KPA = 0.145037738

# Sensors only transmit every minute or two while the car is parked and more often once the wheels turn
# (drive2.ru write-up); the cluster answers with 0 until it has a sample. Corners fill in as they wake.
# Physically checked by deflating each corner on a US ND2 MX-5, not on a CX-5.
CORNER_MAP_ND2 = {"fl": 0x2A05, "fr": 0x2A07, "rl": 0x2A06, "rr": 0x2A08}
# Pelican/OBDb labels (OBDb Mazda-CX-5: 2A05 RL, 2A06 FL, 2A07 RR, 2A08 FR) for a 2016-2025 CX-5, including replies they attribute to
# a 2025 CX-5. Front and rear are swapped relative to the ND2 measurement.
CORNER_MAP_PELICAN = {"fl": 0x2A06, "fr": 0x2A08, "rl": 0x2A05, "rr": 0x2A07}
CORNER_MAPS = (CORNER_MAP_ND2, CORNER_MAP_PELICAN)
# The two label sets are each other's front/rear mirror: FL<->RL, FR<->RR (checked in the tests).
# Readings are kept in CANONICAL_MAP labels and only turned into the chosen labels when shown, so
# flipping "swap front to rear" moves every value to its mirrored corner instead of mixing the
# old labels with the new ones.
CANONICAL_MAP = 0
FRONT_REAR = {"fl": "rl", "fr": "rr", "rl": "fl", "rr": "fr"}

# Must match MazdaSafetyFlags in opendbc. One bit, never both.
TPMS_OBD_BIT = 128
TPMS_MAIN_BIT = 256

POLL_PERIOD_S = 15.0
# The panda allows one 8-frame burst per 10 s. A page that opens again inside that
# window waits until the window has passed, then reads. 11 s is just past the hook.
PAGE_OPEN_MIN_GAP_S = 11.0
DID_GAP_S = 0.06
DID_TIMEOUT_S = 0.20
MUX_WAIT_S = 0.8
FAILURES_BEFORE_STOP = 3
# A count of 0 is what these ECUs return with no sensor sample. Above ~70 psi
# (count 351, which does not fit in one byte) cannot happen; the byte tops out
# near 51 psi. Reject a byte that decodes outside a tire.
PSI_MIN = 5.0
PSI_MAX = 60.0

MISSING_PSI = -1.0
# Count 0 is the bottom of the published scale (-50 °C), treated as no sample.
MISSING_TEMP_F = -1000.0
TEMP_OFFSET_C = 50
TEMP_F_MIN = -40.0
TEMP_F_MAX = 220.0

# Comma 4 card. Padding is inside the 402×180 button, clear of the rounded border.
CARD_W = 402
CARD_H = 180
CARD_PAD_X = 36
CARD_PAD_Y = 28


def read_request(did: int, pad: int = 0x00) -> bytes:
  """ISO-TP single frame, service 0x22. The panda allow-list is this shape only."""
  if did not in ALL_DIDS:
    raise ValueError(f"DID {did:#06x} is not a tire read")
  if pad not in (0x00, 0xAA):
    raise ValueError(pad)
  return bytes([0x03, 0x22, (did >> 8) & 0xFF, did & 0xFF, pad, pad, pad, pad])


def counts_to_kpa(count: int) -> float:
  return (count * KPA_NUMERATOR) / KPA_DENOMINATOR


def counts_to_psi(count: int) -> float:
  return counts_to_kpa(count) * PSI_PER_KPA


def plausible_count(count: int) -> bool:
  if not 0 <= count <= 0xFF:
    return False
  psi = counts_to_psi(count)
  return PSI_MIN <= psi <= PSI_MAX


def count_to_c(count: int) -> float:
  return float(count) - TEMP_OFFSET_C


def count_to_f(count: int) -> float:
  return count_to_c(count) * 9.0 / 5.0 + 32.0


def plausible_temp_count(count: int) -> bool:
  if not 1 <= count <= 0xFF:
    return False
  temp_f = count_to_f(count)
  return TEMP_F_MIN <= temp_f <= TEMP_F_MAX


def temp_did_for_pressure(did: int) -> int:
  """Pelican pairs each pressure DID with the temperature DID five higher."""
  return did + 5


def parse_count(frame: bytes, did: int) -> tuple[int | None, int | None]:
  """Return (count, negative-response code). A positive count is the data byte.

  `frame` is the 8-byte CAN payload. Multi-frame replies are ignored: accepting
  one would require a flow-control frame, which the safety hook does not allow.
  """
  if len(frame) < 4 or (frame[0] & 0xF0) != 0x00:
    return None, None
  length = frame[0] & 0x0F
  payload = frame[1:1 + length]
  if len(payload) >= 3 and payload[0] == 0x7F and payload[1] == 0x22:
    return None, payload[2]
  if len(payload) < 4 or payload[0] != 0x62:
    return None, None
  if (payload[1] << 8 | payload[2]) != did:
    return None, None
  return payload[3], None


def corner_map(index: int) -> dict[str, int]:
  if index == 1:
    return CORNER_MAP_PELICAN
  return CORNER_MAP_ND2


def safety_param_bits(allow_main_bus: bool) -> int:
  """The bit latched for a CX-5 at the start of a drive.

  The poller still sends nothing until the tires page is on screen, and the
  panda still rejects the frame while openpilot is engaged.
  """
  if allow_main_bus:
    return TPMS_MAIN_BIT
  return TPMS_OBD_BIT


def bus_from_safety_param(safety_param: int) -> int | None:
  obd = bool(safety_param & TPMS_OBD_BIT)
  main = bool(safety_param & TPMS_MAIN_BIT)
  if obd and not main:
    return 1
  if main and not obd:
    return 0
  return None


@dataclass
class Pressures:
  valid: bool
  fl: float = MISSING_PSI
  fr: float = MISSING_PSI
  rl: float = MISSING_PSI
  rr: float = MISSING_PSI
  fl_f: float = MISSING_TEMP_F
  fr_f: float = MISSING_TEMP_F
  rl_f: float = MISSING_TEMP_F
  rr_f: float = MISSING_TEMP_F
  raw: dict[int, int] | None = None
  raw_temp: dict[int, int] | None = None
  # True when every pressure DID returned a byte. Temperature does not gate this.
  pressure_complete: bool = False

  def as_tuple(self) -> tuple[float, float, float, float]:
    return self.fl, self.fr, self.rl, self.rr

  def temps(self) -> tuple[float, float, float, float]:
    return self.fl_f, self.fr_f, self.rl_f, self.rr_f


def pressures_from_counts(counts: dict[int, int], map_index: int) -> Pressures:
  return reading_from_counts(counts, {}, map_index)


def reading_from_counts(counts: dict[int, int], temp_counts: dict[int, int], map_index: int) -> Pressures:
  mapping = corner_map(map_index)
  values = {}
  temps = {}
  any_ok = False
  for corner, did in mapping.items():
    count = counts.get(did)
    if count is None or not plausible_count(count):
      values[corner] = MISSING_PSI
    else:
      values[corner] = counts_to_psi(count)
      any_ok = True
    tcount = temp_counts.get(temp_did_for_pressure(did))
    if tcount is None or not plausible_temp_count(tcount):
      temps[f"{corner}_f"] = MISSING_TEMP_F
    else:
      temps[f"{corner}_f"] = count_to_f(tcount)
  return Pressures(
    valid=any_ok,
    raw=dict(counts),
    raw_temp=dict(temp_counts),
    pressure_complete=all(did in counts for did in DIDS),
    **values,
    **temps,
  )


def merge_known(prev: Pressures, new: Pressures) -> Pressures:
  """Per corner, the new reading if it is real, else the last real one from this drive.

  A tire whose sensor is asleep answers with a zero count, which reads as missing. It must not
  wipe a value an earlier cycle got, so a partial read only fills in what it heard."""
  def pick(old: float, fresh: float, missing: float) -> float:
    return fresh if fresh > missing / 2 else old
  psi = {c: pick(getattr(prev, c), getattr(new, c), MISSING_PSI) for c in ("fl", "fr", "rl", "rr")}
  tmp = {c: pick(getattr(prev, c), getattr(new, c), MISSING_TEMP_F) for c in ("fl_f", "fr_f", "rl_f", "rr_f")}
  return Pressures(
    valid=any(v >= 0 for v in psi.values()),
    raw=dict(new.raw or {}),
    raw_temp=dict(new.raw_temp or {}),
    pressure_complete=new.pressure_complete,
    **psi,
    **tmp,
  )


def swap_front_rear(p: Pressures) -> Pressures:
  """The same reading with front and rear exchanged: FL<->RL, FR<->RR, pressures and temperatures."""
  return Pressures(
    valid=p.valid,
    fl=p.rl, fr=p.rr, rl=p.fl, rr=p.fr,
    fl_f=p.rl_f, fr_f=p.rr_f, rl_f=p.fl_f, rr_f=p.fr_f,
    raw=dict(p.raw or {}),
    raw_temp=dict(p.raw_temp or {}),
    pressure_complete=p.pressure_complete,
  )


def in_map(canonical: Pressures, map_index: int) -> Pressures:
  """A CANONICAL_MAP reading in the labels of map_index."""
  return canonical if int(map_index) == CANONICAL_MAP else swap_front_rear(canonical)


def swap_row(row: dict) -> dict:
  """A saved reading or history row (keys fl/fr/rl/rr and flF/frF/rlF/rrF) with front and rear exchanged."""
  out = dict(row)
  for a, b in (("fl", "rl"), ("fr", "rr"), ("flF", "rlF"), ("frF", "rrF")):
    if a in row or b in row:
      out[a], out[b] = row.get(b, MISSING_PSI if len(a) == 2 else MISSING_TEMP_F), row.get(a, MISSING_PSI if len(a) == 2 else MISSING_TEMP_F)
  return out


class TireState:
  """The last real value of each sensor this drive, in CANONICAL_MAP labels.

  The read itself is by DID, so it never depends on the swap setting. view() applies the setting."""

  def __init__(self):
    self.canonical = Pressures(False, raw={})

  def update(self, counts: dict[int, int], temp_counts: dict[int, int]) -> Pressures:
    """Merge one cycle's replies. Returns that cycle's own sample (canonical labels)."""
    sample = reading_from_counts(counts, temp_counts, CANONICAL_MAP)
    self.canonical = merge_known(self.canonical, sample)
    return sample

  def view(self, map_index: int) -> Pressures:
    return in_map(self.canonical, map_index)


# psi = kPa * PSI_PER_KPA, and 1 bar = 100 kPa, so psi per bar is 100 * PSI_PER_KPA.
PSI_PER_BAR = 100.0 * PSI_PER_KPA


def format_psi(psi: float) -> str:
  if psi < 0:
    return "--"
  return f"{psi:.1f}"


def format_bar(psi: float) -> str:
  """Two decimals. 36.2 psi is 2.50 bar."""
  if psi < 0:
    return "--"
  return f"{psi / PSI_PER_BAR:.2f}"


def format_f(temp_f: float) -> str:
  """Whole °F. The byte is 1 °C, which is 1.8 °F, so a tenth would not be a finer sensor."""
  if temp_f <= MISSING_TEMP_F / 2:
    return "--"
  return str(int(round(temp_f)))


def format_c(temp_f: float) -> str:
  """Whole °C from the stored °F value."""
  if temp_f <= MISSING_TEMP_F / 2:
    return "--"
  return str(int(round((temp_f - 32.0) * 5.0 / 9.0)))


def format_footer(unix_s: float | None, *, engaged: bool, car_on: bool, now: float | None = None) -> str:
  """Age, or a short reason the page is not asking the car. One line, so it fits the card."""
  age = format_age(unix_s, now)
  if engaged:
    status = "engaged"
  elif not car_on:
    status = "car off"
  else:
    return age
  if age == "--":
    return status
  return f"{status} · {age}"


def format_age(unix_s: float | None, now: float | None = None) -> str:
  """How long ago a reading was taken. '--' when there is no timestamp."""
  if unix_s is None or unix_s <= 0:
    return "--"
  age = int((time.time() if now is None else now) - unix_s)
  if age < 0:
    age = 0
  if age < 60:
    return f"{age}s ago"
  return f"{age // 60}m ago"


def format_readout(fl: float, fr: float, rl: float, rr: float, unix_s: float | None, now: float | None = None) -> str:
  return (
    f"FL {format_psi(fl)}   FR {format_psi(fr)}\n"
    f"RL {format_psi(rl)}   RR {format_psi(rr)}\n"
    f"{format_age(unix_s, now)}"
  )


def grid_rows(fl: str, fr: str, rl: str, rr: str) -> list[list[str]]:
  return [[f"FL {fl}", f"FR {fr}"], [f"RL {rl}", f"RR {rr}"]]


def layout_corner_card(measure, title: str, rows: list[list[str]], footer: str,
                       card_w: int = CARD_W, card_h: int = CARD_H,
                       pad_x: int = CARD_PAD_X, pad_y: int = CARD_PAD_Y) -> list[dict]:
  """Place a title, a 2×2 grid, and a footer so every box sits inside the padding.

  `measure(text, size, role)` returns drawn width and height. `role` is
  "title", "value", or "footer", so the caller can measure the font it will draw.
  `size` is the font size the caller will pass to its draw call. Raises if even
  the smallest size clips.
  """
  inner_l, inner_t = pad_x, pad_y
  inner_w = card_w - 2 * pad_x
  inner_h = card_h - 2 * pad_y

  def place(value_size: int) -> list[dict] | None:
    title_size = max(16, int(round(value_size * 0.55)))
    footer_size = max(14, int(round(value_size * 0.42)))
    row_gap = max(6, int(round(value_size * 0.22)))
    col_gap = max(18, int(round(value_size * 0.85)))
    title_gap = max(6, int(round(value_size * 0.20)))
    footer_gap = max(4, int(round(value_size * 0.16)))
    title_w, title_h = measure(title, title_size, "title")
    foot_w, foot_h = measure(footer, footer_size, "footer")
    cells = []
    col_w = [0.0, 0.0]
    row_h = [0.0, 0.0]
    for r, row in enumerate(rows):
      for c, text in enumerate(row):
        width, height = measure(text, value_size, "value")
        cells.append((r, c, text, width, height))
        col_w[c] = max(col_w[c], width)
        row_h[r] = max(row_h[r], height)
    grid_w = col_w[0] + col_gap + col_w[1]
    grid_h = row_h[0] + row_gap + row_h[1]
    if title_w > inner_w or foot_w > inner_w or grid_w > inner_w:
      return None
    block_h = title_h + title_gap + grid_h + footer_gap + foot_h
    if block_h > inner_h:
      return None
    top = inner_t + (inner_h - block_h) / 2.0
    items = [{
      "text": title, "size": title_size, "role": "title",
      "x": inner_l + (inner_w - title_w) / 2.0, "y": top, "w": title_w, "h": title_h,
    }]
    grid_x = inner_l + (inner_w - grid_w) / 2.0
    grid_y = top + title_h + title_gap
    for r, c, text, width, height in cells:
      x = grid_x + (0.0 if c == 0 else col_w[0] + col_gap)
      x += (col_w[c] - width) / 2.0
      y = grid_y + (0.0 if r == 0 else row_h[0] + row_gap)
      y += (row_h[r] - height) / 2.0
      items.append({
        "text": text, "size": value_size, "role": "value",
        "x": x, "y": y, "w": width, "h": height,
      })
    items.append({
      "text": footer, "size": footer_size, "role": "footer",
      "x": inner_l + (inner_w - foot_w) / 2.0,
      "y": grid_y + grid_h + footer_gap, "w": foot_w, "h": foot_h,
    })
    return items

  for value_size in range(40, 15, -1):
    placed = place(value_size)
    if placed is not None:
      return placed
  raise ValueError(f"corner card text does not fit: {title!r} {rows!r} {footer!r}")


class PollBackoff:
  """Stop for the rest of the drive after a few failed cycles. A success clears it."""

  def __init__(self, limit: int = FAILURES_BEFORE_STOP):
    self.limit = limit
    self.failures = 0

  @property
  def stopped(self) -> bool:
    return self.failures >= self.limit

  def success(self) -> None:
    self.failures = 0

  def failure(self) -> None:
    if self.failures < self.limit:
      self.failures += 1
