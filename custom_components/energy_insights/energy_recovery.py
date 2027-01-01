"""Conservative recovery of cumulative Recorder differences, before day bucketing."""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from .contracts import BillingMode, PriceModel, active_on
from .cost_engine import bounds
from .cost_intervals import Interval, gaps, number, ordered

# Allow floating-point noise in Recorder's running sum, never a meter tick.
_EPSILON = Decimal("1e-8")


def _eligible(history, first, last):
    """A missing midnight cannot establish two independent billing totals."""
    if (first.year, first.month) != (last.year, last.month):
        return False
    schedules = (
        history.retail,
        history.grid,
        history.billing,
        history.tax,
        history.monthly,
    )
    retail, grid, billing, tax, _monthly = terms = [
        active_on(schedule, first) for schedule in schedules
    ]
    if not all((retail, grid, billing, tax)) or retail.price_model in (
        None,
        PriceModel.SPOT,
    ):
        return False
    if grid.window_transfer_sek_kwh is not None or (
        grid.demand_charge_applies and billing.mode == BillingMode.DIRECT
    ):
        return False
    return first == last or all(
        term == active_on(schedule, last)
        for term, schedule in zip(terms, schedules, strict=True)
    )


def consistent_difference(total, baseline, state, initial):
    """Allow only floating-point noise between counter and Recorder changes."""
    return abs((total - baseline) - (state - initial)) <= _EPSILON


def _delta(points, start, end):
    """Validate both cumulative series including duplicates and reset markers."""
    for step in (300, 3600):
        if points.get((start, step)) and points.get((end, step)):
            break
    else:
        return None
    if end - start > (3600 if step == 300 else 7200):
        return None
    left = points[start, step][0]
    baseline = number(left.get("sum"))
    initial = number(left.get("state"))
    if baseline is None or initial is None:
        return None
    previous_sum, previous_state = baseline, initial
    for stamp in range(start, end + 1, 300):
        observed = None
        for resolution in (300, 3600):
            rows = points.get((stamp, resolution), ())
            if not rows:
                continue
            row = rows[0]
            if any(other != row for other in rows[1:]):
                return None
            if row.get("last_reset") != left.get("last_reset"):
                return None
            total, state = number(row.get("sum")), number(row.get("state"))
            if state is None or state < previous_state:
                return None
            # A null interior sum is itself a gap. Its state can still
            # contradict the endpoint evidence, so include it in reset checks.
            if total is None:
                if stamp in (start, end) or row.get("sum") is not None:
                    return None
                previous_state = state
                continue
            if total < previous_sum or not consistent_difference(
                total, baseline, state, initial
            ):
                return None
            if observed and observed != (total, state):
                return None
            observed = (total, state)
            previous_sum, previous_state = observed
    return previous_sum - baseline


def recover_energy(history, dates, tz, until, items, fine, hours):
    """Fill only uncovered ranges. The last part takes the exact Decimal remainder."""
    start = bounds(dates[0], tz)[0]
    stop = min(until, bounds(dates[-1], tz)[1])
    notes = defaultdict(list)
    pending = set(dates)
    candidates = []
    needed = set()
    for left, right in gaps(items, start, stop):
        if right - left > 7200:
            continue
        first = datetime.fromtimestamp(left, tz).date()
        last = datetime.fromtimestamp(right - 1, tz).date()
        if (
            first not in pending
            or last not in pending
            or not _eligible(history, first, last)
        ):
            continue
        candidates.append((left, right))
        needed.update(range(left, right + 1, 300))
    if not candidates:
        return items, notes
    # Keep only candidate evidence on long Recorder queries.
    points = defaultdict(list)
    for step, rows in ((300, fine), (3600, hours)):
        for row in rows:
            stamp = row["start"] + step
            if stamp in needed and not stamp % step:
                points[int(stamp), step].append(row)
    additions = []
    for left, right in candidates:
        total = _delta(points, left, right)
        if total is None:
            continue
        remaining = total
        cursor = left
        while cursor < right:
            day = datetime.fromtimestamp(cursor, tz).date()
            end = min(right, bounds(day, tz)[1])
            value = (
                remaining if end == right else total * (end - cursor) / (right - left)
            )
            additions.append(Interval(cursor, end, value, estimated=True))
            notes[day].append(
                {
                    "start": left,
                    "end": right,
                    "verified_kwh": str(total),
                    "allocated_kwh": str(value),
                    "method": "recorder_sum_delta",
                    "timing_estimated": True,
                }
            )
            remaining -= value
            cursor = end
    return ordered([*items, *additions]), notes
