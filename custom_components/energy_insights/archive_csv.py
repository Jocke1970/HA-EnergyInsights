"""HA_Garaget monthly CSV. Preserve the entire original byte prefix."""

import csv
import io
import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime

from .archive_files import ArchiveError

# Both append scripts use the same columns. None marks a date or time.
COLUMNS = {
    "month": None,
    "energy_kwh": 3,
    "cost_gross_sek": 2,
    "cost_net_sek": 2,
    "avg_price_gross_sek_kwh": 4,
    "avg_price_net_sek_kwh": 4,
    "avg_kwh_day": 3,
    "max_day_kwh": 3,
    "max_day_date": None,
    "min_day_kwh": 3,
    "min_day_date": None,
    "peak_power_kw": 3,
    "peak_power_time": None,
    "min_net_price_sek_kwh": 4,
    "min_net_price_hour": None,
    "max_net_price_sek_kwh": 4,
    "max_net_price_hour": None,
    "meter_start_kwh": 3,
    "meter_end_kwh": 3,
}
HEADER = ";".join(COLUMNS)
OPTIONAL = frozenset(key for key in COLUMNS if "_net_price_" in key)
NUMBER = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?")


@dataclass(frozen=True)
class Ledger:
    months: frozenset[str]
    newline: str
    boundary_months: tuple[str, ...]

    def append(self, raw, values):
        if values["month"] in self.months:
            raise ArchiveError("duplicate_month")
        row = []
        for field, places in COLUMNS.items():
            value = values.get(field)
            if value is None:
                if field not in OPTIONAL:
                    raise ArchiveError("incomplete_statistics")
                value = ""
            elif places is not None:
                value = f"{value:.{places}f}"
            row.append(value)
        prefix = "" if raw.endswith(b"\n") else self.newline
        updated = raw + (prefix + ";".join(row) + self.newline).encode()
        verified = parse(updated)
        if values[
            "month"
        ] in verified.boundary_months or verified.months != self.months | {
            values["month"]
        }:
            raise ArchiveError("verification_failed")
        return updated


def _validate(row):
    if len(row) != len(COLUMNS):
        raise ArchiveError("invalid_csv")
    month = row[0]
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", month):
        raise ArchiveError("invalid_month")
    first = date.fromisoformat(month + "-01")
    boundary = False
    for (field, places), value in zip(COLUMNS.items(), row, strict=True):
        # Historic records may have blank prices or zero with a blank timestamp.
        if field == "month" or (not value and field in OPTIONAL):
            continue
        if places is not None:
            if not NUMBER.fullmatch(value):
                raise ArchiveError("invalid_amount")
        else:
            fmt = "%Y-%m-%d" if field.endswith("_date") else "%Y-%m-%d %H:%M"
            parsed = datetime.strptime(value, fmt)
            if parsed.strftime(fmt) != value:
                raise ArchiveError("invalid_timestamp")
            if not value.startswith(month + "-"):
                # Older day queries included the first bucket of the next month.
                if (
                    not field.endswith("_date")
                    or (parsed.date() - first).days
                    != monthrange(first.year, first.month)[1]
                ):
                    raise ArchiveError("invalid_timestamp")
                boundary = True
    return boundary


def parse(raw: bytes) -> Ledger:
    """Reject ambiguous data before publishing a backup or taking ownership."""
    try:
        text = raw.decode("utf-8-sig")
        newline = "\r\n" if "\r\n" in text else "\n"
        stripped = text.replace(newline, "")
        if "\r" in stripped or "\n" in stripped or "\0" in text:
            raise ArchiveError("invalid_csv")
        rows = csv.reader(io.StringIO(text, newline=""), delimiter=";", strict=True)
        if tuple(next(rows, ())) != tuple(COLUMNS):
            raise ArchiveError("unknown_header")
        months = set()
        boundary_months = []
        for row in rows:
            if _validate(row):
                boundary_months.append(row[0])
            if row[0] in months:
                raise ArchiveError("duplicate_month")
            months.add(row[0])
        return Ledger(frozenset(months), newline, tuple(boundary_months))
    except (csv.Error, ValueError) as exc:
        raise ArchiveError("invalid_csv") from exc
