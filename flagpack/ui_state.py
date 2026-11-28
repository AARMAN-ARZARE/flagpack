"""Pure UI state, formatting, and rerun-safety helpers for the FlagPack Streamlit app."""

from __future__ import annotations

import hashlib
from typing import Any

from flagpack.models import FlagPackPackage, FlagStateConfig, PersonaExpectation, ScalarValue


def format_typed_value(value: ScalarValue) -> str:
    """Render scalar values so false, 0, null, and empty string are visually distinct."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true (bool)" if value else "false (bool)"
    if isinstance(value, int):
        return f"{value} (int)"
    if isinstance(value, float):
        return f"{value} (float)"
    if value == "":
        return '"" (empty str)'
    return f'"{value}" (str)'


def default_demo_personas(feature_name: str) -> list[PersonaExpectation]:
    """Return the pre-seeded synthetic personas for the premium_checkout demo fixture."""
    if feature_name == "premium_checkout":
        return [
            PersonaExpectation(
                id="flagpack-demo-premium",
                traits={"plan": "premium"},
                expected=FlagStateConfig(enabled=True, value="modern"),
            ),
            PersonaExpectation(
                id="flagpack-demo-free",
                traits={"plan": "free"},
                expected=FlagStateConfig(enabled=False, value="legacy"),
            ),
            PersonaExpectation(
                id="flagpack-demo-staff",
                traits={"role": "staff"},
                expected=FlagStateConfig(enabled=True, value="modern"),
            ),
        ]
    return []


def compute_connection_key(base_url: str, auth_mode: str, identity_hint: str, secret: str) -> str:
    """Hash connection inputs without storing raw secrets in session state."""
    raw = f"{base_url.rstrip('/')}|{auth_mode}|{identity_hint}|{secret}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def invalidate_on_connection_change(state: dict[str, Any], new_conn_key: str) -> bool:
    """Clear all workspace/workflow state when the Flagsmith connection or credential changes."""
    if state.get("connection_key") != new_conn_key:
        state["connection_key"] = new_conn_key
        state["package"] = None
        state["personas"] = []
        state["personas_feature"] = None
        state["preview_key"] = None
        state["transfer_plan"] = None
        state["confirm_apply"] = False
        state["apply_result"] = None
        state["qa_before_report"] = None
        state["qa_after_report"] = None
        return True
    return False


def reset_destination_workflow_state(state: dict[str, Any]) -> None:
    """Clear destination preview, confirmation, apply, and verification state after a QA fixture reset."""
    state["preview_key"] = None
    state["transfer_plan"] = None
    state["confirm_apply"] = False
    state["apply_result"] = None
    state["qa_before_report"] = None
    state["qa_after_report"] = None


def compute_preview_key(package: FlagPackPackage, dest_project: str, dest_environment: str) -> str:
    """Compute a stable key so any input change invalidates stale previews/confirmations."""
    raw = f"{package.model_dump_json()}|{dest_project}|{dest_environment}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def invalidate_preview_if_inputs_changed(state: dict[str, Any], new_key: str) -> bool:
    """Clear cached preview, confirmation, and apply state if inputs changed. Returns True if cleared."""
    if state.get("preview_key") != new_key:
        state["preview_key"] = new_key
        state["transfer_plan"] = None
        state["confirm_apply"] = False
        state["apply_result"] = None
        state["qa_before_report"] = None
        state["qa_after_report"] = None
        return True
    return False


def compute_step_progress(state: dict[str, Any]) -> dict[str, str]:
    """Return status ('done', 'active', 'pending') for Pack, Preview, Apply, Verify."""
    has_pkg = state.get("package") is not None
    has_plan = state.get("transfer_plan") is not None
    has_apply = state.get("apply_result") is not None
    has_after = state.get("qa_after_report") is not None

    if not has_pkg:
        return {"Pack": "active", "Preview": "pending", "Apply": "pending", "Verify": "pending"}
    if not has_plan:
        return {"Pack": "done", "Preview": "active", "Apply": "pending", "Verify": "pending"}
    if not has_apply:
        return {"Pack": "done", "Preview": "done", "Apply": "active", "Verify": "pending"}
    if not has_after:
        return {"Pack": "done", "Preview": "done", "Apply": "done", "Verify": "active"}
    return {"Pack": "done", "Preview": "done", "Apply": "done", "Verify": "done"}
