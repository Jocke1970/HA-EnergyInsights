"""Current tariff and month-to-date sensor values, independent of dashboard selection."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .contracts import PriceModel, active_on
from .cost_engine import (
    GROSS,
    contract_rate,
    energy_share,
    month_fees,
    monthly_supply_rate,
    net,
    settle_costs,
    total,
    variable_rate,
)
from .cost_intervals import number, price_factor
from .energy_tax import tax_rate
from .tariffs import in_window


@dataclass(frozen=True, slots=True)
class Reading:
    value: Decimal | float | None
    attributes: dict[str, Any]


def _price(value):
    return (
        value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        if value is not None
        else None
    )


@dataclass(frozen=True, slots=True)
class LiveMonth:
    """One transient settlement for all sensors. Never persist a rounded rate."""

    month: str
    calculated_at: str
    as_of: str
    report: dict
    net_rate: Decimal | None
    area_means: dict[str, Decimal]
    models: list[str]
    price_coverage: dict[str, float]
    revision: int
    recovered_kwh: Decimal

    @classmethod
    def from_days(cls, history, days, now, cutoff, *, revision=0):
        first = now.date().replace(day=1)
        report, rate, means = settle_costs(
            days,
            full_month_fixed=month_fees(history, first),
            forecast_days=monthrange(first.year, first.month)[1],
        )
        if "manual_kwh" in report and report["issues"]:
            rate = None
        expected, covered = {}, {}
        models = set()
        recovered = Decimal(0)
        for row in days:
            for note in row.get("energy_recovery", ()):
                recovered += Decimal(note["allocated_kwh"])
            day = datetime.fromisoformat(row["day"]).date()
            # A zero-valued component can be known even when its multiplier
            # is unknown. A meter rate still needs a defined billing share.
            if row["billed"] is None:
                rate = None
            # An incomplete transfer window leaves a regular charge in the
            # partial bill. It cannot establish the variable price.
            if "grid.window" in row["missing"]:
                grid = active_on(history.grid, day)
                if grid and grid.window_transfer_sek_kwh is not None:
                    rate = None
            retail = active_on(history.retail, day)
            if retail and retail.price_model:
                models.add(retail.price_model.value)
            facts = dict(row.get("areas", {}))
            if spot := row.get("spot_coverage"):
                facts["spot"] = spot
            for source, fact in facts.items():
                expected[source] = expected.get(source, 0) + row["seconds"]
                covered[source] = covered.get(source, 0) + fact["seconds"]
        return cls(
            first.isoformat()[:7],
            now.isoformat(),
            datetime.fromtimestamp(cutoff, now.tzinfo).isoformat(),
            report,
            rate,
            means,
            sorted(models),
            {
                key: round(100 * covered[key] / seconds, 2)
                for key, seconds in expected.items()
            },
            revision,
            recovered,
        )

    def reading(self, key):
        data = self.report
        attrs = {
            "month": self.month,
            "revision": self.revision,
            "recovered_kwh": str(self.recovered_kwh),
            "as_of": self.as_of,
            "calculated_at": self.calculated_at,
            "price_models": self.models,
            "price_coverage_percent": self.price_coverage,
            "cost_status": data["status"],
            **{
                key: data[key]
                for key in ("manual_kwh", "corrected_kwh", "correction_gross_sek")
                if key in data
            },
            **{
                name: data[name]
                for name in (
                    "energy_coverage_percent",
                    "coverage_percent",
                    "measured_kwh",
                    "billed_kwh",
                    "monthly_rate_status",
                    "variable_cost_sources",
                    "area_price_sources",
                    "monthly_average_net_sek_kwh",
                    "tariff_versions",
                    "issues",
                    "estimates",
                    "missing",
                )
            },
        }
        if key == "monthly_cost":
            value = data["total_sek"]
            status = data["status"]
            attrs["price_basis"] = "month_to_date"
        elif key == "monthly_forecast":
            value = data["forecast_month_sek"]
            status = data["forecast_status"]
            attrs.update(
                price_basis="completed_days",
                forecast_completed_days=data["forecast_completed_days"],
            )
            if not data["forecast_completed_days"]:
                attrs["issues"] = [*data["issues"], "no_completed_days"]
            elif data["full_month_fixed_gross_sek"] is None:
                attrs["issues"] = [*data["issues"], "unknown_month_fees"]
        else:
            gross = key == "monthly_gross_price"
            value = _price(
                self.net_rate * GROSS
                if gross and self.net_rate is not None
                else self.net_rate
            )
            # Peak estimates belong only to the whole bill.
            attrs["estimates"] = [
                reason for reason in data["estimates"] if reason != "demand_pending"
            ]
            status = "estimated" if attrs["estimates"] else "calculated"
            attrs["price_basis"] = (
                "variable_per_corrected_kwh"
                if "manual_kwh" in data
                else "variable_per_measured_kwh"
            )
            if value is None and data.get("corrected_kwh", data["measured_kwh"]) == 0:
                attrs["issues"] = [*data["issues"], "no_measured_usage"]
        attrs["status"] = status if value is not None else "incomplete"
        attrs["vat_included"] = key != "monthly_net_price"
        return Reading(value, attrs)


def current_price(history, now, month, state):
    """Gross cost of one additional measured kWh at this local instant."""
    day = now.date()
    retail, grid, billing, tax = (
        active_on(getattr(history, name), day)
        for name in ("retail", "grid", "billing", "tax")
    )
    versions = {
        key: term.effective_from.isoformat()
        for key, term in (
            ("retail", retail),
            ("grid", grid),
            ("billing", billing),
            ("tax", tax),
        )
        if term
    }
    missing, issues, estimates = set(), set(), set()
    share = energy_share(billing, missing)
    tax_value = tax_rate(day, tax)
    if tax_value is None:
        missing.add("tax.rate")
    variable, variable_source = variable_rate(
        history, day, retail, versions, estimates, missing
    )
    model = retail.price_model if retail else None
    attrs = {
        "month": now.strftime("%Y-%m"),
        "calculated_at": now.isoformat(),
        "price_basis": model.value if model else None,
        "vat_included": True,
        "variable_cost_source": variable_source,
        "tariff_versions": versions,
        "measured_energy_share_percent": float(share * 100)
        if share is not None
        else None,
    }

    markup = contract_rate(retail, "markup_sek_kwh", "retail", missing)
    transfer_field = "transfer_sek_kwh"
    if grid and grid.window_transfer_sek_kwh is not None:
        if (grid.window_start is None) != (grid.window_end is None):
            missing.add("grid.window")
        elif in_window(grid, day, now.hour):
            transfer_field = "window_transfer_sek_kwh"
    attrs["transfer_rate"] = transfer_field
    transfer = contract_rate(grid, transfer_field, "grid", missing)

    supply = None
    if model is None:
        missing.add("retail.price_model")
    elif model == PriceModel.FIXED:
        supply = contract_rate(retail, "fixed_price_sek_kwh", "retail", missing)
    elif model == PriceModel.SPOT:
        attrs["price_entity"] = retail.price_entity
        if not retail.price_entity:
            missing.add("retail.price_entity")
        elif not state or (value := number(state.state)) is None:
            issues.add("spot_unavailable")
        elif (
            factor := price_factor(state.attributes.get("unit_of_measurement"))
        ) is None:
            issues.add("price_unit")
        elif retail.sensor_basis is None:
            missing.add("retail.price_vat_basis")
        else:
            supply = net(value * factor, retail.sensor_basis)
            attrs["source_vat_basis"] = retail.sensor_basis.value
            attrs["as_of"] = state.last_updated.isoformat()
    else:
        supply, status = monthly_supply_rate(
            history, day, retail, versions, estimates, missing
        )
        if not status and model == PriceModel.MONTHLY_VARIABLE:
            missing.add("monthly.rate")
        elif not status and not retail.price_entity:
            missing.add("retail.price_entity")
        elif not status and retail.sensor_basis is None:
            missing.add("retail.price_vat_basis")
        elif not status:
            status = "automatic"
            attrs["price_entity"] = retail.price_entity
            if month and month.month == attrs["month"]:
                supply = month.area_means.get(f"{month.month}:{retail.price_entity}")
                attrs["as_of"] = month.as_of
                attrs["area_price_sources"] = month.report["area_price_sources"]
                attrs["price_coverage_percent"] = month.price_coverage.get(
                    retail.price_entity
                )
                attrs["revision"] = month.revision
            if supply is None:
                issues.add("price_gap")
            estimates.add("monthly_average_spot")
        attrs["monthly_rate_status"] = status

    combined = total([supply, markup, variable, transfer, tax_value])
    gross = None
    if combined is not None and share is not None and not missing and not issues:
        gross = _price(combined * share * GROSS)
    attrs.update(
        status="incomplete"
        if gross is None
        else "estimated"
        if estimates
        else "calculated",
        missing=sorted(missing),
        issues=sorted(issues),
        estimates=sorted(estimates),
    )
    return Reading(gross, attrs)
