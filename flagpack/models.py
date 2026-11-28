"""Validated FlagPack package schema and serialization helpers."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ScalarValue = bool | int | float | str | None

_FORBIDDEN_KEY_PATTERN = re.compile(
    r"(api[_-]?key|token|secret|password|authorization|bearer|credential)",
    re.IGNORECASE,
)
_UNSUPPORTED_FIELDS = {
    "percentage_split",
    "percentage_allocation",
    "multivariate",
    "multivariate_options",
    "identity_overrides",
    "dependencies",
}


def _check_no_secrets(obj: Any, path: str = "package") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if _FORBIDDEN_KEY_PATTERN.search(str(k)):
                raise ValueError(f"Secret-like field '{path}.{k}' is not allowed in FlagPack packages.")
            _check_no_secrets(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _check_no_secrets(item, f"{path}[{idx}]")
    elif isinstance(obj, str):
        if obj.startswith(("Token ", "Bearer ", "ser.", "env.")):
            raise ValueError(f"Secret-like value at '{path}' is not allowed in FlagPack packages.")


class FlagStateConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=False)

    enabled: bool
    value: ScalarValue = None

    @field_validator("enabled", mode="before")
    @classmethod
    def _strict_bool(cls, v: Any) -> bool:
        if not isinstance(v, bool):
            raise ValueError("'enabled' must be a strict boolean.")
        return v


class SegmentOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segment: str = Field(min_length=1)
    priority: int = Field(ge=0)
    enabled: bool
    value: ScalarValue = None

    @field_validator("enabled", mode="before")
    @classmethod
    def _strict_bool(cls, v: Any) -> bool:
        if not isinstance(v, bool):
            raise ValueError("Override 'enabled' must be a strict boolean.")
        return v


class PersonaExpectation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    traits: dict[str, ScalarValue] = Field(default_factory=dict)
    expected: FlagStateConfig

    @field_validator("traits")
    @classmethod
    def _validate_traits(cls, v: dict[str, ScalarValue]) -> dict[str, ScalarValue]:
        _check_no_secrets(v, "persona.traits")
        return v


class SourceProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    flagsmith_version: str | None = None
    exported_at: str | None = None


class FlagPackPackage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    feature: str = Field(min_length=1)
    source: SourceProvenance
    default: FlagStateConfig
    overrides: list[SegmentOverride] = Field(default_factory=list)
    personas: list[PersonaExpectation] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _reject_unsupported_and_secrets(cls, data: Any) -> Any:
        if isinstance(data, dict):
            for bad in _UNSUPPORTED_FIELDS:
                if bad in data:
                    raise ValueError(f"Unsupported FlagPack field '{bad}' is excluded from MVP scope.")
            _check_no_secrets(data)
        return data

    @model_validator(mode="after")
    def _validate_uniqueness(self) -> FlagPackPackage:
        seen_segments: set[str] = set()
        seen_priorities: set[int] = set()
        for ovr in self.overrides:
            if ovr.segment in seen_segments:
                raise ValueError(f"Duplicate segment override for '{ovr.segment}'.")
            if ovr.priority in seen_priorities:
                raise ValueError(f"Duplicate override priority '{ovr.priority}'.")
            seen_segments.add(ovr.segment)
            seen_priorities.add(ovr.priority)

        seen_personas: set[str] = set()
        for p in self.personas:
            if p.id in seen_personas:
                raise ValueError(f"Duplicate persona id '{p.id}'.")
            seen_personas.add(p.id)
        return self


def export_package_json(package: FlagPackPackage, path: str | Path | None = None) -> str:
    """Serialize a validated FlagPackPackage to canonical JSON."""
    payload = package.model_dump(mode="json")
    text = json.dumps(payload, indent=2, sort_keys=False) + "\n"
    if path is not None:
        Path(path).write_text(text, encoding="utf-8")
    return text


def load_package_json(source: str | Path) -> FlagPackPackage:
    """Load and validate a FlagPackPackage from a JSON string or file path."""
    if isinstance(source, Path) or (isinstance(source, str) and not source.lstrip().startswith("{")):
        raw = Path(source).read_text(encoding="utf-8")
    else:
        raw = source
    data = json.loads(raw)
    return FlagPackPackage.model_validate(data)
