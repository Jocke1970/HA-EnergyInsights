"""Calendar boundaries and coverage checks for the legacy monthly ledger."""

from datetime import UTC, datetime, timedelta

from .archive_files import ArchiveError
from .cost_intervals import number

HOUR = timedelta(hours=1)


def next_month(start):
    return start.replace(
        year=start.year + (start.month == 12), month=start.month % 12 + 1
    )


def missing_months(first, now, existing):
    """Use HA local calendar months regardless of the period selected in the card."""
    month = first
    while (end := next_month(month)) <= now:
        key = month.strftime("%Y-%m")
        if key not in existing:
            yield key, month
        month = end


def boundaries(month):
    """Recorder sum is an end reading. Include the hour before local midnight."""
    return month.astimezone(UTC) - HOUR, next_month(month).astimezone(UTC)


def _delta(rows, start, end, energy):
    """Don't close over a missing first/last reading, reset or internal data gap."""
    values = {}
    for row in rows:
        stamp = row["start"]
        if not start <= stamp < end:
            continue
        value = number(row.get("sum"))
        if value is None or stamp in values:
            raise ArchiveError("incomplete_statistics")
        values[stamp] = value
    previous = None
    for stamp in range(start, end, 3600):
        current = values.get(stamp)
        if current is None or (energy and previous is not None and current < previous):
            raise ArchiveError("incomplete_statistics")
        previous = current
    return previous - values[start]


def monthly_values(month: datetime, statistics, sources):
    """Require every requested source. Negative legacy costs are possible."""
    start, end = (int(t.timestamp()) for t in boundaries(month))
    result = {"month": month.strftime("%Y-%m")}
    for key, entity_id in sources.items():
        result[key] = _delta(
            statistics.get(entity_id, ()), start, end, key == "energy_kwh"
        )
    return result


def format_month(month, statistics, sources, ledger, raw):
    values = monthly_values(month, statistics, sources)
    for basis in ("gross", "net"):
        key = f"avg_price_{basis}_sek_kwh"
        if key in ledger.layout.fields:
            if not values["energy_kwh"]:
                raise ArchiveError("undefined_average")
            values[key] = values[f"cost_{basis}_sek"] / values["energy_kwh"]
    return ledger.append(raw, values)
