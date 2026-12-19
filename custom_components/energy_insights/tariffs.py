"""Calendar pricing and demand. Daily facts are independent of monthly settlement."""

from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal as D

from .contracts import PriceModel, active_on
from .cost_intervals import gaps, number, ordered


def _month_retail(history, day):
    """Include the whole local month even when the agreement starts mid-month."""
    first = day.replace(day=1)
    contracts = [active_on(history.retail, first)]
    contracts.extend(
        r for r in history.retail if r.effective_from.replace(day=1) == first
    )
    return contracts


def area_sources(history, day):
    return {
        r.price_entity
        for r in _month_retail(history, day)
        if r and r.price_entity and r.price_model == PriceModel.MONTHLY_AVERAGE_SPOT
    }


RAW_ORIGINS = {"nordpool_daily", "nordpool_hourly"}


def compatible_price(history, day, source, item):
    """New service facts are always net. Legacy extrema follow sensor VAT."""
    if number(item.get("weighted")) is None:
        return False
    if item.get("origin") in RAW_ORIGINS:
        return (
            item.get("unit") == "SEK/kWh"
            and item.get("vat_basis") == "excluded"
            and item.get("area") in ("SE1", "SE2", "SE3", "SE4")
        )
    if item.get("origin") != "nordpool":
        return item.get("origin") in (None, "recorder")
    return all(
        r.price_vat_basis is None or r.price_vat_basis == item.get("vat_basis")
        for r in _month_retail(history, day)
        if r
        and r.price_model == PriceModel.MONTHLY_AVERAGE_SPOT
        and r.price_entity == source
    )


def price_integral(prices, start, end):
    """Sum SEK/kWh × elapsed seconds, independent of the meter's load profile."""
    weighted, seconds = D(0), 0
    prices = ordered(prices)
    for p in prices:
        duration = max(0, min(p.end, end) - max(p.start, start))
        weighted += duration * p.value
        seconds += duration
    fact = {"weighted": str(weighted), "seconds": seconds}
    if seconds < end - start:
        fact["gaps"] = gaps(prices, start, end)
    return fact


def monthly_value(history, day, since, field, *, carry=False):
    """Select each component separately. A site bill cannot mask a retail price."""
    first = day.replace(day=1)
    for row in sorted(history.monthly, key=lambda r: r.effective_from, reverse=True):
        stamp = row.effective_from
        if not since <= stamp <= day or (stamp < first and not carry):
            continue
        if field == "site_demand_gross_sek":
            if row.site_demand_gross_sek is not None:
                return row.site_demand_gross_sek, "site_invoice", stamp.isoformat()
            continue
        for kind in ("invoiced", "preliminary"):
            value = getattr(row, f"{kind}_{field}")
            if value is not None:
                return (
                    value,
                    ("carried_" + kind if stamp < first else kind),
                    stamp.isoformat(),
                )
    return None, None, None


def in_season(grid, day):
    return not grid.active_months or day.month in {
        int(m) for m in grid.active_months.split(",")
    }


def in_window(grid, day, hour):
    if not in_season(grid, day) or (grid.weekdays_only and day.weekday() >= 5):
        return False
    if grid.excluded_dates and day.isoformat() in {
        s.strip() for s in grid.excluded_dates.split(",")
    }:
        return False
    a, b = grid.window_start, grid.window_end
    if a is None:
        return True
    return a <= hour < b if a < b else hour >= a or hour < b


def grid_facts(grid, day, tz, start, end, energy, *, demand, missing, issues):
    """Measure energy inside the window and retain only candidate peaks.

    Clock boundaries are local. UTC keys distinguish both occurrences of a
    repeated hour. Coarser increments cannot establish shorter peaks.
    """
    if (grid.window_start is None) != (grid.window_end is None):
        missing.add("grid.window")
        return None
    if demand:
        for field in ("interval_minutes", "peak_count", "one_peak_per_day"):
            if getattr(grid, field) is None:
                missing.add("grid." + field)
        if (
            not grid.interval_minutes
            or not grid.peak_count
            or grid.one_peak_per_day is None
        ):
            demand = False
    step = grid.interval_minutes * 60 if demand else 3600
    slots = {
        s: [D(0), 0]
        for s in range(start, end, step)
        if in_window(grid, day, datetime.fromtimestamp(s, tz).hour)
    }
    inside = D(0)
    for i in energy:
        key = start + ((i.start - start) // step) * step
        if i.end > key + step:
            # Crossing a window boundary needs a finer reading.
            flags = {s in slots for s in range(key, i.end, step)}
            if len(flags) > 1 and i.value and grid.window_transfer_sek_kwh is not None:
                issues.add("transfer_interval")
            if True in flags and demand:
                issues.add("demand_interval")
        if key in slots:
            inside += i.value
            slots[key][0] += i.value
            slots[key][1] += i.end - i.start
    facts = {"inside": str(inside)}
    if demand:
        peaks = []
        for stamp, (value, seconds) in slots.items():
            if stamp + step > end:
                continue
            if seconds != step:
                issues.add("demand_interval")
            else:
                peaks.append(value * 3600 / step)
        limit = 1 if grid.one_peak_per_day else grid.peak_count
        facts["peaks"] = [str(v) for v in sorted(peaks, reverse=True)[:limit]]
    return facts


def _matched_seconds(row, fact):
    """Count the union of gaps once, including disjoint energy and price outages."""
    limit = min(row["matched_seconds"], fact.get("seconds", 0))
    if not row.get("energy_gaps") or not fact.get("gaps"):
        return limit
    covered = row["seconds"]
    cursor = 0
    for start, end in sorted(row["energy_gaps"] + fact["gaps"]):
        covered -= max(0, end - max(start, cursor))
        cursor = max(cursor, end)
    return min(limit, covered)


def settle(days):
    """Price a copy. A change to today's mean must never rewrite earlier days."""
    if not any(d.get("average_source") or d.get("peak_terms") for d in days):
        return days, {}, {}
    months = defaultdict(list)
    for row in days:
        months[row["day"][:7]].append(
            dict(
                row,
                net=row["net"].copy(),
                issues=set(row["issues"]),
                estimates=set(row["estimates"]),
            )
        )
    means, peaks = {}, {}
    for month, rows in months.items():
        rows.sort(key=lambda r: r["day"])
        last = date.fromisoformat(rows[-1]["day"])
        length = monthrange(last.year, last.month)[1]
        continuous = last.day == len(rows) and all(r["closed"] for r in rows[:-1])
        elapsed = sum(r["seconds"] for r in rows)
        for source in {r["average_source"] for r in rows if r.get("average_source")}:
            facts = [r.get("areas", {}).get(source, {}) for r in rows]
            seconds = sum(f.get("seconds", 0) for f in facts)
            complete = (
                continuous
                and seconds == elapsed
                and all(
                    f.get("seconds") == r["seconds"]
                    for f, r in zip(facts, rows, strict=True)
                )
            )
            # Raw services already provide net prices. Only sensor-basis facts
            # (including the old extrema cache) follow the retail VAT divisor.
            raw = sum(
                (D(f["weighted"]) for f in facts if f.get("origin") in RAW_ORIGINS),
                D(0),
            )
            sensor = sum(
                (
                    D(f["weighted"])
                    for f in facts
                    if f.get("origin") not in RAW_ORIGINS and f.get("seconds")
                ),
                D(0),
            )
            for r in rows:
                if r.get("average_source") != source:
                    continue
                if not complete:
                    r["issues"].add("price_gap")
                    r["matched_seconds"] = (
                        _matched_seconds(r, r["areas"].get(source, {}))
                        if continuous
                        else 0
                    )
                elif r.get("average_divisor"):
                    rate = (raw + sensor / D(r["average_divisor"])) / elapsed
                    means[f"{month}:{source}"] = rate
                    if r["billed"] is not None and r["energy_seconds"] == r["seconds"]:
                        r["net"]["supply"] = str(rate * D(r["billed"]))
        groups = defaultdict(list)
        for row in rows:
            if row.get("peak_terms"):
                groups[row["versions"]["grid"]].append(row)
        for version, group in groups.items():
            count = group[0]["peak_terms"]["count"]
            candidates = sorted(
                (D(v) for r in group for v in r["grid_facts"]["peaks"]), reverse=True
            )
            if (
                not continuous
                or len(candidates) < count
                or any("demand_interval" in r["issues"] for r in group)
            ):
                for r in group:
                    r["issues"].add("demand_coverage")
                continue
            kw = sum(candidates[:count]) / count
            peaks[f"{month}:{version}"] = kw
            for r in group:
                r["net"]["demand"] = str(kw * D(r["peak_terms"]["net_rate"]) / length)
                if last.day != length or not rows[-1]["closed"]:
                    r["estimates"].add("demand_pending")
    return [r for rows in months.values() for r in rows], means, peaks
