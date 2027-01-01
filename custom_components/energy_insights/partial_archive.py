"""Versioned legacy snapshots sharing the CSV journal's atomic commit."""

from datetime import datetime
from decimal import Decimal

from .archive_csv import COLUMNS
from .archive_files import ArchiveError
from .cost_intervals import number

TRACKER = "sensor.el_toppeffekt_manadsarkiv"
POWER = "sensor.develco_zhemi101_momentan_efterfragan"
CORE = (
    "energy_kwh",
    "cost_gross_sek",
    "cost_net_sek",
    "meter_start_kwh",
    "meter_end_kwh",
)


def observed_peak(month, tracker, entity, rows, fine, info):
    """The package tracks one specific Develco, using local minute timestamps."""
    info["tracker"] = "rejected"
    watts = number(tracker.get("last_period_w"))
    stamp = tracker.get("last_period_tidpunkt")
    if (
        entity != POWER
        or tracker.get("unit_of_measurement") != "W"
        or tracker.get("last_period_month") != month.strftime("%Y-%m")
        or watts is None
        or watts <= 0
    ):
        return None, None, "unknown"
    try:
        local = datetime.strptime(stamp, "%Y-%m-%d %H:%M").replace(tzinfo=month.tzinfo)
    except (TypeError, ValueError):
        return None, None, "unknown"
    if (
        local.strftime("%Y-%m") != month.strftime("%Y-%m")
        or datetime.fromtimestamp(local.timestamp(), month.tzinfo).strftime(
            "%Y-%m-%d %H:%M"
        )
        != stamp
        or local.utcoffset() != local.replace(fold=1).utcoffset()
    ):
        return None, None, "unknown"
    kw = watts / 1000
    for series, step in ((rows, 3600), (fine, 300)):
        for row in series:
            t = row["start"]
            if datetime.fromtimestamp(t, month.tzinfo).strftime(
                "%Y-%m"
            ) != month.strftime("%Y-%m"):
                continue
            maximum = number(row.get("max"))
            if maximum is None:
                continue
            if maximum > kw or (t <= local.timestamp() < t + step and maximum != kw):
                info["tracker"] = "recorder_conflict"
                return None, None, "unknown"
    info["tracker"] = "observed"
    return kw, stamp, "tracker_observed"


def snapshot(values, quality, context, sources):
    fields = {}
    for key in COLUMNS:
        value = values.get(key)
        if value is None:
            status, source = "unknown", None
        elif key in CORE[:3]:
            status, source = "verified", [sources[key], context["utilities"][key]]
        elif key.startswith("peak_"):
            status = "observed" if quality["peak"] == "tracker_observed" else "verified"
            source = TRACKER if status == "observed" else sources["power"]
        elif "_net_price_" in key:
            status, source = "calculated", quality["price"]
        elif key.startswith("avg_"):
            status, source = "calculated", "verified_totals"
        elif key == "month":
            status, source = "verified", "local_calendar"
        else:
            status = "verified" if key.startswith("meter_") else "calculated"
            source = sources["energy_kwh"]
        fields[key] = {
            "value": str(value) if isinstance(value, Decimal) else value,
            "quality": status,
            "source": source,
        }
    return {
        "status": "partial",
        "fields": fields,
        "evidence": context["report"],
        "sources": sources,
        "timezone": context["timezone"],
        "utilities": context["utilities"],
        "utility_evidence": (context.get("saved") or {}).get(
            "utility_evidence", context["utility_evidence"]
        ),
    }


def check_saved(saved, values, sources, context):
    if (
        saved["sources"] != sources
        or saved["timezone"] != context["timezone"]
        or saved["utilities"] != context["utilities"]
    ):
        raise ArchiveError("configuration_changed")
    for key in CORE:
        if abs(Decimal(saved["fields"][key]["value"]) - values[key]) > Decimal("1e-8"):
            raise ArchiveError("archive_total_conflict")
        values[key] = Decimal(saved["fields"][key]["value"])


def history_rows(records):
    """One replacement row per month, without any CE fields."""
    result = {}
    for month, record in records.items():
        fields = record["fields"]
        row = {}
        for key, item in fields.items():
            value = item["value"]
            row[key] = (
                float(value)
                if value is not None and COLUMNS[key] is not None
                else value
            )
        row["archive_status"] = record["status"]
        row["archive_price_source"] = fields["min_net_price_sek_kwh"]["source"]
        row["field_quality"] = {k: v["quality"] for k, v in fields.items()}
        result[month] = row
    return result
