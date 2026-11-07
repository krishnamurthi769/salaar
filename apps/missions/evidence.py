"""SALAAR Evidence Tier Taxonomy & Type-Level Plan Figure Enforcement.

Implements the four-tier evidence taxonomy specified in Phase 06.3.6:
  1. VERIFIED    — backed by a named source with a URL and a date
  2. CALCULATED  — derived by an explicit formula from other values
  3. ASSUMPTION  — an estimate the founder must validate locally
  4. UNKNOWN     — could not be determined

Guarantees:
- Type-level enforcement: No numeric figure in a business plan can exist without a tier.
- Validation: tier=verified strictly requires source_name, source_url, and as_of date.
- Taint propagation: Any calculated figure derived from an assumption input is marked
  "calculated from assumption" and traceable to its inputs.
- Summary computation: Dynamically counts verified vs assumption figures.
"""
from __future__ import annotations

import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Sequence, Union


class EvidenceTier(str, Enum):
    VERIFIED = "verified"
    CALCULATED = "calculated"
    ASSUMPTION = "assumption"
    UNKNOWN = "unknown"

    @classmethod
    def from_value(cls, val: Any) -> "EvidenceTier":
        if isinstance(val, EvidenceTier):
            return val
        if not val or not isinstance(val, (str, bytes)):
            raise TierValidationError(
                f"Every numeric value in a plan must carry exactly one evidence tier; cannot be {val!r}."
            )
        val_str = str(val).strip().lower()
        for member in cls:
            if member.value == val_str or member.name.lower() == val_str:
                return member
        raise TierValidationError(
            f"Invalid evidence tier: '{val}'. Must be one of: {[t.value for t in cls]}."
        )


class TierValidationError(ValueError):
    """Raised when tier validation constraints are violated."""
    pass


class TieredNumber:
    """Type-level container ensuring every numeric value carries an evidence tier.
    
    No numeric field can be constructed without an explicit EvidenceTier.
    """
    __slots__ = (
        "_value",
        "_tier",
        "_source_name",
        "_source_url",
        "_as_of",
        "_formula",
        "_inputs",
        "_label",
        "_unit",
    )

    def __init__(
        self,
        value: Union[int, float, Decimal],
        tier: EvidenceTier,
        *,
        source_name: str | None = None,
        source_url: str | None = None,
        as_of: datetime.date | str | None = None,
        formula: str | None = None,
        inputs: Sequence["TieredNumber"] | None = None,
        label: str = "",
        unit: str = "₹",
    ) -> None:
        if value is None:
            raise TierValidationError("A numeric figure cannot have None as value.")
        try:
            self._value = float(value)
        except (ValueError, TypeError) as exc:
            raise TierValidationError(f"Invalid numeric value: {value!r}") from exc

        # Enforce tier at type level
        if tier is None:
            raise TierValidationError(
                "Every numeric value in a plan must carry exactly one evidence tier; tier cannot be None."
            )
        self._tier = EvidenceTier.from_value(tier)

        # Enforce requirements for VERIFIED
        parsed_as_of: datetime.date | None = None
        if as_of:
            if isinstance(as_of, datetime.date):
                parsed_as_of = as_of
            elif isinstance(as_of, str):
                try:
                    parsed_as_of = datetime.date.fromisoformat(as_of)
                except ValueError as exc:
                    raise TierValidationError(f"Invalid ISO date format for as_of: '{as_of}'") from exc

        if self._tier == EvidenceTier.VERIFIED:
            missing = []
            if not source_name or not str(source_name).strip():
                missing.append("source_name")
            if not source_url or not str(source_url).strip():
                missing.append("source_url")
            if not parsed_as_of:
                missing.append("as_of")
            if missing:
                raise TierValidationError(
                    f"tier=verified requires {', '.join(missing)} (URL, named source, and date are mandatory)."
                )

        self._source_name = str(source_name).strip() if source_name else None
        self._source_url = str(source_url).strip() if source_url else None
        self._as_of = parsed_as_of
        self._formula = str(formula).strip() if formula else None
        self._inputs = list(inputs) if inputs else []
        self._label = str(label).strip()
        self._unit = str(unit)

    @property
    def value(self) -> float:
        return self._value

    @property
    def tier(self) -> EvidenceTier:
        return self._tier

    @property
    def source_name(self) -> str | None:
        return self._source_name

    @property
    def source_url(self) -> str | None:
        return self._source_url

    @property
    def as_of(self) -> datetime.date | None:
        return self._as_of

    @property
    def formula(self) -> str | None:
        return self._formula

    @property
    def inputs(self) -> list["TieredNumber"]:
        return list(self._inputs)

    @property
    def label(self) -> str:
        return self._label

    @property
    def unit(self) -> str:
        return self._unit

    # --- Taint Propagation ---
    @property
    def is_tainted_by_assumption(self) -> bool:
        """Calculated values derived from any assumption input inherit assumption taint."""
        if self._tier == EvidenceTier.ASSUMPTION:
            return True
        if self._tier == EvidenceTier.CALCULATED and self._inputs:
            return any(inp.is_tainted_by_assumption for inp in self._inputs)
        return False

    @property
    def taint_status(self) -> str:
        if self._tier == EvidenceTier.CALCULATED:
            return "calculated from assumption" if self.is_tainted_by_assumption else "calculated from verified"
        return self._tier.value

    @property
    def tier_label(self) -> str:
        return self.taint_status

    @property
    def status(self) -> str:
        return self.taint_status

    @property
    def effective_tier(self) -> str:
        return self.taint_status

    def marker(self) -> str:
        """Returns the Markdown tier marker string rendered next to figures."""
        if self._tier == EvidenceTier.VERIFIED:
            return "[VERIFIED]"
        elif self._tier == EvidenceTier.ASSUMPTION:
            return "[ASSUMPTION]"
        elif self._tier == EvidenceTier.UNKNOWN:
            return "[UNKNOWN]"
        elif self._tier == EvidenceTier.CALCULATED:
            if self.is_tainted_by_assumption:
                return "[CALCULATED: assumption]"
            return "[CALCULATED]"
        return f"[{self._tier.value.upper()}]"

    def render(self, include_marker: bool = True, compact: bool = False) -> str:
        """Render formatted figure string with its mandatory tier marker."""
        val = self._value
        if val == int(val):
            formatted_val = f"{int(val):,}"
        else:
            formatted_val = f"{val:,.2f}"

        prefix = f"{self._unit}" if self._unit else ""
        if include_marker:
            return f"{prefix}{formatted_val} {self.marker()}"
        return f"{prefix}{formatted_val}"

    def __str__(self) -> str:
        return self.render()

    def __repr__(self) -> str:
        return f"<TieredNumber value={self._value} tier={self.taint_status} label={self._label!r}>"

    @classmethod
    def calculate(
        cls,
        value: Union[int, float, Decimal],
        formula: str,
        inputs: Sequence["TieredNumber"],
        *,
        label: str = "",
        unit: str = "₹",
    ) -> "TieredNumber":
        """Explicit constructor for CALCULATED figures tracking formula and input provenance."""
        return cls(
            value=value,
            tier=EvidenceTier.CALCULATED,
            formula=formula,
            inputs=inputs,
            label=label,
            unit=unit,
        )


def compute_plan_evidence_summary(figures: Sequence[TieredNumber]) -> dict[str, Any]:
    """Compute exact counts of verified vs assumption figures across a business plan."""
    total_count = len(figures)
    verified_count = sum(1 for f in figures if f.tier == EvidenceTier.VERIFIED)
    assumption_count = sum(1 for f in figures if f.tier == EvidenceTier.ASSUMPTION)
    calculated_count = sum(1 for f in figures if f.tier == EvidenceTier.CALCULATED)
    unknown_count = sum(1 for f in figures if f.tier == EvidenceTier.UNKNOWN)

    # Standard founder summary phrase - report all four tiers separately
    if calculated_count == 0 and unknown_count == 0:
        summary_text = (
            f"{verified_count} of {total_count} figures are verified; "
            f"{assumption_count} are assumptions you should check."
        )
    else:
        parts = [f"{verified_count} of {total_count} figures are verified"]
        if calculated_count > 0:
            parts.append(f"{calculated_count} calculated")
        parts.append(f"{assumption_count} are assumptions you should check")
        if unknown_count > 0:
            parts.append(f"{unknown_count} unknown")
        summary_text = "; ".join(parts) + "."

    return {
        "total_count": total_count,
        "verified_count": verified_count,
        "assumption_count": assumption_count,
        "calculated_count": calculated_count,
        "unknown_count": unknown_count,
        "summary_text": summary_text,
    }
