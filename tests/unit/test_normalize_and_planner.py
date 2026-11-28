"""Unit tests for normalization, unsupported-feature rejection, and pure diff planning."""

import pytest

from flagpack.models import FlagPackPackage
from flagpack.normalize import UnsupportedConfigurationError, normalize_feature_config
from flagpack.planner import PlanningError, build_transfer_plan


def _pkg() -> FlagPackPackage:
    return FlagPackPackage.model_validate(
        {
            "schema_version": 1,
            "feature": "premium_checkout",
            "source": {"project": "flagpack-demo", "environment": "Development"},
            "default": {"enabled": False, "value": "legacy"},
            "overrides": [
                {"segment": "premium", "priority": 0, "enabled": True, "value": "modern"},
            ],
            "personas": [],
        }
    )


def _norm_dest(
    *,
    default_enabled=False,
    default_value="legacy",
    overrides=None,
    feature_meta_extra=None,
    state_extra=None,
):
    meta = {"id": 1, "name": "premium_checkout", "type": "STANDARD", "is_archived": False}
    if feature_meta_extra:
        meta.update(feature_meta_extra)

    default_state = {
        "id": 10,
        "enabled": default_enabled,
        "feature_state_value": {"type": "unicode", "string_value": default_value},
        "feature_segment": None,
        "identity": None,
        "multivariate_feature_state_values": [],
        "deleted_at": None,
    }
    if state_extra:
        default_state.update(state_extra)

    states = [default_state]
    fsegs = []
    for idx, ovr in enumerate(overrides or [], start=1):
        fseg_id = 100 + idx
        fsegs.append(
            {
                "id": fseg_id,
                "segment": ovr["segment_id"],
                "segment_name": ovr["segment"],
                "priority": ovr["priority"],
                "is_feature_specific": ovr.get("is_feature_specific", False),
            }
        )
        states.append(
            {
                "id": 200 + idx,
                "enabled": ovr["enabled"],
                "feature_state_value": {"type": "unicode", "string_value": ovr["value"]},
                "feature_segment": fseg_id,
                "identity": None,
                "multivariate_feature_state_values": [],
                "deleted_at": None,
            }
        )
    return normalize_feature_config("premium_checkout", "QA", meta, states, fsegs)


def test_normalize_rejects_multivariate_and_identity_overrides():
    with pytest.raises(UnsupportedConfigurationError, match="multivariate"):
        _norm_dest(feature_meta_extra={"multivariate_options": [{"id": 1}]})
    with pytest.raises(UnsupportedConfigurationError, match="identity overrides"):
        _norm_dest(state_extra={"identity": 99})
    with pytest.raises(UnsupportedConfigurationError, match="archived"):
        _norm_dest(feature_meta_extra={"is_archived": True})


def test_planner_unchanged_is_noop():
    dest = _norm_dest(
        default_enabled=False,
        default_value="legacy",
        overrides=[{"segment": "premium", "segment_id": 1, "priority": 0, "enabled": True, "value": "modern"}],
    )
    plan = build_transfer_plan(
        _pkg(),
        dest_project="flagpack-demo",
        dest_environment="QA",
        dest_config=dest,
        project_segments={"premium": 1},
    )
    assert not plan.has_changes
    assert all(r.action == "unchanged" for r in plan.diff_rows)


def test_planner_detects_missing_override_and_changed_default():
    dest = _norm_dest(default_enabled=True, default_value="other", overrides=[])
    plan = build_transfer_plan(
        _pkg(),
        dest_project="flagpack-demo",
        dest_environment="QA",
        dest_config=dest,
        project_segments={"premium": 1},
    )
    assert plan.has_changes
    assert [op.op_type for op in plan.operations] == ["update_default", "create_override"]


def test_planner_rejects_unsafe_targets_and_extra_overrides():
    dest = _norm_dest()
    with pytest.raises(PlanningError, match="identical"):
        build_transfer_plan(
            _pkg(),
            dest_project="flagpack-demo",
            dest_environment="Development",
            dest_config=dest,
            project_segments={"premium": 1},
            allowed_dest_envs={"Development", "QA"},
        )
    with pytest.raises(PlanningError, match="allowlist"):
        build_transfer_plan(
            _pkg(),
            dest_project="flagpack-demo",
            dest_environment="Production",
            dest_config=dest,
            project_segments={"premium": 1},
        )
    dest_extra = _norm_dest(
        overrides=[{"segment": "beta", "segment_id": 2, "priority": 0, "enabled": True, "value": "x"}]
    )
    with pytest.raises(PlanningError, match="unexpected segment overrides"):
        build_transfer_plan(
            _pkg(),
            dest_project="flagpack-demo",
            dest_environment="QA",
            dest_config=dest_extra,
            project_segments={"premium": 1, "beta": 2},
        )
    with pytest.raises(PlanningError, match="Segments not found"):
        build_transfer_plan(
            _pkg(),
            dest_project="flagpack-demo",
            dest_environment="QA",
            dest_config=dest,
            project_segments={},
        )
