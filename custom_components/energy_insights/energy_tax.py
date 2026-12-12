"""Swedish household electricity tax in SEK/kWh, excluding VAT."""

from datetime import date
from decimal import Decimal

from .contracts import TaxMode, TaxTerms

# Each verified calendar year has (ordinary rate, eligible regional deduction).
# Never extrapolate a rate to the next year.
SWEDISH_TAX: dict[int, tuple[Decimal, Decimal]] = {
    2026: (Decimal("0.360"), Decimal("0.096")),
    2027: (Decimal("0.362"), Decimal("0.096")),
}


def tax_rate(day: date, terms: TaxTerms | None) -> Decimal | None:
    if terms is None or terms.effective_from > day or terms.tax_mode is None:
        return None
    if terms.tax_mode == TaxMode.MANUAL:
        return terms.tax_sek_kwh if terms.effective_from.year == day.year else None
    if rates := SWEDISH_TAX.get(day.year):
        standard, reduction = rates
        return standard - reduction if terms.tax_mode == TaxMode.REGIONAL else standard
    return None
