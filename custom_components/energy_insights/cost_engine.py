"""Pure household electricity costs. Ledger amounts are unrounded, excluding VAT."""

from calendar import isleap, monthrange
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .contracts import BillingMode, PriceModel, VariableMode, VatBasis, active_on
from .cost_intervals import Interval, gaps, match_spot, ordered
from .energy_tax import tax_rate
from .tariffs import (
    area_sources,
    compatible_price,
    grid_facts,
    in_season,
    monthly_value,
    price_integral,
    settle,
)

D = Decimal
VAT = D("0.25")
GROSS = 1 + VAT
VARIABLE = ("supply", "markup", "variable_cost", "transfer", "tax")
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


def _fixed(contract, billing, key, day):
    if not billing or not billing.mode:
        return None
    base = net(contract.monthly_fee_sek, contract.vat_basis) if contract else None
    if contract and contract.annual_fee_sek is not None:
        annual = net(contract.annual_fee_sek, contract.vat_basis)
        base = (
            None
            if annual is None
            else annual
            * monthrange(day.year, day.month)[1]
            / (366 if isleap(day.year) else 365)
        )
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


def _demand(grid, billing, history, day):
    """Only explicit agreements are supported. A branch cannot establish site peaks."""
    if billing and billing.mode == BillingMode.SUBMETER:
        if billing.demand_fixed.percent == 0:
            return D(0)
        if billing.demand_fixed.monthly_sek is not None:
            return billing.demand_fixed.monthly_sek / GROSS
        if (
            grid
            and grid.demand_charge_applies
            and billing.demand_fixed.percent is not None
        ):
            site, _, _ = monthly_value(
                history, day, grid.effective_from, "site_demand_gross_sek"
            )
            if site is not None:
                return site / GROSS * billing.demand_fixed.percent / 100
    if grid and (
        grid.demand_charge_applies is False
        or (
            grid.demand_charge_applies
            and billing
            and billing.mode == BillingMode.DIRECT
            and (not in_season(grid, day) or grid.demand_sek_kw == 0)
        )
    ):
        return D(0)
    return None


def fixed_fees(retail, grid, billing, history, day):
    return {
        "retail_fixed": _fixed(retail, billing, "retail_fixed", day),
        "grid_fixed": _fixed(grid, billing, "grid_fixed", day),
        "demand": _demand(grid, billing, history, day),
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
            ),
            history,
            current,
        )
        amount = total(fees.values())
        if amount is None:
            return None
        result += amount
    return result * GROSS / count


def _text(value):
    return str(value) if value is not None else None


def energy_share(billing, missing):
    if not billing or billing.mode is None:
        missing.add("billing.mode")
        return None
    if billing.mode == BillingMode.DIRECT:
        return D(1)
    if billing.measured_energy_share_percent is None:
        missing.add("billing.measured_energy_share_percent")
        return None
    return billing.measured_energy_share_percent / 100


def contract_rate(contract, field, prefix, missing):
    """Normalize a dated retail or grid amount to net SEK."""
    value = getattr(contract, field) if contract else None
    if value is None:
        missing.add(prefix + "." + field)
    elif value and contract.vat_basis is None:
        missing.add(prefix + ".vat_basis")
    return net(value, contract.vat_basis) if contract else None


def monthly_supply_rate(history, day, retail, versions, estimates, missing):
    """Apply a manual energy rate before considering an automatic area mean."""
    value, status, stamp = monthly_value(history, day, retail.effective_from, "sek_kwh")
    if stamp:
        versions["monthly"] = stamp
        if status == "preliminary":
            estimates.add("preliminary_monthly_price")
        if value and retail.vat_basis is None:
            missing.add("retail.vat_basis")
    return net(value, retail.vat_basis), status


def variable_rate(history, day, retail, versions, estimates, missing):
    if not retail:
        return None, None
    mode = retail.variable_mode
    value, status, stamp = monthly_value(
        history,
        day,
        retail.effective_from,
        "variable_sek_kwh",
        carry=mode == VariableMode.LATEST,
    )
    if status:
        versions["variable_cost"] = stamp
        if status.startswith("carried"):
            estimates.add("variable_carried")
        if status.endswith("preliminary"):
            estimates.add("preliminary_variable")
    elif mode in (None, VariableMode.DATED) and retail.variable_sek_kwh is not None:
        value, status = retail.variable_sek_kwh, "dated"
        versions["variable_cost"] = retail.effective_from.isoformat()
    elif mode is None and retail.price_model != PriceModel.MONTHLY_AVERAGE_SPOT:
        # b5 contracts bundle this component into their existing rates.
        return D(0), None
    else:
        missing.add("retail.variable_sek_kwh")
    if value and not retail.vat_basis:
        missing.add("retail.vat_basis")
    return net(value, retail.vat_basis), status


def _spot_cost(source, energy, prices, covered, measured, saved, reuse):
    """Retain raw sensor amounts before VAT normalization and allocation."""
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


def calculate_day(
    history,
    day: date,
    tz,
    energy,
    prices,
    *,
    until=None,
    saved=None,
    cached_areas=None,
    unchanged_legacy_grid=False,
    variable_only=False,
):
    """Calculate one local day through an exclusive UTC cutoff. Use only explicit pricing policies."""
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
    if retail and retail.price_model in (
        PriceModel.SPOT,
        PriceModel.MONTHLY_AVERAGE_SPOT,
    ):
        versions["vat_basis"] = retail.vat_basis or "unknown"
        versions["price_vat_basis"] = retail.sensor_basis or "unknown"
    share = energy_share(billing, missing)
    billed = product(measured, share)
    monthly = fixed_fees(retail, grid, billing, history, day)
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

    for key, contract in (("retail", retail), ("grid", grid)):
        if (
            contract
            and contract.monthly_fee_sek is None
            and contract.annual_fee_sek is None
            and monthly[key + "_fixed"] is None
        ):
            missing.add(key + ".monthly_fee_sek")
        if (
            contract
            and (contract.monthly_fee_sek or contract.annual_fee_sek)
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
    base = contract_rate(grid, "transfer_sek_kwh", "grid", missing)
    amounts["transfer"] = product(billed, base)
    extra = {}
    if covered != end - start:
        extra["energy_gaps"] = gaps(energy, start, end)
    demand = bool(
        not variable_only
        and grid
        and grid.demand_charge_applies
        and billing
        and billing.mode == BillingMode.DIRECT
        and monthly["demand"] is None
    )
    if grid and (demand or grid.window_transfer_sek_kwh is not None):
        # A later invoice may arrive after Recorder has purged fine readings.
        # Retain exact window/peak facts only for the same meter day and grid terms.
        # A correction can change the window while keeping the same start date.
        profile = [
            grid.window_start,
            grid.window_end,
            grid.active_months,
            grid.weekdays_only,
            grid.excluded_dates,
            grid.interval_minutes,
            grid.peak_count,
            grid.one_peak_per_day,
        ]
        extra["grid_profile"] = profile
        prior_facts = (saved or {}).get("grid_facts")
        interval_issues = set()
        facts = grid_facts(
            grid,
            day,
            tz,
            start,
            end,
            energy,
            demand=demand,
            missing=missing,
            issues=interval_issues,
        )
        if (
            prior_facts
            and (reuse or interval_issues)
            and saved["energy_seconds"] == end - start
            and saved["seconds"] == end - start
            and D(saved["measured"]) == measured
            and saved["versions"].get("grid") == versions["grid"]
            and (
                saved.get("grid_profile") == profile
                or ("grid_profile" not in saved and unchanged_legacy_grid)
            )
            and not {"transfer_interval", "demand_interval"}.intersection(
                saved["issues"]
            )
            and (not demand or "peaks" in prior_facts)
        ):
            facts = prior_facts
        else:
            quality.update(interval_issues)
        if facts is not None:
            extra["grid_facts"] = facts
            if grid.window_transfer_sek_kwh is not None and measured is not None:
                inside = D(facts["inside"])
                window = contract_rate(grid, "window_transfer_sek_kwh", "grid", missing)
                amounts["transfer"] = product(
                    total([product(inside, window), product(measured - inside, base)]),
                    share,
                )
            if "transfer_interval" in quality:
                amounts["transfer"] = None
            if demand:
                charge = contract_rate(grid, "demand_sek_kw", "grid", missing)
                if charge is not None and "peaks" in facts:
                    missing.discard("demand")
                    extra["peak_terms"] = {
                        "count": grid.peak_count,
                        "net_rate": str(charge),
                    }
    if (
        grid
        and grid.demand_charge_applies
        and billing
        and billing.mode == BillingMode.SUBMETER
        and billing.demand_fixed.percent
    ):
        _, _, stamp = monthly_value(
            history, day, grid.effective_from, "site_demand_gross_sek"
        )
        if stamp:
            versions["site_demand"] = stamp
        else:
            missing.add("monthly.site_demand_gross_sek")
    variable, variable_status = variable_rate(
        history, day, retail, versions, estimates, missing
    )
    amounts["variable_cost"] = product(billed, variable)
    if variable_status:
        extra["variable_cost_source"] = variable_status
    amounts["markup"] = product(
        billed, contract_rate(retail, "markup_sek_kwh", "retail", missing)
    )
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
    # Raw service facts are net. Recorder facts retain the sensor's VAT basis.
    for source in area_sources(history, day):
        integral = (cached_areas or {}).get(source)
        if not integral or not compatible_price(history, day, source, integral):
            integral = price_integral(prices.get(source, ()), start, end)
        prior = (saved or {}).get("areas", {}).get(source)
        if (
            prior
            and (cached_areas is None or not prior.get("origin"))
            and compatible_price(history, day, source, prior)
            and prior["seconds"] == end - start
            and integral["seconds"] < end - start
        ):
            integral = prior
        extra.setdefault("areas", {})[source] = integral
    if not retail or retail.price_model is None:
        missing.add("retail.price_model")
    elif retail.price_model == PriceModel.FIXED:
        supply = product(
            billed, contract_rate(retail, "fixed_price_sek_kwh", "retail", missing)
        )
    elif retail.price_model in (
        PriceModel.MONTHLY_VARIABLE,
        PriceModel.MONTHLY_AVERAGE_SPOT,
    ):
        value, rate_status = monthly_supply_rate(
            history, day, retail, versions, estimates, missing
        )
        if rate_status:
            supply = product(billed, value)
        elif retail.price_model == PriceModel.MONTHLY_VARIABLE:
            missing.add("monthly.rate")
        elif not retail.price_entity:
            missing.add("retail.price_entity")
        else:
            if retail.sensor_basis is None:
                missing.add("retail.price_vat_basis")
            else:
                extra["average_divisor"] = str(
                    GROSS if retail.sensor_basis == VatBasis.INCLUDED else 1
                )
            versions["spot_source"] = retail.price_entity
            extra["average_source"] = retail.price_entity
            extra["average_origin"] = extra["areas"][retail.price_entity].get(
                "origin", "recorder"
            )
            estimates.add("monthly_average_spot")
            rate_status = "automatic"
    else:
        if not retail.price_entity:
            missing.add("retail.price_entity")
        if retail.sensor_basis is None:
            missing.add("retail.price_vat_basis")
        cost, matched, estimated, spot = _spot_cost(
            retail.price_entity, energy, prices, covered, measured, saved, reuse
        )
        if retail.price_entity:
            evidence = price_integral(prices.get(retail.price_entity, ()), start, end)
            if (
                saved
                and spot
                and spot is saved.get("spot")
                and saved.get("spot_coverage")
            ):
                evidence = saved["spot_coverage"]
            extra["spot_coverage"] = {
                "seconds": evidence["seconds"],
                "gaps": evidence.get("gaps", []),
            }
        if matched != covered and share != 0:
            quality.add("price_gap")
        else:
            supply = product(net(cost, retail.sensor_basis), share)
        if estimated:
            estimates.add("spot_interval")
    amounts["supply"] = supply
    if supply is None and "price_gap" not in quality and "average_source" not in extra:
        matched = 0
    # Keep partial inputs and independently known fees. Never label partial use a total.
    if covered != end - start:
        for key in VARIABLE:
            amounts[key] = None
    return {
        **extra,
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
        "retail": subtotal(("supply", "markup", "variable_cost", "retail_fixed")),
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
    """Preserve the public financial report used by the dashboard and ledger."""
    report, _, _ = settle_costs(
        days, full_month_fixed=full_month_fixed, forecast_days=forecast_days
    )
    return report


def settle_costs(days, *, full_month_fixed=None, forecast_days=None):
    """Return the report plus unrounded net rates for the independent sensors."""
    if not days or len({d["day"] for d in days}) != len(days):
        raise ValueError("Expected unique ledger dates")
    days, means, peaks = settle(days)

    def component(row, key):
        if key == "variable_cost" and key not in row["net"]:
            return D(0)  # b5 ledger
        return _read(row["net"][key])

    parts = {key: total(component(d, key) for d in days) for key in VARIABLE + FIXED}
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
        accrued = sum(component(d, k) for d in completed for k in VARIABLE)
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
    report = {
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
        "area_price_sources": sorted(
            {
                fact.get("origin", "recorder")
                for r in days
                for fact in r.get("areas", {}).values()
                if fact.get("seconds")
            }
        ),
        "monthly_average_net_sek_kwh": {
            k: _amount(v, "0.000001") for k, v in means.items()
        },
        "demand_kw": {k: _amount(v, "0.000001") for k, v in peaks.items()},
        "variable_cost_sources": sorted(
            {r["variable_cost_source"] for r in days if r.get("variable_cost_source")}
        ),
        "monthly_rate_status": sorted(
            {d["monthly_rate_status"] for d in days if d["monthly_rate_status"]}
        ),
        "tariff_versions": sorted(
            {f"{key}:{value}" for d in days for key, value in d["versions"].items()}
        ),
    }
    # Billing shares already entered each component on its effective date.
    # Appliances report metered kWh, while the card reports per billed kWh.
    manual = sum((D(row.get("manual_kwh", "0")) for row in days), D(0))
    denominator = measured
    if manual:
        # Re-settle the same dated facts without the overlay. Include neither
        # duplicated fixed fees nor a second allocation of demand charges.
        baseline, _, _ = settle([row.get("manual_base", row) for row in days])
        old_variable = total(component(row, k) for row in baseline for k in VARIABLE)
        denominator = measured + manual if measured is not None else None
        report.update(
            manual_kwh=_amount(manual, "0.000001"),
            corrected_kwh=_amount(denominator, "0.000001"),
            correction_gross_sek=_amount((variable - old_variable) * GROSS)
            if gross is not None and old_variable is not None
            else None,
        )
    rate = variable / denominator if denominator and variable is not None else None
    return report, rate, means
