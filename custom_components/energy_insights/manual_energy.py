"""Immutable corrections projected over raw days, never into Recorder or CSV."""

from datetime import datetime, timedelta
from decimal import Decimal as D
from itertools import pairwise

from .contracts import PriceModel, active_on
from .cost_engine import VARIABLE, bounds, calculate_day
from .cost_intervals import Interval, number


def instant(text, tz):
    """Reject missing and ambiguous wall times unless the offset resolves them."""
    dt = datetime.fromisoformat(text)
    if dt.microsecond or "T" not in text and " " not in text:
        raise ValueError("invalid_time")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
        if dt.utcoffset() != dt.replace(fold=1).utcoffset():
            raise ValueError("ambiguous_time")
    local = datetime.fromtimestamp(dt.timestamp(), tz)
    if (
        local.replace(tzinfo=None) != dt.replace(tzinfo=None)
        or local.utcoffset() != dt.utcoffset()
    ):
        raise ValueError("invalid_time")
    return int(dt.timestamp())


def active(events, source):
    latest = {e["id"]: e for e in events}
    return [e for e in latest.values() if e["source"] == source and e["active"]]


def proposal(data, events, calibrations, source, tz, now, first, identifier):
    prior = next(
        (
            e
            for e in reversed(events)
            if e["id"] == data.get("correction_id") and e["source"] == source
        ),
        None,
    )
    if data.get("correction_id") and (not prior or not prior["active"]):
        raise ValueError("unknown_correction")
    if data.get("revoke"):
        if not prior or set(data) - {"correction_id", "revoke"}:
            raise ValueError("unknown_correction")
        return {**prior, "active": False, "revision": prior["revision"] + 1}
    start = instant(data.get("start", ""), tz)
    end = instant(data.get("end", ""), tz)
    if not first.timestamp() <= start < end <= now.timestamp():
        raise ValueError("invalid_period")
    reason = data.get("reason", "").strip()
    methods = [k for k in ("energy_kwh", "average_w", "offset_pair") if k in data]
    if not reason or len(methods) != 1:
        raise ValueError("invalid_input")
    method = methods[0]
    value = number(data[method])
    if value is None or not D("1e-12") <= value <= D("1e15"):
        raise ValueError("invalid_input")
    evidence = {}
    kwh = value
    if method == "average_w":
        kwh = value * (end - start) / 3600000
    if method == "offset_pair":
        index = int(value)
        if (
            not data.get("confirm_offset")
            or index != value
            or not 2 <= index <= len(calibrations)
        ):
            raise ValueError("invalid_offset")
        left, right = calibrations[index - 2 : index]
        if any(
            c["source"] != source or c["reference_kwh"] is None for c in (left, right)
        ):
            raise ValueError("invalid_offset")
        kwh = D(right["offset_kwh"]) - D(left["offset_kwh"])
        evidence = {"from_offset": left["offset_kwh"], "to_offset": right["offset_kwh"]}
    if kwh <= 0 or kwh > D("1e12"):
        raise ValueError("invalid_input")
    for e in active(events, source):
        if e["id"] == data.get("correction_id"):
            continue
        if (start < e["end"] and end > e["start"]) or (
            method == "offset_pair" and e["input"].get(method) == str(int(value))
        ):
            raise ValueError("overlap")
    return {
        "id": prior["id"] if prior else identifier,
        "revision": prior["revision"] + 1 if prior else 1,
        "source": source,
        "start": start,
        "end": end,
        "timezone": str(tz),
        "start_local": datetime.fromtimestamp(start, tz).isoformat(),
        "end_local": datetime.fromtimestamp(end, tz).isoformat(),
        "input": {
            method: str(int(value)) if method == "offset_pair" else str(value),
            **evidence,
        },
        "kwh": str(kwh),
        "method": "uniform_elapsed_seconds",
        "quality": "estimated",
        "reason": reason,
        "comment": data.get("comment", "").strip(),
        "active": True,
    }


def amount(events, start, end):
    """Subtract cumulative shares so adjacent periods telescope."""
    result = D(0)
    for e in events:
        a, b = max(start, e["start"]), min(end, e["end"])
        if a < b:
            v = D(e["kwh"])
            duration = e["end"] - e["start"]
            result += v * (b - e["start"]) / duration - v * (a - e["start"]) / duration
    return result


def daily(events, tz):
    days = {}
    for e in events:
        day = datetime.fromtimestamp(e["start"], tz).date()
        while True:
            start, end = bounds(day, tz)
            days[day.isoformat()] = days.get(day.isoformat(), D(0)) + amount(
                [e], start, end
            )
            if end >= e["end"]:
                break
            day += timedelta(days=1)
    return days


def corrected_day(row, events, history, tz):
    """Price only the extra variable usage. Preserve raw demand and coverage."""
    day = datetime.fromisoformat(row["day"]).date()
    start = bounds(day, tz)[0]
    end = start + row["seconds"]
    relevant = [e for e in events if e["start"] < end and e["end"] > start]
    if not relevant:
        return row
    cuts = {start, end, *range(start, end, 3600)}
    for e in relevant:
        cuts.update((max(start, e["start"]), min(end, e["end"])))
    energy = [
        Interval(a, b, amount(relevant, a, b), True) for a, b in pairwise(sorted(cuts))
    ]
    retail = active_on(history.retail, day)
    prices = {}
    if retail and retail.price_model == PriceModel.SPOT:
        # Distinct snapshots can cover the same hour. Clip to the actual repair.
        intervals = []
        for e in relevant:
            for a, b, rate in e.get("prices", {}).get(retail.price_entity, []):
                a, b = max(a, start, e["start"]), min(b, end, e["end"])
                if a < b:
                    intervals.append(Interval(a, b, D(rate), True))
        prices[retail.price_entity] = sorted(intervals, key=lambda i: i.start)
    extra = calculate_day(
        history, day, tz, energy, prices, until=end, variable_only=True
    )
    net = row["net"].copy()
    for key in VARIABLE:
        a, b = net.get(key, "0"), extra["net"][key]
        net[key] = str(D(a) + D(b)) if a is not None and b is not None else None
    issues = set(row["issues"]) | set(extra["issues"])
    if extra["missing"] and set(extra["missing"]) - set(row["missing"]) - {"demand"}:
        issues.add("correction_basis")
    if (
        row.get("timezone", str(tz)) != str(tz)
        or any(e["timezone"] != str(tz) for e in relevant)
        or any(
            row["versions"].get(k) != extra["versions"].get(k)
            for k in ("grid", "billing", "retail", "tax")
        )
        or extra.get("average_source") != row.get("average_source")
    ):
        issues.add("correction_basis")
    billed = (
        None
        if row["billed"] is None or extra["billed"] is None
        else str(D(row["billed"]) + D(extra["billed"]))
    )
    return {
        **row,
        "manual_base": row,
        "net": net,
        "billed": billed,
        "issues": sorted(issues),
        "manual_kwh": extra["measured"],
        "estimates": sorted(set(row["estimates"]) | {"manual_energy"}),
        "finalized": False,
    }
