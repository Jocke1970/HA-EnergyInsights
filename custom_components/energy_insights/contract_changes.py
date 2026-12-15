"""Form round trips and calendar dependencies of dated contract corrections."""

from dataclasses import asdict
from datetime import date, timedelta
from decimal import Decimal

from .contracts import ALLOCATIONS, TaxMode, VariableMode, active_on
from .tariffs import monthly_value


def form_values(record):
    """Match the selectors' wire values, including zero and explicit No."""
    values = {}

    def add(key, value):
        if isinstance(value, dict):
            for part, amount in value.items():
                add(f"{key}_{part}", amount)
        elif isinstance(value, bool):
            values[key] = "yes" if value else "no"
        elif isinstance(value, Decimal):
            values[key] = format(value, "f")
        elif value is not None:
            values[key] = str(value)

    for key, value in asdict(record).items():
        add(key, value)
    return values


def merge_fields(record, submitted):
    """Keep omitted inputs. Explicit empty text clears an optional field."""
    original = form_values(record)
    values = original | submitted
    # HA may omit the old field when switching between mutually exclusive
    # units. Two explicitly supplied amounts still fail model validation.
    for left, right in [
        ("monthly_fee_sek", "annual_fee_sek"),
        *((f"{key}_percent", f"{key}_monthly_sek") for key in ALLOCATIONS),
    ]:
        if submitted.get(left) and right not in submitted:
            values.pop(right, None)
        elif submitted.get(right) and left not in submitted:
            values.pop(left, None)
    # Hidden dependent amounts must not invalidate a change of model.
    for field, mode, amount in (
        ("price_model", "fixed", "fixed_price_sek_kwh"),
        ("tax_mode", "manual", "tax_sek_kwh"),
        ("variable_mode", "dated", "variable_sek_kwh"),
    ):
        if (
            field in submitted
            and values[field] != original.get(field)
            and values[field] != mode
        ):
            values.pop(amount, None)
    return values


def _months(first, last):
    month = first.replace(day=1)
    while month <= last:
        yield month
        if month.year == last.year and month.month == last.month:
            break
        month = date(month.year + month.month // 12, month.month % 12 + 1, 1)


def affected_months(before, after, name, start, today):
    """Return all elapsed months affected, including partial boundary months."""
    if start > today:
        return []
    last = today
    if name != "monthly":
        for row in getattr(after, name):
            if row.effective_from > start:
                last = min(last, row.effective_from - timedelta(days=1))
        if name == "tax" and all(
            (terms := active_on(h.tax, start)) and terms.tax_mode == TaxMode.MANUAL
            for h in (before, after)
        ):
            # Manual rates expire even without a later schedule entry.
            last = min(last, date(start.year, 12, 31))
        return [d.isoformat()[:7] for d in _months(start, last)]

    # Other monthly components expire at month end. For last-known fees
    # compare the selected value, provenance and date on each subsequent
    # first. A replacement later that month still leaves earlier days affected.
    months = []
    for month in _months(start, last):
        if month > start:
            retail = active_on(after.retail, month)
            if not retail or retail.variable_mode != VariableMode.LATEST:
                break

            args = (month, retail.effective_from, "variable_sek_kwh")
            if monthly_value(before, *args, carry=True) == monthly_value(
                after, *args, carry=True
            ):
                break
        months.append(month.isoformat()[:7])
    return months
