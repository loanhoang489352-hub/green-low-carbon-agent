"""Deterministic carbon estimates with explicit factors and evidence boundaries."""

from .accounting import (
    ElectricityFactor,
    calculate_electricity_emission,
    electricity_factor_for,
    quantify_behavior,
    validate_nonnegative_amount,
)

__all__ = [
    "ElectricityFactor", "calculate_electricity_emission", "electricity_factor_for",
    "quantify_behavior", "validate_nonnegative_amount",
]
