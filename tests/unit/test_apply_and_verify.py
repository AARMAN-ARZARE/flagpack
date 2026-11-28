"""Unit tests for guarded apply (confirmation, stale, partial failure) and persona verification."""

from unittest.mock import MagicMock

import pytest

from flagpack.apply import ConfirmationRequiredError, StalePreviewError, apply_transfer_plan
from flagpack.client import FlagsmithClientError, redact_text
from flagpack.models import FlagPackPackage, FlagStateConfig, PersonaExpectation
from flagpack.normalize import normalize_feature_config
from flagpack.planner import build_transfer_plan
from flagpack.verify import verify_personas


def _setup_plan():
    pkg = FlagPackPackage.model_validate(
        {
            "schema_version": 1,
            "feature": "premium_checkout",
            "source": {"project": "flagpack-demo", "environment": "Development"},
            "default": {"enabled": True, "value": "modern-default"},
            "overrides": [
                {"segment": "premium", "priority": 0, "enabled": True, "value": "modern"},
            ],
            "personas": [],
        }
    )
    meta = {"id": 1, "name": "premium_checkout", "type": "STANDARD", "is_archived": False}
    fs = [
        {
            "id": 10,
            "enabled": False,
            "feature_state_value": {"type": "unicode", "string_value": "legacy"},
            "feature_segment": None,
            "identity": None,
            "multivariate_feature_state_values": [],
            "deleted_at": None,
        },
        {
            "id": 11,
            "enabled": False,
            "feature_state_value": {"type": "unicode", "string_value": "legacy"},
            "feature_segment": 100,
            "identity": None,
            "multivariate_feature_state_values": [],
            "deleted_at": None,
        },
    ]
    fsegs = [{"id": 100, "segment": 1, "segment_name": "premium", "priority": 0, "is_feature_specific": False}]
    dest_cfg = normalize_feature_config("premium_checkout", "QA", meta, fs, fsegs)
    plan = build_transfer_plan(
        pkg,
        dest_project="flagpack-demo",
        dest_environment="QA",
        dest_config=dest_cfg,
        project_segments={"premium": 1},
    )
    return plan, meta, fs, fsegs


def test_apply_requires_confirmation():
    plan, meta, _, _ = _setup_plan()
    client = MagicMock()
    with pytest.raises(ConfirmationRequiredError):
        apply_transfer_plan(
            client, plan, feature_meta=meta, dest_env_id=2, dest_env_key="env.qa", feature_id=1, confirmed=False
        )
    client.read_feature_states_and_segments.assert_not_called()


def test_apply_aborts_on_stale_preview():
    plan, meta, fs, fsegs = _setup_plan()
    mutated_fs = [dict(fs[0], enabled=True), fs[1]]
    client = MagicMock()
    client.read_feature_states_and_segments.return_value = (mutated_fs, fsegs)

    with pytest.raises(StalePreviewError, match="changed since preview"):
        apply_transfer_plan(
            client, plan, feature_meta=meta, dest_env_id=2, dest_env_key="env.qa", feature_id=1, confirmed=True
        )
    client.update_default_feature_state.assert_not_called()


def test_apply_partial_failure_stops_and_rereads():
    plan, meta, fs, fsegs = _setup_plan()
    after_default_fs = [
        dict(fs[0], enabled=True, feature_state_value={"type": "unicode", "string_value": "modern-default"}),
        fs[1],
    ]
    client = MagicMock()
    client.read_feature_states_and_segments.side_effect = [(fs, fsegs), (after_default_fs, fsegs)]
    client.update_default_feature_state.return_value = {}
    client.update_segment_override.side_effect = FlagsmithClientError("HTTP 500 on PATCH", status_code=500)

    res = apply_transfer_plan(
        client, plan, feature_meta=meta, dest_env_id=2, dest_env_key="env.qa", feature_id=1, confirmed=True
    )
    assert res.status == "partial_failure"
    assert len(res.completed_ops) == 1
    assert res.completed_ops[0].op_type == "update_default"
    assert len(res.remaining_ops) == 1
    assert res.remaining_ops[0].op_type == "update_override"
    assert res.actual_after_snapshot["default"]["enabled"] is True


def test_verify_distinguishes_typed_mismatch_missing_and_error():
    client = MagicMock()
    client.evaluate_persona.side_effect = [
        {"flags": [{"feature": {"name": "premium_checkout"}, "enabled": True, "feature_state_value": "modern"}]},
        {"flags": [{"feature": {"name": "premium_checkout"}, "enabled": False, "feature_state_value": 0}]},
        {"flags": []},
        FlagsmithClientError(redact_text("Timeout calling with Token secret123", ["secret123"])),
    ]
    personas = [
        PersonaExpectation(id="p1", traits={}, expected=FlagStateConfig(enabled=True, value="modern")),
        PersonaExpectation(id="p2", traits={}, expected=FlagStateConfig(enabled=False, value=False)),
        PersonaExpectation(id="p3", traits={}, expected=FlagStateConfig(enabled=True, value="modern")),
        PersonaExpectation(id="p4", traits={}, expected=FlagStateConfig(enabled=True, value="modern")),
    ]
    report = verify_personas(client, env_key="env.qa", env_name="QA", feature_name="premium_checkout", personas=personas)
    assert [r.status for r in report.results] == ["PASS", "FAIL", "MISSING_FLAG", "ERROR"]
    assert "secret123" not in (report.results[3].error or "")
