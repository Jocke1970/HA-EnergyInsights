"""Versioned electricity contract data, independent of Home Assistant."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum


class PriceModel(StrEnum):
    SPOT = "spot"
    FIXED = "fixed"
    MONTHLY_VARIABLE = "monthly_variable"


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

    def __post_init__(self):
        _number(self.fixed_price_sek_kwh, "fixed_price_sek_kwh")
        _number(self.markup_sek_kwh, "markup_sek_kwh", signed=True)
        _number(self.monthly_fee_sek, "monthly_fee_sek")
        if self.fixed_price_sek_kwh is not None and self.price_model != PriceModel.FIXED:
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

    def __post_init__(self):
        _number(self.transfer_sek_kwh, "transfer_sek_kwh")
        _number(self.monthly_fee_sek, "monthly_fee_sek")
        if self.fuse_ampere is not None and (
            type(self.fuse_ampere) is not int or self.fuse_ampere <= 0
        ):
            raise ValueError("Fuse rating must be a positive integer")


@dataclass(frozen=True)
class BillingAgreement:
    effective_from: date
    mode: BillingMode
    retail_fixed: FixedFeeAllocation = FixedFeeAllocation()
    grid_fixed: FixedFeeAllocation = FixedFeeAllocation()
    demand_fixed: FixedFeeAllocation = FixedFeeAllocation()
    measured_energy_share_percent: Decimal | None = None

    def __post_init__(self):
        _number(self.measured_energy_share_percent, "energy share", maximum=100)


def active_on(history, day: date):
    """Select the most recent effective record; reject ambiguous dates."""
    dates = [record.effective_from for record in history]
    if len(dates) != len(set(dates)):
        raise ValueError("Duplicate effective dates")
    return max(
        (record for record in history if record.effective_from <= day),
        key=lambda record: record.effective_from,
        default=None,
    )


@dataclass(frozen=True)
class ContractHistory:
    schema_version: int = 1
    retail: tuple[RetailContract, ...] = ()
    grid: tuple[GridContract, ...] = ()
    billing: tuple[BillingAgreement, ...] = ()

    def __post_init__(self):
        if self.schema_version != 1:
            raise ValueError("Unsupported contract schema version")
        for history in (self.retail, self.grid, self.billing):
            active_on(history, date.max)
