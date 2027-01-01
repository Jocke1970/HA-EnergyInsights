"""Small, read-only views of dated agreements and stored CE days."""

from calendar import monthrange
from collections import defaultdict
from datetime import date

from .contracts import ContractHistory, PriceModel, active_on
from .cost_engine import bounds, summarize
from .manual_energy import corrected_day


def contract_details(history, day):
    """Use terms at the selected period's last local date, never today's by default."""
    retail = active_on(history.retail, day)
    grid = active_on(history.grid, day)
    billing = active_on(history.billing, day)
    details = {
        "retail_provider": retail.provider if retail else None,
        "price_model": retail.price_model if retail else None,
        "grid_provider": grid.provider if grid else None,
        "fuse_ampere": grid.fuse_ampere if grid else None,
        "billing_mode": billing.mode if billing else None,
    }
    if retail:
        details["vat_basis"] = retail.vat_basis
        if retail.price_model in (PriceModel.SPOT, PriceModel.MONTHLY_AVERAGE_SPOT):
            details["price_vat_basis"] = retail.sensor_basis
            details["price_vat_inherited"] = retail.price_vat_basis is None
    if any(v is not None for v in details.values()):
        return {"as_of": day.isoformat(), **details}
    return None


def month_summary(month, rows, expected_days, seconds, *, summary=None):
    """Never claim a complete month for a partial ledger, even if each day is exact."""
    valid = (
        len(rows) == expected_days and sum(row["seconds"] for row in rows) == seconds
    )
    if not valid:
        return {
            "month": month,
            "status": "incomplete",
            "stored_days": len(rows),
            "expected_days": expected_days,
            "energy_coverage_percent": round(
                100 * sum(r["energy_seconds"] for r in rows) / seconds, 2
            ),
            "coverage_percent": round(
                100 * sum(r["matched_seconds"] for r in rows) / seconds, 2
            ),
        }
    if summary is None:
        summary = summarize(rows)
    item = {
        key: summary[key]
        for key in ("status", "coverage_percent", "energy_coverage_percent")
    }
    item["month"] = month
    if summary["total_sek"] is not None:
        gross = summary["breakdown"]["gross"]
        item.update(
            retail=gross["retail"],
            grid=gross["grid"],
            tax=gross["items"]["tax"],
            total=gross["total"],
            average=gross["average"],
        )
    return item


def archived_months(
    records, revisions, tz, current_month, history_start, corrections=(), terms=None
):
    """Group once per ledger change. Ignore superseded revisions and open months."""
    months = defaultdict(list)
    if corrections:
        history = ContractHistory.from_dict(terms) if terms else ContractHistory()
    for key, row in records.items():
        stamp = row["day"]
        month = stamp[:7]
        if not history_start <= month < current_month or not row["closed"]:
            continue
        if key == f"{stamp}@{revisions.get(month, 0)}":
            months[month].append(
                corrected_day(row, corrections, history, tz) if corrections else row
            )
    # Do not revert to an old total while a correction has no saved days.
    for month in revisions:
        if history_start <= month < current_month:
            months.setdefault(month, [])
    result = []
    for month, rows in sorted(months.items()):
        first = date.fromisoformat(month + "-01")
        count = monthrange(first.year, first.month)[1]
        seconds = bounds(first.replace(day=count), tz)[1] - bounds(first, tz)[0]
        result.append(month_summary(month, rows, count, seconds))
    return result
