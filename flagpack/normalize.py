"""Normalization, unsupported-feature detection, and deterministic fingerprinting."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from flagpack.models import FlagStateConfig, ScalarValue, SegmentOverride


class UnsupportedConfigurationError(ValueError):
    """Raised when a Flagsmith feature configuration uses out-of-scope semantics."""


def parse_feature_state_value(raw_value: Any) -> ScalarValue:
    """Extract a typed ScalarValue from Flagsmith's scalar or FeatureStateValue dict."""
    if raw_value is None or isinstance(raw_value, (bool, int, float, str)):
        return raw_value
    if isinstance(raw_value, dict):
        vtype = raw_value.get("type")
        if vtype == "unicode":
            return raw_value.get("string_value")
        if vtype == "int":
            return raw_value.get("integer_value")
        if vtype == "bool":
            return raw_value.get("boolean_value")
        raise UnsupportedConfigurationError(f"Unsupported Flagsmith value type: {vtype!r}")
    raise UnsupportedConfigurationError(f"Unsupported Flagsmith value payload: {type(raw_value).__name__}")


def to_flagsmith_value_payload(value: ScalarValue) -> dict[str, Any]:
    """Convert a typed ScalarValue into Flagsmith's FeatureStateValue object."""
    if isinstance(value, bool):
        return {"type": "bool", "boolean_value": value, "string_value": None, "integer_value": None}
    if isinstance(value, int):
        return {"type": "int", "integer_value": value, "string_value": None, "boolean_value": None}
    if isinstance(value, float):
        raise UnsupportedConfigurationError(
            "Float feature values are not supported by Flagsmith FeatureStateValue MVP schema."
        )
    return {"type": "unicode", "string_value": value, "integer_value": None, "boolean_value": None}


@dataclass(frozen=True)
class NormalizedOverride:
    segment: str
    segment_id: int
    priority: int
    enabled: bool
    value: ScalarValue
    feature_state_id: int
    feature_segment_id: int


@dataclass(frozen=True)
class NormalizedFeatureConfig:
    feature: str
    environment: str
    default_feature_state_id: int
    default: FlagStateConfig
    overrides: tuple[NormalizedOverride, ...]
    fingerprint: str

    def to_snapshot_dict(self) -> dict[str, Any]:
        return {
            "feature": self.feature,
            "environment": self.environment,
            "fingerprint": self.fingerprint,
            "default": {"enabled": self.default.enabled, "value": self.default.value},
            "overrides": [
                {
                    "segment": o.segment,
                    "priority": o.priority,
                    "enabled": o.enabled,
                    "value": o.value,
                }
                for o in self.overrides
            ],
        }


def compute_fingerprint(default: FlagStateConfig, overrides: list[SegmentOverride] | tuple[NormalizedOverride, ...]) -> str:
    canonical = {
        "default": {
            "enabled": default.enabled,
            "value_type": type(default.value).__name__,
            "value": default.value,
        },
        "overrides": [
            {
                "segment": o.segment,
                "priority": o.priority,
                "enabled": o.enabled,
                "value_type": type(o.value).__name__,
                "value": o.value,
            }
            for o in sorted(overrides, key=lambda x: (x.priority, x.segment))
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def normalize_feature_config(
    feature_name: str,
    env_name: str,
    feature_meta: dict[str, Any],
    feature_states: list[dict[str, Any]],
    feature_segments: list[dict[str, Any]],
) -> NormalizedFeatureConfig:
    """Validate and normalize Flagsmith feature states and segment overrides."""
    if feature_meta.get("is_archived"):
        raise UnsupportedConfigurationError(f"Feature '{feature_name}' is archived.")
    if feature_meta.get("type") not in (None, "STANDARD"):
        raise UnsupportedConfigurationError(
            f"Feature '{feature_name}' has unsupported type {feature_meta.get('type')!r} (only STANDARD is supported)."
        )
    if feature_meta.get("multivariate_options"):
        raise UnsupportedConfigurationError(
            f"Feature '{feature_name}' has multivariate options, which are excluded from MVP scope."
        )

    fseg_by_id = {fs["id"]: fs for fs in feature_segments}
    default_state: dict[str, Any] | None = None
    norm_overrides: list[NormalizedOverride] = []

    for st in feature_states:
        if st.get("deleted_at") is not None:
            continue
        if st.get("identity") is not None:
            raise UnsupportedConfigurationError(
                f"Feature '{feature_name}' in '{env_name}' has identity overrides, which are excluded from MVP scope."
            )
        if st.get("multivariate_feature_state_values"):
            raise UnsupportedConfigurationError(
                f"Feature '{feature_name}' in '{env_name}' has multivariate values, which are excluded from MVP scope."
            )

        fseg_id = st.get("feature_segment")
        val = parse_feature_state_value(st.get("feature_state_value"))
        if fseg_id is None:
            if default_state is not None:
                raise UnsupportedConfigurationError(
                    f"Multiple default feature states found for '{feature_name}' in '{env_name}'."
                )
            default_state = st
        else:
            fseg = fseg_by_id.get(fseg_id)
            if fseg is None:
                raise UnsupportedConfigurationError(
                    f"FeatureState {st['id']} references unknown feature_segment {fseg_id}."
                )
            if fseg.get("is_feature_specific"):
                raise UnsupportedConfigurationError(
                    f"Feature-specific segment '{fseg.get('segment_name')}' is not a shared project segment."
                )
            norm_overrides.append(
                NormalizedOverride(
                    segment=fseg["segment_name"],
                    segment_id=fseg["segment"],
                    priority=int(fseg["priority"]),
                    enabled=bool(st["enabled"]),
                    value=val,
                    feature_state_id=st["id"],
                    feature_segment_id=fseg_id,
                )
            )

    if default_state is None:
        raise UnsupportedConfigurationError(
            f"No default feature state found for '{feature_name}' in '{env_name}'."
        )

    default_cfg = FlagStateConfig(
        enabled=bool(default_state["enabled"]),
        value=parse_feature_state_value(default_state.get("feature_state_value")),
    )
    sorted_overrides = tuple(sorted(norm_overrides, key=lambda o: (o.priority, o.segment)))
    fp = compute_fingerprint(default_cfg, sorted_overrides)
    return NormalizedFeatureConfig(
        feature=feature_name,
        environment=env_name,
        default_feature_state_id=default_state["id"],
        default=default_cfg,
        overrides=sorted_overrides,
        fingerprint=fp,
    )
