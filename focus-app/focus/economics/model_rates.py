"""D-36. A single unweighted observation per exact operator and minor model."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction

ESTIMATE = "MODEL_RATE_ESTIMATE"
METHODOLOGY = "D-36 unweighted arithmetic mean of active operator rates for the same 787 minor model"


@dataclass(frozen=True, slots=True)
class ModelMean:
    model: int
    count: int
    cents: Fraction

    @property
    def usd4(self) -> str:
        """Display/decimal(19,4) transport only. Scheduling consumes the exact rational."""
        # Nonnegative. Integer arithmetic avoids dependence on the Decimal context.
        units = (200 * self.cents.numerator + self.cents.denominator) // (2 * self.cents.denominator)
        return f"{units // 10000}.{units % 10000:04d}"

    @property
    def methodology(self) -> str:
        return METHODOLOGY

    def reference(self, file_sha: str) -> str:
        return (
            f"D-36 {ESTIMATE} 787-{self.model} n={self.count} "
            f"cents={self.cents.numerator}/{self.cents.denominator} sha256={file_sha}"
        )


class ModelRates:
    """Never feed derived prices, customer mappings or order quantities into this index."""

    def __init__(self, rows: Iterable[tuple[str, int, str]]):
        rates = defaultdict(dict)
        for operator, model, text in rows:
            if not operator or type(model) is not int or model not in (8, 9, 10):
                raise ValueError("INVALID_OPERATOR_MODEL")
            if not isinstance(text, str):
                raise TypeError("INVALID_MODEL_RATE")
            cents = Fraction(text) * 100
            if cents <= 0:
                raise ValueError("INVALID_MODEL_RATE")
            if rates[model].setdefault(operator, cents) != cents:
                raise ValueError("RATE_CONFLICT")
        self._means = {
            model: ModelMean(
                model, len(samples), Fraction(sum(samples.values(), Fraction(0)), len(samples))
            )
            for model, samples in rates.items()
        }

    def estimate(self, model: int) -> ModelMean | None:
        return self._means.get(model) if type(model) is int else None
