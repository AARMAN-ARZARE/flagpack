"""Unit tests for FlagPackPackage schema, typed values, and secret rejection."""

import json
import pytest
from pydantic import ValidationError

from flagpack.models import (
    FlagPackPackage,
    FlagStateConfig,
    PersonaExpectation,
    SegmentOverride,
    SourceProvenance,
    export_package_json,
    load_package_json,
)


def _sample_package(**overrides) -> dict:
    base = {
        "schema_version": 1,
        "feature": "premium_checkout",
        "source": {"project": "flagpack-demo", "environment": "Development"},
        "default": {"enabled": False, "value": "legacy"},
        "overrides": [
            {"segment": "premium", "priority": 0, "enabled": True, "value": "modern"},
            {"segment": "staff", "priority": 1, "enabled": True, "value": "modern"},
        ],
        "personas": [
            {
                "id": "flagpack-demo-premium",
                "traits": {"plan": "premium"},
                "expected": {"enabled": True, "value": "modern"},
            }
        ],
    }
    base.update(overrides)
    return base


@pytest.mark.parametrize("val", [None, "", False, 0, "legacy", 42])
def test_round_trip_preserves_distinct_scalar_types(tmp_path, val):
    pkg = FlagPackPackage.model_validate(_sample_package(default={"enabled": False, "value": val}))
    out_file = tmp_path / "pkg.json"
    export_package_json(pkg, out_file)
    reloaded = load_package_json(out_file)
    assert reloaded.default.value == val
    assert type(reloaded.default.value) is type(val)
    assert [o.priority for o in reloaded.overrides] == [0, 1]


def test_rejects_unknown_schema_version():
    with pytest.raises(ValidationError):
        FlagPackPackage.model_validate(_sample_package(schema_version=2))


def test_rejects_secret_fields_and_token_values():
    with pytest.raises(ValidationError, match="Secret-like"):
        FlagPackPackage.model_validate(
            _sample_package(
                personas=[
                    {
                        "id": "bad",
                        "traits": {"api_key": "12345"},
                        "expected": {"enabled": True, "value": "x"},
                    }
                ]
            )
        )
    with pytest.raises(ValidationError, match="Secret-like"):
        FlagPackPackage.model_validate(
            _sample_package(
                personas=[
                    {
                        "id": "bad2",
                        "traits": {"auth": "Token abcdef123"},
                        "expected": {"enabled": True, "value": "x"},
                    }
                ]
            )
        )


@pytest.mark.parametrize(
    "bad_field",
    ["percentage_split", "multivariate", "identity_overrides", "dependencies"],
)
def test_rejects_unsupported_semantics(bad_field):
    data = _sample_package()
    data[bad_field] = []
    with pytest.raises(ValidationError, match="Unsupported"):
        FlagPackPackage.model_validate(data)


def test_rejects_duplicate_segment_or_priority():
    with pytest.raises(ValidationError, match="Duplicate segment"):
        FlagPackPackage.model_validate(
            _sample_package(
                overrides=[
                    {"segment": "premium", "priority": 0, "enabled": True, "value": "a"},
                    {"segment": "premium", "priority": 1, "enabled": True, "value": "b"},
                ]
            )
        )
    with pytest.raises(ValidationError, match="Duplicate override priority"):
        FlagPackPackage.model_validate(
            _sample_package(
                overrides=[
                    {"segment": "premium", "priority": 0, "enabled": True, "value": "a"},
                    {"segment": "staff", "priority": 0, "enabled": True, "value": "b"},
                ]
            )
        )
