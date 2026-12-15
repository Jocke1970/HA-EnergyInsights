"""Versioned electricity contract data, independent of Home Assistant."""

import re
from dataclasses import asdict, dataclass, fields, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any


class DuplicateEffectiveDate(ValueError):
    """Two versions of one contract start on the same day."""


class PriceModel(StrEnum):
    SPOT = "spot"
    FIXED = "fixed"
    MONTHLY_VARIABLE = "monthly_variable"
    MONTHLY_AVERAGE_SPOT = "monthly_average_spot"


class VariableMode(StrEnum):
    DATED = "dated"
    MONTHLY = "monthly"
    LATEST = "latest"


class VatBasis(StrEnum):
    INCLUDED = "included"
    EXCLUDED = "excluded"


class BillingMode(StrEnum):
    DIRECT = "direct"
    SUBMETER = "submeter"


def _number(value: Decimal | None, name: str, *, maximum=None, signed=False):
    if value is None:
        return
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError(f"{name}: expected finite Decimal")
    if not signed and value < 0:
        raise ValueError(f"{name}: negative value")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name}: exceeds maximum")


@dataclass(frozen=True)
class FixedFeeAllocation:
    """Explicit percentage or agreed monthly amount; neither means unknown."""

    percent: Decimal | None = None
    monthly_sek: Decimal | None = None

    def __post_init__(self):
        _number(self.percent, "percent", maximum=100)
        _number(self.monthly_sek, "monthly_sek")
        if self.percent is not None and self.monthly_sek is not None:
            raise ValueError("Choose percentage or monthly amount, not both")


@dataclass(frozen=True)
class RetailContract:
    effective_from: date
    provider: str | None = None
    price_model: PriceModel | None = None
    vat_basis: VatBasis | None = None
    fixed_price_sek_kwh: Decimal | None = None
    markup_sek_kwh: Decimal | None = None
    monthly_fee_sek: Decimal | None = None
    price_entity: str | None = None
    annual_fee_sek: Decimal | None = None
    variable_mode: VariableMode | None = None
    variable_sek_kwh: Decimal | None = None
    price_vat_basis: VatBasis | None = None

    @property
    def sensor_basis(self) -> VatBasis | None:
        """Preserve the single-basis interpretation of b6 when unset."""
        return (
            self.price_vat_basis if self.price_vat_basis is not None else self.vat_basis
        )

    def __post_init__(self):
        _number(self.variable_sek_kwh, "variable_sek_kwh", signed=True)
        if self.variable_sek_kwh is not None and self.variable_mode in (
            VariableMode.MONTHLY,
            VariableMode.LATEST,
        ):
            raise ValueError("Enter monthly costs in the monthly schedule")
        _number(self.fixed_price_sek_kwh, "fixed_price_sek_kwh")
        _number(self.markup_sek_kwh, "markup_sek_kwh", signed=True)
        _number(self.monthly_fee_sek, "monthly_fee_sek")
        _number(self.annual_fee_sek, "annual_fee_sek")
        if self.annual_fee_sek is not None and self.monthly_fee_sek is not None:
            raise ValueError("Choose monthly or annual fee")
        if (
            self.fixed_price_sek_kwh is not None
            and self.price_model != PriceModel.FIXED
        ):
            raise ValueError("Fixed price requires fixed price model")


@dataclass(frozen=True)
class GridContract:
    effective_from: date
    provider: str | None = None
    vat_basis: VatBasis | None = None
    fuse_ampere: int | None = None
    transfer_sek_kwh: Decimal | None = None
    monthly_fee_sek: Decimal | None = None
    demand_charge_applies: bool | None = None
    annual_fee_sek: Decimal | None = None
    window_transfer_sek_kwh: Decimal | None = None
    window_start: int | None = None
    window_end: int | None = None
    weekdays_only: bool | None = None
    active_months: str | None = None
    excluded_dates: str | None = None
    demand_sek_kw: Decimal | None = None
    peak_count: int | None = None
    interval_minutes: int | None = None
    one_peak_per_day: bool | None = None

    def __post_init__(self):
        _number(self.transfer_sek_kwh, "transfer_sek_kwh")
        _number(self.monthly_fee_sek, "monthly_fee_sek")
        _number(self.annual_fee_sek, "annual_fee_sek")
        if self.annual_fee_sek is not None and self.monthly_fee_sek is not None:
            raise ValueError("Choose monthly or annual fee")
        _number(self.window_transfer_sek_kwh, "window_transfer_sek_kwh")
        _number(self.demand_sek_kw, "demand_sek_kw")
        for value, allowed in (
            (self.window_start, range(24)),
            (self.window_end, range(1, 25)),
            (self.interval_minutes, (15, 30, 60)),
            (self.peak_count, range(1, 32)),
        ):
            if value is not None and (type(value) is not int or value not in allowed):
                raise ValueError("Invalid tariff interval")
        if self.window_start is not None and self.window_start == self.window_end:
            raise ValueError("Empty window")
        if self.active_months is not None and (
            not isinstance(self.active_months, str)
            or any(
                not m.strip().isdecimal() or not 1 <= int(m) <= 12
                for m in self.active_months.split(",")
            )
        ):
            raise ValueError("Invalid season")
        if self.excluded_dates is not None:
            if not isinstance(self.excluded_dates, str):
                raise ValueError("Invalid exclusion list")
            for item in self.excluded_dates.split(","):
                if date.fromisoformat(item.strip()).isoformat() != item.strip():
                    raise ValueError("Invalid exclusion date")
        if self.fuse_ampere is not None and (
            type(self.fuse_ampere) is not int or self.fuse_ampere <= 0
        ):
            raise ValueError("Fuse rating must be a positive integer")


@dataclass(frozen=True)
class BillingAgreement:
    effective_from: date
    mode: BillingMode | None = None
    retail_fixed: FixedFeeAllocation = FixedFeeAllocation()
    grid_fixed: FixedFeeAllocation = FixedFeeAllocation()
    demand_fixed: FixedFeeAllocation = FixedFeeAllocation()
    measured_energy_share_percent: Decimal | None = None

    def __post_init__(self):
        _number(self.measured_energy_share_percent, "energy share", maximum=100)


class TaxMode(StrEnum):
    STANDARD = "standard"
    REGIONAL = "regional"
    MANUAL = "manual"


@dataclass(frozen=True)
class TaxTerms:
    """Manual tax is the applicable rate after any reduction, excluding VAT."""

    effective_from: date
    tax_mode: TaxMode | None = None
    tax_sek_kwh: Decimal | None = None

    def __post_init__(self):
        _number(self.tax_sek_kwh, "tax_sek_kwh")
        if self.tax_sek_kwh is not None and self.tax_mode != TaxMode.MANUAL:
            raise ValueError("Only manual tax accepts an amount")


@dataclass(frozen=True)
class MonthlyRate:
    """Independent monthly retail components and an optional gross site charge."""

    effective_from: date
    preliminary_sek_kwh: Decimal | None = None
    invoiced_sek_kwh: Decimal | None = None
    preliminary_variable_sek_kwh: Decimal | None = None
    invoiced_variable_sek_kwh: Decimal | None = None
    site_demand_gross_sek: Decimal | None = None

    def __post_init__(self):
        _number(self.preliminary_sek_kwh, "preliminary_sek_kwh", signed=True)
        _number(self.invoiced_sek_kwh, "invoiced_sek_kwh", signed=True)
        _number(
            self.preliminary_variable_sek_kwh,
            "preliminary_variable_sek_kwh",
            signed=True,
        )
        _number(
            self.invoiced_variable_sek_kwh, "invoiced_variable_sek_kwh", signed=True
        )
        _number(self.site_demand_gross_sek, "site_demand_gross_sek")


def active_on(history, day: date):
    """Select the most recent effective record; reject ambiguous dates."""
    dates = [record.effective_from for record in history]
    if any(type(day) is not date for day in dates):
        raise ValueError("Expected local calendar dates")
    if len(dates) != len(set(dates)):
        raise DuplicateEffectiveDate("Duplicate effective dates")
    return max(
        (record for record in history if record.effective_from <= day),
        key=lambda record: record.effective_from,
        default=None,
    )


@dataclass(frozen=True)
class ContractHistory:
    schema_version: int = 2
    retail: tuple[RetailContract, ...] = ()
    grid: tuple[GridContract, ...] = ()
    billing: tuple[BillingAgreement, ...] = ()
    monthly: tuple[MonthlyRate, ...] = ()
    tax: tuple[TaxTerms, ...] = ()

    def __post_init__(self):
        if type(self.schema_version) is not int or self.schema_version != 2:
            raise ValueError("Unsupported contract schema version")
        for name, model in SCHEDULES.items():
            history = getattr(self, name)
            if any(not isinstance(row, model) for row in history):
                raise ValueError(f"Invalid record in {name}")
            active_on(history, date.max)

    def append(
        self,
        record: RetailContract
        | GridContract
        | BillingAgreement
        | MonthlyRate
        | TaxTerms,
    ):
        """Add a snapshot without replacing any previous or future version."""
        if isinstance(record, MonthlyRate):
            for old in self.monthly:
                if old.effective_from != record.effective_from:
                    continue
                additions = {
                    f.name: getattr(record, f.name)
                    for f in fields(record)
                    if f.name != "effective_from"
                    and getattr(record, f.name) is not None
                }
                if not additions or any(getattr(old, k) is not None for k in additions):
                    raise DuplicateEffectiveDate("Rate already exists")
                for key in ("preliminary_sek_kwh", "preliminary_variable_sek_kwh"):
                    if (
                        key in additions
                        and getattr(old, key.replace("preliminary", "invoiced"))
                        is not None
                    ):
                        raise ValueError("Already invoiced")
                final = replace(old, **additions)
                return replace(
                    self,
                    monthly=tuple(final if row == old else row for row in self.monthly),
                )
        for name, model in SCHEDULES.items():
            if isinstance(record, model):
                return replace(self, **{name: (*getattr(self, name), record)})
        raise ValueError("Unknown contract type")

    def correct(self, name, effective_from, replacement):
        """Return a new active schedule, keeping the selected date immutable."""
        if (
            name not in SCHEDULES
            or not isinstance(replacement, SCHEDULES[name])
            or replacement.effective_from != effective_from
        ):
            raise ValueError("Invalid replacement")
        rows = getattr(self, name)
        if not any(row.effective_from == effective_from for row in rows):
            raise ValueError("Unknown version")
        return replace(
            self,
            **{
                name: tuple(
                    replacement if row.effective_from == effective_from else row
                    for row in rows
                )
            },
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize for config entry storage without floating point conversion."""

        def encode(items):
            result = {}
            for key, value in items:
                if isinstance(value, date):
                    value = value.isoformat()
                elif isinstance(value, Decimal):
                    value = format(value, "f")
                elif isinstance(value, StrEnum):
                    value = value.value
                result[key] = value
            return result

        return {
            "schema_version": self.schema_version,
            **{
                name: [
                    asdict(item, dict_factory=encode) for item in getattr(self, name)
                ]
                for name in SCHEDULES
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ContractHistory":
        """Upgrade b1 in memory. Persist v2 only on an explicit contract edit."""
        if (
            isinstance(data, dict)
            and type(data.get("schema_version")) is int
            and data["schema_version"] == 1
        ):
            if set(data) != {"schema_version", "retail", "grid", "billing"}:
                raise ValueError("Invalid v1 history")
            data = dict(data, schema_version=2, monthly=[], tax=[])
        if not isinstance(data, dict) or set(data) != {"schema_version", *SCHEDULES}:
            raise ValueError("Invalid contract history")
        if any(not isinstance(data[name], list) for name in SCHEDULES):
            raise ValueError("Expected schedule lists")
        schedules = {
            name: tuple(_parse_record(name, row) for row in data[name])
            for name in SCHEDULES
        }
        return cls(schema_version=data["schema_version"], **schedules)


SCHEDULES = {
    "retail": RetailContract,
    "grid": GridContract,
    "billing": BillingAgreement,
    "monthly": MonthlyRate,
    "tax": TaxTerms,
}
ALLOCATIONS = ("retail_fixed", "grid_fixed", "demand_fixed")


def _decimal(value: str | None) -> Decimal | None:
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(
        r"[+-]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)", value
    ):
        raise ValueError("Expected decimal text")
    return Decimal(value.replace(",", "."))


def _allocation(value: dict) -> FixedFeeAllocation:
    if not isinstance(value, dict) or value.keys() - {"percent", "monthly_sek"}:
        raise ValueError("Invalid fee allocation")
    return FixedFeeAllocation(
        percent=_decimal(value.get("percent")),
        monthly_sek=_decimal(value.get("monthly_sek")),
    )


def _parse_record(name: str, data: dict[str, Any]):
    """Decode a single snapshot, validating both the wire types and business rules."""
    model = SCHEDULES[name]
    if not isinstance(data, dict) or data.keys() - {
        field.name for field in fields(model)
    }:
        raise ValueError("Invalid contract fields")
    values = data.copy()
    start = values.get("effective_from")
    if not isinstance(start, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}", start
    ):
        raise ValueError("Invalid effective date")
    values["effective_from"] = date.fromisoformat(start)
    for key in ("provider", "price_entity"):
        if values.get(key) is not None and not isinstance(values[key], str):
            raise ValueError("Expected text")
    for key, enum in (
        ("price_model", PriceModel),
        ("variable_mode", VariableMode),
        ("vat_basis", VatBasis),
        ("price_vat_basis", VatBasis),
        ("mode", BillingMode),
        ("tax_mode", TaxMode),
    ):
        if values.get(key) is not None:
            values[key] = enum(values[key])
    for key in (
        "fixed_price_sek_kwh",
        "variable_sek_kwh",
        "annual_fee_sek",
        "window_transfer_sek_kwh",
        "demand_sek_kw",
        "preliminary_variable_sek_kwh",
        "invoiced_variable_sek_kwh",
        "site_demand_gross_sek",
        "markup_sek_kwh",
        "monthly_fee_sek",
        "transfer_sek_kwh",
        "measured_energy_share_percent",
        "tax_sek_kwh",
        "preliminary_sek_kwh",
        "invoiced_sek_kwh",
    ):
        if key in values:
            values[key] = _decimal(values[key])
    if name == "billing":
        for key in ALLOCATIONS:
            values[key] = _allocation(values.get(key, {}))
    for key in ("demand_charge_applies", "weekdays_only", "one_peak_per_day"):
        if values.get(key) is not None and type(values[key]) is not bool:
            raise ValueError("Expected a boolean")
    return model(**values)


def record_from_form(name: str, data: dict[str, str | None]):
    """Normalize optional HA fields, keeping literal zero and explicit 'no'."""
    if any(v is not None and not isinstance(v, str) for v in data.values()):
        raise ValueError("Invalid form data")
    values: dict[str, Any] = {
        key: value.strip() for key, value in data.items() if value and value.strip()
    }
    if name == "retail" and values.get("price_vat_basis") == "contract":
        values.pop("price_vat_basis")
    if name == "grid":
        for key in (
            "fuse_ampere",
            "window_start",
            "window_end",
            "peak_count",
            "interval_minutes",
        ):
            if key in values:
                if not values[key].isdecimal():
                    raise ValueError("Expected integer")
                values[key] = int(values[key])
        for key in ("demand_charge_applies", "weekdays_only", "one_peak_per_day"):
            if key in values:
                if values[key] not in ("yes", "no"):
                    raise ValueError("Expected yes/no")
                values[key] = values[key] == "yes"
    elif name == "billing":
        for key in ALLOCATIONS:
            values[key] = {
                part: values.pop(f"{key}_{part}", None)
                for part in ("percent", "monthly_sek")
            }
    return _parse_record(name, values)
