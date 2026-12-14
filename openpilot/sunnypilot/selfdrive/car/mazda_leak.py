"""Spot one tire falling behind the other three.

The comparison is each tire minus the average of the other three, so a cold
morning that drops every tire does not look like a leak. Absolute psi is not
the test. mazdatpmsd keeps the history in one fixed label set and hands this
module the rows in the labels "swap front to rear" chose, so a flip renames
every corner at once.
"""
from __future__ import annotations

CORNERS = ("fl", "fr", "rl", "rr")
SLOW_PSI = 2.0
SLOW_DAYS = 3.0
FAST_PSI = 2.0
FAST_DAYS = 1.0
DAY_S = 86400.0


def residual(values: dict[str, float], corner: str) -> float | None:
  others = [values[name] for name in CORNERS if name != corner and values.get(name, -1) > 0]
  if values.get(corner, -1) <= 0 or len(others) < 3:
    return None
  return values[corner] - (sum(others) / len(others))


def trend(history: list[dict], corner: str, now_s: float) -> tuple[float, float] | None:
  """Return (psi drop, days) if this corner fell behind the others. None otherwise.

  history items are {"t": unix seconds, "fl": psi, ...}. Negative psi is missing.
  """
  points = []
  for row in history:
    values = {name: float(row.get(name, -1)) for name in CORNERS}
    gap = residual(values, corner)
    if gap is None:
      continue
    points.append((float(row["t"]), gap))
  if len(points) < 2:
    return None
  latest_t, latest = points[-1]
  for older_t, older in points[:-1]:
    age_days = (latest_t - older_t) / DAY_S
    if age_days <= 0 or (now_s - latest_t) > 2 * DAY_S:
      continue
    drop = older - latest
    if age_days <= FAST_DAYS and drop >= FAST_PSI:
      return drop, age_days
    if age_days >= SLOW_DAYS and drop >= SLOW_PSI:
      return drop, age_days
  return None


def worst(history: list[dict], now_s: float) -> tuple[str, float, float] | None:
  found = []
  for corner in CORNERS:
    hit = trend(history, corner, now_s)
    if hit is not None:
      found.append((corner, hit[0], hit[1]))
  if not found:
    return None
  found.sort(key=lambda item: item[1], reverse=True)
  return found[0]


def swap_alert_corner(text: str) -> str:
  """An alert_text() string with its corner moved front<->rear (FL<->RL, FR<->RR)."""
  mirror = {"FL": "RL", "RL": "FL", "FR": "RR", "RR": "FR"}
  head, sep, rest = text.partition(" ")
  return mirror[head] + sep + rest if head in mirror else text


def alert_text(corner: str, drop_psi: float, days: float, metric: bool) -> str:
  name = corner.upper()
  if days < 1.5:
    when = "today"
  else:
    when = f"over {max(1, int(round(days)))} days"
  if metric:
    drop_bar = drop_psi / 14.5037738
    return f"{name} down {drop_bar:.2f} bar {when}"
  return f"{name} down {drop_psi:.1f} psi {when}"
