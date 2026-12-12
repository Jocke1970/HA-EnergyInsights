"""Close a local calendar month from adjacent UTC Recorder sums."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from .archive_files import ArchiveError
from .cost_intervals import number

HOUR = timedelta(hours=1)
TOTALS = ("energy_kwh", "cost_gross_sek", "cost_net_sek")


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


def _hours(rows, start, end):
    selected = {}
    for row in rows:
        stamp = row["start"]
        if not start <= stamp < end:
            continue
        if stamp in selected or stamp % 3600:
            raise ArchiveError("incomplete_statistics")
        selected[stamp] = row
    if len(selected) != (end - start) // 3600:
        raise ArchiveError("incomplete_statistics")
    return selected


def _required(row, key):
    value = number(row.get(key))
    if value is None:
        raise ArchiveError("incomplete_statistics")
    return value


def monthly_values(month, statistics, sources):
    """Never infer an opening reading from the current meter or use CE totals."""
    start, end = (int(t.timestamp()) for t in boundaries(month))
    result = {"month": month.strftime("%Y-%m")}
    days = defaultdict(Decimal)
    for key in TOTALS:
        rows = _hours(statistics.get(sources[key], ()), start, end)
        opening = previous = _required(rows[start], "sum")
        for stamp in range(start + 3600, end, 3600):
            current = _required(rows[stamp], "sum")
            if key == "energy_kwh":
                if current < previous:
                    raise ArchiveError("meter_reset")
                day = datetime.fromtimestamp(stamp, month.tzinfo).date()
                days[day] += current - previous
            previous = current
        result[key] = previous - opening
        if key == "energy_kwh":
            first = _required(rows[start], "state")
            last = _required(rows[end - 3600], "state")
            if abs(last - first - result[key]) > Decimal("0.001"):
                raise ArchiveError("meter_mismatch")
            result.update(meter_start_kwh=first, meter_end_kwh=last)
    for kind, extreme in (("min", min), ("max", max)):
        day = extreme(days, key=days.get)
        result[f"{kind}_day_kwh"] = days[day]
        result[f"{kind}_day_date"] = day.isoformat()
    return result


def _peak(month, rows, tracker):
    start, end = (int(t.timestamp()) for t in boundaries(month))
    values = _hours(rows, start + 3600, end)
    peak, ts = max(
        ((_required(row, "max"), stamp) for stamp, row in sorted(values.items())),
        key=lambda x: x[0],
    )
    stamp = datetime.fromtimestamp(ts, month.tzinfo).strftime("%Y-%m-%d %H:%M")
    watts = number(tracker.get("last_period_w"))
    if (
        tracker.get("last_period_month") == month.strftime("%Y-%m")
        and watts is not None
        and abs(watts / 1000 - peak) < Decimal("0.0005")
    ):
        try:
            precise = datetime.strptime(
                tracker["last_period_tidpunkt"], "%Y-%m-%d %H:%M"
            )
            if precise.strftime("%Y-%m-%d %H") == stamp[:13]:
                return peak, precise.strftime("%Y-%m-%d %H:%M"), "tracker"
        except (ValueError, TypeError, KeyError):
            pass
    return peak, stamp, "recorder_hour"


def _prices(month, rows, cache, factor):
    """Use a full month of daily Nord Pool records or complete hourly statistics."""
    if factor is None:
        return {}, "missing"
    lows, highs = [], []
    day = month.date()
    while day < next_month(month).date():
        item = cache.get(day.isoformat())
        if not isinstance(item, dict):
            break
        lo, hi = number(item.get("low")), number(item.get("high"))
        if lo is None or hi is None or lo > hi:
            break
        try:
            times = [
                datetime.strptime(item[key], "%Y-%m-%d %H:%M")
                for key in ("low_time", "high_time")
            ]
        except (KeyError, ValueError, TypeError):
            break
        if any(t.date() != day for t in times):
            break
        lows.append((lo, item["low_time"]))
        highs.append((hi, item["high_time"]))
        day += timedelta(days=1)
    source = "price_cache"
    if day < next_month(month).date():
        lows, highs = [], []
        source = "recorder_hour"
        start, end = (int(t.timestamp()) for t in boundaries(month))
        try:
            hourly = _hours(rows, start + 3600, end)
        except ArchiveError:
            return {}, "missing"
        for ts, row in sorted(hourly.items()):
            val = number(row.get("state"))
            low, high = number(row.get("min")), number(row.get("max"))
            if low is None or high is None:
                low = high = val if val is not None else number(row.get("mean"))
            if low is None or low > high:
                return {}, "missing"
            stamp = datetime.fromtimestamp(ts, month.tzinfo).strftime("%Y-%m-%d %H:%M")
            lows.append((low, stamp))
            highs.append((high, stamp))
    low, low_time = min(lows, key=lambda item: item[0])
    high, high_time = max(highs, key=lambda item: item[0])
    return {
        "min_net_price_sek_kwh": low * factor,
        "min_net_price_hour": low_time,
        "max_net_price_sek_kwh": high * factor,
        "max_net_price_hour": high_time,
    }, source


def format_month(month, statistics, sources, ledger, raw, context):
    values = monthly_values(month, statistics, sources)
    previous = context["previous"]
    if previous:
        for key in previous:
            precision = 3 if key == "energy_kwh" else 2
            if round(previous[key], precision) != round(values[key], precision):
                raise ArchiveError("utility_mismatch")
        values.update(previous)
    if values["energy_kwh"] <= 0:
        raise ArchiveError("undefined_average")
    for basis in ("gross", "net"):
        values[f"avg_price_{basis}_sek_kwh"] = (
            values[f"cost_{basis}_sek"] / values["energy_kwh"]
        )
    values["avg_kwh_day"] = (
        values["energy_kwh"] / (next_month(month).date() - month.date()).days
    )
    values["peak_power_kw"], values["peak_power_time"], power_source = _peak(
        month, statistics.get(sources["power"], ()), context["tracker"]
    )
    prices, price_source = _prices(
        month,
        statistics.get(sources.get("price"), ()),
        context["cache"],
        context["factor"],
    )
    values.update(prices)
    quality = {
        "totals": "utility_checked"
        if len(previous) == len(TOTALS)
        else "partial_utility_check"
        if previous
        else "recorder",
        "peak": power_source,
        "price": price_source,
    }
    return ledger.append(raw, values), quality
