"""Close a local calendar month from adjacent UTC Recorder sums."""

import itertools
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from .archive_files import ArchiveError
from .cost_intervals import number
from .energy_recovery import consistent_difference
from .partial_archive import check_saved, observed_peak, snapshot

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
    expected = range(start, end, 3600)
    for key in TOTALS:
        rows = _hours(statistics.get(sources[key], ()), start, end)
        result.update(
            _cumulative(
                month,
                key,
                {t + 3600: r for t, r in rows.items()},
                expected,
                {"gaps": []},
            )
        )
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


def missing_hours(month, statistics, sources):
    start, end = (int(t.timestamp()) for t in boundaries(month))
    for key in (*TOTALS, "power"):
        entity = sources[key]
        first = start + (3600 if key == "power" else 0)
        expected = set(range(first, end, 3600))
        missing = expected.difference(r["start"] for r in statistics.get(entity, ()))
        yield key, entity, expected, missing


def _coverage(month, entity, expected, missing):
    def local(t):
        return datetime.fromtimestamp(t, month.tzinfo).isoformat()

    spans = []
    for t in sorted(missing):
        if spans and spans[-1][1] == t:
            spans[-1][1] += 3600
        else:
            spans.append([t, t + 3600])
    count = len(expected) - len(missing)
    return {
        "entity": entity,
        "expected": len(expected),
        "available": count,
        "coverage": round(count / len(expected), 6),
        "gaps": [[local(a), local(b)] for a, b in spans[:12]],
        "gap_count": len(spans),
        "status": "unknown",
    }


def _daily(month, points, info):
    """Bound each possible split across local midnight without assigning usage."""
    lower = defaultdict(Decimal)
    upper = defaultdict(Decimal)
    for (a, left), (b, right) in itertools.pairwise(points):
        first = datetime.fromtimestamp(a, month.tzinfo).date()
        last = datetime.fromtimestamp(b - 1, month.tzinfo).date()
        delta = right - left
        if first == last:
            lower[first] += delta
        day = first
        while day <= last:
            lower[day] += 0
            upper[day] += delta
            day += timedelta(days=1)
    result = {}
    for kind, extreme, bound in (("min", min, lower), ("max", max, upper)):
        day = extreme(bound, key=bound.get)
        if lower[day] == upper[day]:
            result[f"{kind}_day_kwh"] = lower[day]
            result[f"{kind}_day_date"] = day.isoformat()
            info[kind + "_day"] = "calculated"
            info[kind + "_day_kwh"] = str(lower[day])
            info[kind + "_day_date"] = day.isoformat()
        else:
            info[kind + "_day"] = "unknown"
    return result


def _cumulative(month, key, rows, expected, info):
    energy = key == "energy_kwh"
    points = []
    initial = previous = None
    marker = None
    for end, row in sorted(rows.items()):
        total = _required(row, "sum")
        state = number(row.get("state"))
        if state is None and (energy or row.get("state") is not None or info["gaps"]):
            raise ArchiveError("incomplete_statistics")
        if not points:
            initial = state
            marker = row.get("last_reset")
        elif row.get("last_reset") != marker:
            raise ArchiveError("meter_reset")
        if points and energy and total < points[-1][1]:
            raise ArchiveError("meter_reset")
        if (state is None) != (initial is None):
            raise ArchiveError("incomplete_statistics")
        if state is not None and points:
            if energy and state < previous:
                raise ArchiveError("meter_mismatch")
            if not consistent_difference(total, points[0][1], state, initial):
                raise ArchiveError("meter_mismatch")
        points.append((end, total))
        previous = state
    if (
        not points
        or points[0][0] != min(expected) + 3600
        or points[-1][0] != max(expected) + 3600
    ):
        raise ArchiveError("incomplete_statistics")
    delta = points[-1][1] - points[0][1]
    info.update(status="verified_difference", difference=str(delta))
    result = {key: delta}
    if energy:
        info["meter_difference"] = str(previous - initial)
        result.update(meter_start_kwh=initial, meter_end_kwh=previous)
        result.update(_daily(month, points, info))
    return result


def recover_month(month, statistics, sources, fine, report, *, secondary=False):
    """Use UTC end readings once. Never infer a power maximum from kWh."""
    result = {"month": month.strftime("%Y-%m")}
    power = []
    errors = []
    for key, entity, expected, missing in missing_hours(month, statistics, sources):
        info = report[key] = _coverage(month, entity, expected, missing)
        info["unit"] = {"energy_kwh": "kWh", "power": "kW"}.get(key, "SEK")
        info["estimated"] = False
        try:
            rows = {}
            first, stop = min(expected), max(expected) + 3600
            for row in statistics.get(entity, ()):
                t = row["start"]
                if first <= t < stop:
                    if t not in expected or t + 3600 in rows:
                        raise ArchiveError("incomplete_statistics")
                    rows[t + 3600] = row
            buckets = defaultdict(dict)
            for row in fine.get(entity, ()):
                t = row["start"]
                hour = t - t % 3600
                if key != "power" and t + 300 in rows:
                    anchor = rows[t + 300]
                    if anchor.get("last_reset") != row.get("last_reset") or any(
                        _required(anchor, k) != _required(row, k)
                        for k in ("state", "sum")
                    ):
                        raise ArchiveError("conflicting_statistics")
                if hour in missing:
                    if t % 300 or t in buckets[hour]:
                        raise ArchiveError("conflicting_statistics")
                    buckets[hour][t] = row
            info["fine_points"] = sum(map(len, buckets.values()))
            info["method"] = (
                "hour" if not missing else "5minute" if buckets else "cumulative"
            )
            if key == "power":
                if missing and not buckets:
                    info["method"] = "missing"
                for hour in missing:
                    if len(buckets[hour]) != 12:
                        raise ArchiveError("incomplete_statistics")
                    rows[hour + 3600] = {
                        "start": hour,
                        "max": max(_required(r, "max") for r in buckets[hour].values()),
                    }
                power = list(rows.values())
                peak, stamp, _ = _peak(month, power, {})
                info.update(status="calculated", peak_kw=str(peak), time=stamp)
            else:
                for bucket in buckets.values():
                    rows.update({t + 300: row for t, row in bucket.items()})
                info["hourly_distribution"] = (
                    "unknown"
                    if any(t + 3600 not in rows for t in missing)
                    else "measured"
                )
                result.update(_cumulative(month, key, rows, expected, info))
                if (
                    key == "energy_kwh"
                    and not {"min_day_date", "max_day_date"} <= result.keys()
                ):
                    raise ArchiveError("uncertain_daily_extrema")
        except ArchiveError as exc:
            info["blocked"] = str(exc)
            if not secondary or not (
                str(exc) == "uncertain_daily_extrema"
                or (key == "power" and str(exc) == "incomplete_statistics")
            ):
                errors.append(str(exc))
    if errors:
        raise ArchiveError(errors[0])
    return result, power


def format_month(month, statistics, sources, ledger, raw, context):
    values, power = recover_month(
        month,
        statistics,
        sources,
        context.get("fine", {}),
        context.setdefault("report", {}),
        secondary=True,
    )
    report = context["report"]
    previous = context["previous"]
    saved = context.get("saved")
    partial = any("blocked" in report[k] for k in ("power", "energy_kwh"))
    for key, value in previous.items():
        if abs(value - values[key]) > Decimal("1e-8"):
            raise ArchiveError("utility_mismatch")
    if saved:
        check_saved(saved, values, sources, context)
    elif partial and (
        set(previous) != set(TOTALS)
        or len(set(context["utilities"].values())) != 3
        or not set(context["utilities"].values()).isdisjoint(sources.values())
    ):
        report["energy_kwh"]["utility_check"] = "insufficient"
        raise ArchiveError(
            report["energy_kwh"].get("blocked") or report["power"]["blocked"]
        )
    if partial and not saved:
        # Keep the checked decimal readings without Recorder float residue.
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
    tracker = context["tracker"]
    # Revalidate a previous observation after the live tracker rolls over.
    if saved and tracker.get("last_period_month") != values["month"]:
        fields = saved["fields"]
        if fields["peak_power_kw"]["quality"] == "observed":
            tracker = {
                "last_period_month": values["month"],
                "unit_of_measurement": "W",
                "last_period_w": Decimal(fields["peak_power_kw"]["value"]) * 1000,
                "last_period_tidpunkt": fields["peak_power_time"]["value"],
            }
    candidate = observed_peak(
        month,
        tracker,
        sources["power"],
        statistics.get(sources["power"], ()),
        context["fine"].get(sources["power"], ()),
        report["power"],
    )
    if "blocked" in report["power"]:
        peak = candidate
        if peak[0] is not None:
            report["power"].update(peak_kw=str(peak[0]), status="tracker_observed")
    else:
        peak = _peak(month, power, tracker if candidate[0] is not None else {})
    values["peak_power_kw"], values["peak_power_time"], power_source = peak
    prices, price_source = _prices(
        month,
        statistics.get(sources.get("price"), ()),
        context["cache"],
        context["factor"],
    )
    if report["power"]["gaps"] and power_source == "recorder_hour":
        power_source = "recorder_hour_and_5minute"
    report["power"]["time"] = values["peak_power_time"]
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
    if partial or saved:
        record = snapshot(values, quality, context, sources)
        if saved:
            for key, field in saved["fields"].items():
                if (
                    record["fields"][key]["value"] is None
                    and field["value"] is not None
                ):
                    if key.startswith("peak_") and field["quality"] == "observed":
                        continue
                    record["fields"][key] = field
                    if "_net_price_" in key:
                        values[key] = (
                            Decimal(field["value"])
                            if key.endswith("kwh")
                            else field["value"]
                        )
                        quality["price"] = field["source"]
        context["record"] = record
        if partial:
            return None, quality
        record["status"] = "complete"
    return ledger.append(raw, values), quality
