"""Pure household electricity costs. Ledger amounts are unrounded, excluding VAT."""

from calendar import monthrange
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .contracts import BillingMode, PriceModel, VatBasis, active_on
from .cost_intervals import Interval, match_spot, ordered
from .energy_tax import tax_rate

D = Decimal
VAT = D("0.25")
GROSS = 1 + VAT
VARIABLE = ("supply", "markup", "transfer", "tax")
FIXED = ("retail_fixed", "grid_fixed", "demand")


def net(value, basis):
    if value is None or value == 0:
        return value
    if basis is None:
        return None
    return value / GROSS if basis == VatBasis.INCLUDED else value


def product(amount, rate):
    if amount == 0 or rate == 0:
        return D(0)
    return None if amount is None or rate is None else amount * rate


def total(values):
    result = D(0)
    for value in values:
        if value is None:
            return None
        result += value
    return result


def bounds(day, tz):
    """UTC timestamps for a local calendar day, including 23/25 hour days."""
    return tuple(
        int(datetime.combine(d, datetime.min.time(), tz).timestamp())
        for d in (day, day + timedelta(days=1))
    )


def _fixed(contract, billing, key):
    if not billing or not billing.mode:
        return None
    base = net(contract.monthly_fee_sek, contract.vat_basis) if contract else None
    if billing.mode == BillingMode.DIRECT:
        return base
    allocation = getattr(billing, key)
    if allocation.monthly_sek is not None:
        # An agreed payment is the actual gross amount payable by the tenant.
        return allocation.monthly_sek / GROSS
    if allocation.percent == 0:
        return D(0)
    if allocation.percent is None or base is None:
        return None
    return base * allocation.percent / 100


def _demand(grid, billing):
    """Only explicit agreements are supported. A branch cannot establish site peaks."""
    if billing and billing.mode == BillingMode.SUBMETER:
        if billing.demand_fixed.percent == 0:
            return D(0)
        if billing.demand_fixed.monthly_sek is not None:
            return billing.demand_fixed.monthly_sek / GROSS
    return D(0) if grid and grid.demand_charge_applies is False else None


def fixed_fees(retail, grid, billing):
    return {
        "retail_fixed": _fixed(retail, billing, "retail_fixed"),
        "grid_fixed": _fixed(grid, billing, "grid_fixed"),
        "demand": _demand(grid, billing),
    }


def month_fees(history, day):
    """Project scheduled gross fixed fees, including future changes this month."""
    count = monthrange(day.year, day.month)[1]
    result = D(0)
    for index in range(1, count + 1):
        current = day.replace(day=index)
        fees = fixed_fees(
            *(
                active_on(rows, current)
                for rows in (history.retail, history.grid, history.billing)
            )
        )
        amount = total(fees.values())
        if amount is None:
            return None
        result += amount
    return result * GROSS / count


def _text(value):
    return str(value) if value is not None else None


def _energy_share(billing, missing):
    if not billing or billing.mode is None:
        missing.add("billing.mode")
        return None
    if billing.mode == BillingMode.DIRECT:
        return D(1)
    if billing.measured_energy_share_percent is None:
        missing.add("billing.measured_energy_share_percent")
        return None
    return billing.measured_energy_share_percent / 100


def _monthly_rate(history, day, retail, versions):
    row = active_on(history.monthly, day)
    if row and row.effective_from >= max(day.replace(day=1), retail.effective_from):
        versions["monthly"] = row.effective_from.isoformat()
        if row.invoiced_sek_kwh is not None:
            return row.invoiced_sek_kwh, "invoiced"
        if row.preliminary_sek_kwh is not None:
            return row.preliminary_sek_kwh, "preliminary"
    return None, None


def _spot_cost(source, energy, prices, covered, measured, saved, reuse):
    """Retain the weighted amount before allocation if fine data expires."""
    cost, matched, estimated = match_spot(energy, ordered(prices.get(source, ())))
    prior = saved.get("spot") if saved else None
    if (
        prior
        and prior["source"] == source
        and D(saved["measured"]) == measured
        and saved["seconds"] == covered
        and (reuse or matched < covered or (estimated and not prior["estimated"]))
    ):
        return D(prior["amount"]), covered, prior["estimated"], prior
    spot = None
    if covered and matched == covered and source:
        spot = {"source": source, "amount": str(cost), "estimated": estimated}
    return cost, matched, estimated, spot


def calculate_day(history, day: date, tz, energy, prices, *, until=None, saved=None):
    """Calculate one local day through an exclusive UTC cutoff. No carry-forward."""
    start, stop = bounds(day, tz)
    end = min(stop, until) if until is not None else stop
    if end <= start:
        raise ValueError("Empty calculation period")
    energy = ordered(energy)
    if any(i.start < start or i.end > end or i.value < 0 for i in energy):
        raise ValueError("Expected non-negative increments within the day")
    covered = sum(i.end - i.start for i in energy)
    # A retained daily reading can outlive short-term Recorder statistics.
    reuse = (
        saved
        and saved["closed"]
        and saved["energy_seconds"] == end - start
        and saved["seconds"] == end - start
        and covered < end - start
    )
    if reuse:
        energy = [
            Interval(
                start, end, D(saved["measured"]), "energy_split" in saved["estimates"]
            )
        ]
        covered = end - start
    measured = sum((i.value for i in energy), D(0)) if energy else None
    missing, quality, estimates = set(), set(), set()
    if covered != end - start:
        quality.add("energy_gap")
    if any(i.estimated for i in energy):
        estimates.add("energy_split")
    versions = {}

    def lookup(key):
        row = active_on(getattr(history, key), day)
        if row:
            versions[key] = row.effective_from.isoformat()
        return row

    retail, grid, billing, tax = (
        lookup(key) for key in ("retail", "grid", "billing", "tax")
    )
    share = _energy_share(billing, missing)
    billed = product(measured, share)
    monthly = fixed_fees(retail, grid, billing)
    count = monthrange(day.year, day.month)[1]
    amounts = {}
    for key, amount in monthly.items():
        amounts[key] = None if amount is None else amount / count
        if amount is None:
            missing.add(key)
    if not grid:
        missing.add("grid")
    if not retail:
        missing.add("retail")

    def rate(contract, field, prefix):
        value = getattr(contract, field) if contract else None
        if value is None:
            missing.add(prefix + "." + field)
        elif value and contract.vat_basis is None:
            missing.add(prefix + ".vat_basis")
        return net(value, contract.vat_basis) if contract else None

    for key, contract in (("retail", retail), ("grid", grid)):
        if (
            contract
            and contract.monthly_fee_sek is None
            and monthly[key + "_fixed"] is None
        ):
            missing.add(key + ".monthly_fee_sek")
        if (
            contract
            and contract.monthly_fee_sek
            and contract.vat_basis is None
            and monthly[key + "_fixed"] is None
        ):
            missing.add(key + ".vat_basis")
        if (
            billing
            and billing.mode == BillingMode.SUBMETER
            and monthly[key + "_fixed"] is None
        ):
            allocation = getattr(billing, key + "_fixed")
            if allocation.percent is None:
                missing.add("billing." + key + "_fixed")
    amounts["transfer"] = product(billed, rate(grid, "transfer_sek_kwh", "grid"))
    amounts["markup"] = product(billed, rate(retail, "markup_sek_kwh", "retail"))
    tax_value = tax_rate(day, tax)
    if tax_value is None:
        missing.add(
            "tax.tax_mode" if not tax or not tax.tax_mode else f"tax.rate.{day.year}"
        )
    else:
        versions["tax_rate"] = f"{tax.tax_mode.value}:{day.year}:{tax_value}"
    amounts["tax"] = product(billed, tax_value)
    matched = covered
    supply = None
    spot = None
    rate_status = None
    if not retail or retail.price_model is None:
        missing.add("retail.price_model")
    elif retail.price_model == PriceModel.FIXED:
        supply = product(billed, rate(retail, "fixed_price_sek_kwh", "retail"))
    elif retail.price_model == PriceModel.MONTHLY_VARIABLE:
        value, rate_status = _monthly_rate(history, day, retail, versions)
        if rate_status == "preliminary":
            estimates.add("preliminary_monthly_price")
        if value is None:
            missing.add("monthly.rate")
        elif value and retail.vat_basis is None:
            missing.add("retail.vat_basis")
        supply = product(billed, net(value, retail.vat_basis))
    else:
        if not retail.price_entity:
            missing.add("retail.price_entity")
        if retail.vat_basis is None:
            missing.add("retail.vat_basis")
        cost, matched, estimated, spot = _spot_cost(
            retail.price_entity, energy, prices, covered, measured, saved, reuse
        )
        if matched != covered and share != 0:
            quality.add("price_gap")
        else:
            supply = product(net(cost, retail.vat_basis), share)
        if estimated:
            estimates.add("spot_interval")
    amounts["supply"] = supply
    if supply is None and "price_gap" not in quality:
        matched = 0
    # Keep partial inputs and independently known fees. Never label partial use a total.
    if covered != end - start:
        for key in VARIABLE:
            amounts[key] = None
    return {
        "spot": spot,
        "day": day.isoformat(),
        "seconds": end - start,
        "energy_seconds": covered,
        "matched_seconds": matched,
        "closed": end == stop,
        "measured": _text(measured),
        "billed": _text(billed),
        "net": {key: _text(value) for key, value in amounts.items()},
        "missing": sorted(missing),
        "issues": sorted(quality),
        "estimates": sorted(estimates),
        "versions": versions,
        "monthly_rate_status": rate_status,
    }


def _amount(value, places="0.01"):
    if value is None:
        return None
    return float(value.quantize(D(places), rounding=ROUND_HALF_UP) or 0)


def _read(value):
    return None if value is None else D(value)


def _display_amounts(parts, billed, factor, total_sek):
    """Balance whole öre against the rounded total, even for signed discounts."""
    raw = {k: v * factor for k, v in parts.items() if v is not None}
    rounded = {k: v.quantize(D("0.01"), rounding=ROUND_HALF_UP) for k, v in raw.items()}
    if total_sek is not None:
        target = total_sek.quantize(D("0.01"), rounding=ROUND_HALF_UP)
        delta = int((target - sum(rounded.values())) * 100)
        direction = D("0.01") if delta > 0 else D("-0.01")
        order = sorted(raw, key=lambda k: raw[k] - rounded[k], reverse=delta > 0)
        for key in order[: abs(delta)]:
            rounded[key] += direction

    def subtotal(keys):
        return _amount(total(rounded.get(k) for k in keys))

    grid = ("transfer", "grid_fixed", "demand")
    variable = total(parts[k] for k in VARIABLE)
    return {
        "items": {k: _amount(rounded.get(k)) for k in parts},
        "retail": subtotal(("supply", "markup", "retail_fixed")),
        "grid": subtotal(grid),
        "grid_with_tax": subtotal((*grid, "tax")),
        "fixed": subtotal(FIXED),
        "variable": subtotal(VARIABLE),
        "total": _amount(total_sek),
        "average": _amount(total_sek / billed, "0.000001")
        if billed and total_sek is not None
        else None,
        "marginal": _amount(variable * factor / billed, "0.000001")
        if billed and variable is not None
        else None,
    }


def summarize(days, *, full_month_fixed=None, forecast_days=None):
    """Aggregate before rounding. Components are net unless explicitly labelled gross."""
    if not days or len({d["day"] for d in days}) != len(days):
        raise ValueError("Expected unique ledger dates")
    parts = {key: total(_read(d["net"][key]) for d in days) for key in VARIABLE + FIXED}
    measured = (
        sum((D(d["measured"]) for d in days if d["measured"] is not None), D(0))
        if any(d["measured"] is not None for d in days)
        else None
    )
    billed = total(_read(d["billed"]) for d in days)

    def union(key):
        return sorted({v for d in days for v in d[key]})

    missing, issues, estimates = union("missing"), union("issues"), union("estimates")
    fixed = total(parts[k] for k in FIXED)
    variable = total(parts[k] for k in VARIABLE)
    net_total = total([fixed, variable]) if not missing and not issues else None
    gross = product(net_total, GROSS)
    status = (
        "incomplete" if gross is None else "estimated" if estimates else "calculated"
    )
    seconds = sum(d["seconds"] for d in days)

    def coverage(key):
        return _amount(D(sum(d[key] for d in days)) * 100 / seconds)

    forecast = None
    completed = [d for d in days if d["closed"]]
    if (
        forecast_days
        and completed
        and full_month_fixed is not None
        and gross is not None
    ):
        accrued = sum(D(d["net"][k]) for d in completed for k in VARIABLE)
        forecast = full_month_fixed + GROSS * accrued * forecast_days / len(completed)
    inclusive = _display_amounts(parts, billed, GROSS, gross)
    exclusive = _display_amounts(parts, billed, D(1), net_total)
    # Display VAT as the exact difference between the two displayed totals.
    vat = (
        None
        if gross is None
        else gross.quantize(D("0.01"), rounding=ROUND_HALF_UP)
        - net_total.quantize(D("0.01"), rounding=ROUND_HALF_UP)
    )
    return {
        "breakdown": {"gross": inclusive, "net": exclusive},
        "status": status,
        "vat_percent": int(VAT * 100),
        "currency": "SEK",
        "total_sek": inclusive["total"],
        "retail_net_sek": exclusive["retail"],
        "grid_net_sek": exclusive["grid"],
        "energy_tax_sek": exclusive["items"]["tax"],
        "vat_sek": _amount(vat),
        "components_net_sek": exclusive["items"],
        "fixed_gross_sek": inclusive["fixed"],
        "variable_gross_sek": inclusive["variable"],
        "full_month_fixed_gross_sek": _amount(full_month_fixed),
        "measured_kwh": _amount(measured, "0.000001"),
        "billed_kwh": _amount(billed, "0.000001"),
        "average_sek_kwh": inclusive["average"],
        "marginal_sek_kwh": inclusive["marginal"],
        "forecast_month_sek": _amount(forecast),
        "forecast_status": "estimated" if forecast is not None else None,
        "forecast_completed_days": len(completed) if forecast_days else None,
        "energy_coverage_percent": coverage("energy_seconds"),
        "coverage_percent": coverage("matched_seconds"),
        "missing": missing,
        "issues": issues,
        "estimates": estimates,
        "monthly_rate_status": sorted(
            {d["monthly_rate_status"] for d in days if d["monthly_rate_status"]}
        ),
        "tariff_versions": sorted(
            {f"{key}:{value}" for d in days for key, value in d["versions"].items()}
        ),
    }
