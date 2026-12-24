"""What a claim actually asserts, and whether a computed number satisfies it.

Kept separate from computation on purpose. The evaluator returns a single float
whose *meaning* is assertion-specific -- a percent change, a level, a signed
difference, a rank -- and the assertion decides whether that number vindicates the
claim. Nothing here touches a database, so the whole judgment layer is testable
against fixtures.
"""

from __future__ import annotations

import math
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "ChangeAssertion",
    "LevelAssertion",
    "ComparisonAssertion",
    "RankAssertion",
    "Assertion",
]


class _Base(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ChangeAssertion(_Base):
    """'Shootings are up 30% this year.'

    ``value`` is the percent change. A claim that states a magnitude must match it
    within ``tolerance_pct``; a claim that only states a direction ('crime is up')
    leaves ``stated_pct`` unset and needs only the sign.
    """

    kind: Literal["change"] = "change"
    direction: Literal["up", "down", "flat"]
    stated_pct: float | None = None
    tolerance_pct: float = Field(default=5.0, gt=0)
    flat_band_pct: float = Field(default=1.0, ge=0)
    """Percent change treated as no change. Without a band, 'flat' is unfalsifiable."""
    bound: Literal["about", "at_least", "at_most"] = "about"
    """How ``stated_pct`` is meant. "Down 16%" is ``about`` (within tolerance);
    "down more than 30%" is ``at_least`` (a drop of 30% or more); "up no more
    than 5%" is ``at_most``. Without this, a stated bound would be scored as a
    point estimate and "more than 30%" would fail on a true 37%."""

    def holds(self, value: float) -> bool:
        if self.direction == "up" and not value > self.flat_band_pct:
            return False
        if self.direction == "down" and not value < -self.flat_band_pct:
            return False
        if self.direction == "flat" and abs(value) > self.flat_band_pct:
            return False
        if self.stated_pct is None:
            return True
        if self.bound == "at_least":
            return abs(value) >= abs(self.stated_pct)
        if self.bound == "at_most":
            return abs(value) <= abs(self.stated_pct)
        return abs(value - self.stated_pct) <= self.tolerance_pct

    def accepted(self) -> tuple[float, bool, float, bool]:
        """The values ``holds`` accepts, as (low, low excluded, high, high excluded)."""
        inf, band = math.inf, self.flat_band_pct
        low, low_strict, high, high_strict = {
            "up": (band, True, inf, False),
            "down": (-inf, False, -band, True),
            "flat": (-band, False, band, False),
        }[self.direction]
        if self.stated_pct is None:
            return low, low_strict, high, high_strict
        size = abs(self.stated_pct)
        if self.bound == "about":
            floor, ceiling = self.stated_pct - self.tolerance_pct, self.stated_pct + self.tolerance_pct
        elif self.bound == "at_most":
            floor, ceiling = -size, size
        elif self.direction == "flat":
            raise ValueError("a flat claim cannot state a minimum change")
        else:
            floor, ceiling = (size, inf) if self.direction == "up" else (-inf, -size)
        if floor > low:
            low, low_strict = floor, False
        if ceiling < high:
            high, high_strict = ceiling, False
        return low, low_strict, high, high_strict


class LevelAssertion(_Base):
    """'There were 116 shootings in 2025.' ``value`` is the computed level."""

    kind: Literal["level"] = "level"
    stated_value: float
    rel_tol: float = Field(default=0.05, ge=0)
    abs_tol: float = Field(default=0.0, ge=0)

    def holds(self, value: float) -> bool:
        return abs(value - self.stated_value) <= self._tolerance

    @property
    def _tolerance(self) -> float:
        return max(self.abs_tol, abs(self.stated_value) * self.rel_tol)

    def accepted(self) -> tuple[float, bool, float, bool]:
        return self.stated_value - self._tolerance, False, self.stated_value + self._tolerance, False


class ComparisonAssertion(_Base):
    """'Dorchester has more crime than Back Bay.'

    ``value`` is the signed difference (subject minus reference), in whatever units
    the spec's denominator implies -- which is exactly why the denominator choice
    can flip this one.
    """

    kind: Literal["comparison"] = "comparison"
    direction: Literal["greater", "less", "equal"]
    margin: float = Field(default=0.0, ge=0)
    """Difference treated as a tie."""

    def holds(self, value: float) -> bool:
        if self.direction == "greater":
            return value > self.margin
        if self.direction == "less":
            return value < -self.margin
        return abs(value) <= self.margin

    def accepted(self) -> tuple[float, bool, float, bool]:
        if self.direction == "greater":
            return self.margin, True, math.inf, False
        if self.direction == "less":
            return -math.inf, False, -self.margin or 0.0, True
        return -self.margin, False, self.margin, False


class RankAssertion(_Base):
    """'Roxbury is the most dangerous neighborhood.' ``value`` is the 1-based rank."""

    kind: Literal["rank"] = "rank"
    stated_rank: int = Field(default=1, ge=1)
    tolerance: int = Field(default=0, ge=0)
    """Ranks within this distance count as satisfying the claim. Non-zero is
    appropriate when the claim is loose ('one of the highest')."""

    def holds(self, value: float) -> bool:
        return abs(round(value) - self.stated_rank) <= self.tolerance

    def accepted(self) -> tuple[float, bool, float, bool]:
        return self.stated_rank - self.tolerance, False, self.stated_rank + self.tolerance, False


Assertion = Annotated[
    Union[ChangeAssertion, LevelAssertion, ComparisonAssertion, RankAssertion],
    Field(discriminator="kind"),
]
