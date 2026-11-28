"""Unit tests for UI state helpers, typed formatting, and preview invalidation."""

from flagpack.models import FlagPackPackage
from flagpack.ui_state import (
    compute_connection_key,
    compute_preview_key,
    compute_step_progress,
    default_demo_personas,
    format_typed_value,
    invalidate_on_connection_change,
    invalidate_preview_if_inputs_changed,
    reset_destination_workflow_state,
)


def _sample_pkg(feature="premium_checkout", env="Development") -> FlagPackPackage:
    return FlagPackPackage.model_validate(
        {
            "schema_version": 1,
            "feature": feature,
            "source": {"project": "flagpack-demo", "environment": env},
            "default": {"enabled": False, "value": "legacy"},
            "overrides": [],
            "personas": [],
        }
    )


def test_format_typed_value_distinguishes_false_zero_null_empty():
    assert format_typed_value(False) == "false (bool)"
    assert format_typed_value(0) == "0 (int)"
    assert format_typed_value(None) == "null"
    assert format_typed_value("") == '"" (empty str)'
    assert format_typed_value("modern") == '"modern" (str)'


def test_invalidate_preview_when_inputs_change():
    pkg1 = _sample_pkg()
    pkg2 = _sample_pkg(feature="other_flag")
    k1 = compute_preview_key(pkg1, "flagpack-demo", "QA")
    k2 = compute_preview_key(pkg2, "flagpack-demo", "QA")

    state = {
        "preview_key": k1,
        "transfer_plan": "PLAN",
        "confirm_apply": True,
        "apply_result": "RESULT",
        "qa_before_report": "BEFORE",
        "qa_after_report": "AFTER",
    }
    assert invalidate_preview_if_inputs_changed(state, k1) is False
    assert state["transfer_plan"] == "PLAN"

    assert invalidate_preview_if_inputs_changed(state, k2) is True
    assert state["transfer_plan"] is None
    assert state["confirm_apply"] is False
    assert state["apply_result"] is None
    assert state["qa_before_report"] is None
    assert state["qa_after_report"] is None


def test_compute_step_progress_transitions():
    assert compute_step_progress({})["Pack"] == "active"
    assert compute_step_progress({"package": object()})["Preview"] == "active"
    assert compute_step_progress({"package": object(), "transfer_plan": object()})["Apply"] == "active"
    assert compute_step_progress(
        {"package": object(), "transfer_plan": object(), "apply_result": object()}
    )["Verify"] == "active"
    assert compute_step_progress(
        {
            "package": object(),
            "transfer_plan": object(),
            "apply_result": object(),
            "qa_after_report": object(),
        }
    )["Verify"] == "done"


def test_default_demo_personas_for_premium_checkout():
    personas = default_demo_personas("premium_checkout")
    assert [p.id for p in personas] == [
        "flagpack-demo-premium",
        "flagpack-demo-free",
        "flagpack-demo-staff",
    ]
    assert default_demo_personas("other") == []


def test_reset_destination_workflow_state_clears_progress():
    state = {
        "package": object(),
        "preview_key": "abc",
        "transfer_plan": object(),
        "confirm_apply": True,
        "apply_result": object(),
        "qa_before_report": object(),
        "qa_after_report": object(),
    }
    assert compute_step_progress(state)["Verify"] == "done"

    reset_destination_workflow_state(state)
    assert state["preview_key"] is None
    assert state["transfer_plan"] is None
    assert state["confirm_apply"] is False
    assert state["apply_result"] is None
    assert state["qa_before_report"] is None
    assert state["qa_after_report"] is None
    progress = compute_step_progress(state)
    assert progress == {"Pack": "done", "Preview": "active", "Apply": "pending", "Verify": "pending"}


def test_invalidate_on_connection_change_clears_all_state():
    k1 = compute_connection_key("http://127.0.0.1:8000", "Token", "token", "tok1")
    k2 = compute_connection_key("http://127.0.0.1:8000", "Token", "token", "tok2")
    state = {
        "connection_key": k1,
        "package": object(),
        "personas": [object()],
        "personas_feature": "premium_checkout",
        "preview_key": "p1",
        "transfer_plan": object(),
        "confirm_apply": True,
        "apply_result": object(),
        "qa_before_report": object(),
        "qa_after_report": object(),
    }
    assert invalidate_on_connection_change(state, k1) is False
    assert invalidate_on_connection_change(state, k2) is True
    assert state["package"] is None
    assert state["personas"] == []
    assert state["transfer_plan"] is None
    assert state["confirm_apply"] is False
    assert state["apply_result"] is None
    assert state["qa_before_report"] is None
    assert state["qa_after_report"] is None
