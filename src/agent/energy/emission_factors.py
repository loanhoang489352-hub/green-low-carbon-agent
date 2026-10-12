"""Compatibility exports for the shared, versioned electricity factor registry."""

from carbon.accounting import ElectricityFactor, electricity_factor_for, factor_registry


_REGISTRY = factor_registry()
_OPERATIONS = _REGISTRY["electricity"]["electricity_generation_co2"]
SOURCE_URL = _OPERATIONS["source_url"]
REPORTING_YEAR = _OPERATIONS["reporting_year"]
PUBLISHED_AT = _OPERATIONS["published_at"]
PROVINCE_FACTORS = dict(_OPERATIONS["values"])
CITY_TO_PROVINCE = dict(_REGISTRY["city_to_province"])

__all__ = ["ElectricityFactor", "electricity_factor_for", "SOURCE_URL", "REPORTING_YEAR",
           "PUBLISHED_AT", "PROVINCE_FACTORS", "CITY_TO_PROVINCE"]
