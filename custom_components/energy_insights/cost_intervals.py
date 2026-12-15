"""Non-overlapping UTC intervals from Home Assistant Recorder statistics."""

import itertools
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

D = Decimal


@dataclass(frozen=True, slots=True)
class Interval:
    start: int
    end: int
    value: Decimal
    estimated: bool = False

    def __post_init__(self):
        if self.end <= self.start or not self.value.is_finite():
            raise ValueError("Invalid interval")


def number(value):
    try:
        result = D(str(value))
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def price_factor(unit: str | None) -> Decimal | None:
    """Convert to SEK/kWh. Never guess a currency or scale."""
    unit = (unit or "").lower().replace(" ", "")
    currency, _, energy = unit.partition("/")
    if currency not in ("sek", "kr", "öre", "ore"):
        return None
    if (factor := {"wh": D(1000), "kwh": D(1), "mwh": D("0.001")}.get(energy)) is None:
        return None
    return factor / 100 if currency in ("öre", "ore") else factor


def recorder_intervals(rows, seconds, *, price_unit=None, energy=False):
    """Recorder sums are cumulative end values, already adjusted for meter resets.

    Require adjacent readings. Recorder's change alone may span a gap or
    represent the entire first retained sum after short-term data was purged.
    """
    factor = D(1) if energy else price_factor(price_unit)
    if factor is None:
        return []
    by_time = {}
    for row in rows:
        start = int(row["start"])
        if start % seconds:
            continue
        if start in by_time and row != by_time[start]:
            by_time[start] = None
        else:
            by_time[start] = row
    result = []
    for start, row in sorted(by_time.items()):
        if not row:
            continue
        estimated = False
        if energy:
            prev = by_time.get(start - seconds)
            current = number(row.get("sum"))
            previous = number(prev.get("sum")) if prev else None
            if previous is None or current is None or current < previous:
                continue
            value = current - previous
        else:
            value = number(row.get("mean"))
            if value is None:
                value = number(row.get("state"))
                estimated = True
            if value is None:
                continue
            estimated |= (
                seconds > 900
                or number(row.get("min")) != value
                or number(row.get("max")) != value
            )
        result.append(Interval(start, start + seconds, value * factor, estimated))
    return result


def preferred_intervals(fine, hourly, start, end):
    """Use one resolution per hour. Never add a coarse total to its parts."""
    groups = {}
    for item in fine:
        if start <= item.start and item.end <= end:
            groups.setdefault(item.start // 3600, []).append(item)
    for hour in hourly:
        if start <= hour.start and hour.end <= end:
            key = hour.start // 3600
            if sum(i.end - i.start for i in groups.get(key, ())) < 3600:
                groups[key] = [hour]
    return [i for key in sorted(groups) for i in groups[key]]


def ordered(intervals):
    """Deduplicate identical readings. Reject ambiguous overlapping intervals."""
    items = sorted(set(intervals), key=lambda i: i.start)
    if any(a.end > b.start for a, b in itertools.pairwise(items)):
        raise ValueError("Overlapping intervals")
    return items


def match_spot(energy, prices):
    """Integrate price over each increment. Splitting kWh over time is an estimate."""
    cost = D(0)
    covered = 0
    estimated = False
    index = 0
    for use in energy:
        if use.value == 0:
            covered += use.end - use.start
            continue
        while index < len(prices) and prices[index].end <= use.start:
            index += 1
        pos = index
        while pos < len(prices) and (price := prices[pos]).start < use.end:
            overlap = min(use.end, price.end) - max(use.start, price.start)
            cost += use.value * price.value * overlap / (use.end - use.start)
            covered += overlap
            estimated |= price.estimated or overlap != use.end - use.start
            pos += 1
    return cost, covered, estimated


def gaps(items, start, end):
    """Missing half-open ranges within sorted, non-overlapping UTC intervals."""
    result = []
    cursor = start
    for item in items:
        if item.start > cursor:
            result.append([cursor, min(item.start, end)])
        cursor = max(cursor, item.end)
        if cursor >= end:
            break
    if cursor < end:
        result.append([cursor, end])
    return result
