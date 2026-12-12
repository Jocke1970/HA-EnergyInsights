"""Lossless append to a reviewed CSV layout. Never reserialize earlier rows."""

import csv
import io
import re
from dataclasses import dataclass
from datetime import date

from .archive_files import ArchiveError


@dataclass(frozen=True)
class Layout:
    header: tuple[str, ...]
    fields: tuple[str, ...]
    places: tuple[int | None, ...]
    delimiter: str
    decimal: str

    @classmethod
    def from_dict(cls, data):
        """Require an explicit, one-to-one description of every header column."""
        try:
            if set(data) != {
                "header",
                "fields",
                "places",
                "delimiter",
                "decimal",
            } or any(
                not isinstance(data[key], list)
                for key in ("header", "fields", "places")
            ):
                raise ArchiveError("invalid_layout")
            layout = cls(
                tuple(data["header"]),
                tuple(data["fields"]),
                tuple(data["places"]),
                data["delimiter"],
                data["decimal"],
            )
            n = len(layout.header)
            if (
                not 2 <= n <= 6
                or n != len(set(layout.header))
                or any(
                    not isinstance(item, str) or not item.strip()
                    for item in layout.header
                )
                or len(layout.fields) != n
                or len(set(layout.fields)) != n
                or len(layout.places) != n
                or "month" not in layout.fields
                or not set(layout.fields)
                <= {
                    "month",
                    "energy_kwh",
                    "cost_gross_sek",
                    "cost_net_sek",
                    "avg_price_net_sek_kwh",
                    "avg_price_gross_sek_kwh",
                }
                or layout.delimiter not in (";", ",", "\t")
                or layout.decimal not in (".", ",")
                or layout.delimiter == layout.decimal
                or any(
                    (
                        p is not None
                        if k == "month"
                        else type(p) is not int or not 0 <= p <= 8
                    )
                    for k, p in zip(layout.fields, layout.places, strict=True)
                )
            ):
                raise ArchiveError("invalid_layout")
            return layout
        except (KeyError, TypeError) as exc:
            raise ArchiveError("invalid_layout") from exc


@dataclass(frozen=True)
class Ledger:
    layout: Layout
    months: frozenset[str]
    newline: str

    def append(self, raw, values):
        if values["month"] in self.months:
            raise ArchiveError("duplicate_month")
        row = []
        for field, places in zip(self.layout.fields, self.layout.places, strict=True):
            value = values.get(field)
            if value is None:
                raise ArchiveError("incomplete_statistics")
            if places is not None:
                value = f"{value:.{places}f}".replace(".", self.layout.decimal)
            row.append(value)
        output = io.StringIO(newline="")
        if not raw.endswith(b"\n"):
            output.write(self.newline)
        csv.writer(
            output, delimiter=self.layout.delimiter, lineterminator=self.newline
        ).writerow(row)
        updated = raw + output.getvalue().encode("utf-8")
        if parse(updated, self.layout).months != self.months | {values["month"]}:
            raise ArchiveError("verification_failed")
        return updated


def parse(raw: bytes, layout: Layout) -> Ledger:
    """Reject ambiguous data before publishing a backup or taking ownership."""
    try:
        text = raw.decode("utf-8-sig")
        newline = "\r\n" if "\r\n" in text else "\n"
        stripped = text.replace(newline, "")
        if "\r" in stripped or "\n" in stripped or "\0" in text:
            raise ArchiveError("invalid_csv")
        rows = csv.reader(
            io.StringIO(text, newline=""), delimiter=layout.delimiter, strict=True
        )
        if tuple(next(rows, ())) != layout.header:
            raise ArchiveError("unknown_header")
        months = set()
        numeric = re.compile(
            r"[+-]?[0-9]+(?:" + re.escape(layout.decimal) + r"[0-9]+)?"
        )
        for row in rows:
            if len(row) != len(layout.fields):
                raise ArchiveError("invalid_csv")
            for key, value in zip(layout.fields, row, strict=True):
                if key == "month":
                    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", value):
                        raise ArchiveError("invalid_month")
                    date.fromisoformat(value + "-01")
                    if value in months:
                        raise ArchiveError("duplicate_month")
                    months.add(value)
                elif not numeric.fullmatch(value):
                    raise ArchiveError("invalid_amount")
        return Ledger(layout, frozenset(months), newline)
    except (csv.Error, ValueError) as exc:
        raise ArchiveError("invalid_csv") from exc
