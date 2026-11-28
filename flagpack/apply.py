"""Guarded configuration application engine with stale detection and partial-failure reporting."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from flagpack.client import FlagsmithClient
from flagpack.normalize import normalize_feature_config
from flagpack.planner import PlannedOperation, TransferPlan


class ConfirmationRequiredError(RuntimeError):
    """Raised if apply is attempted without explicit user confirmation."""


class StalePreviewError(RuntimeError):
    """Raised when destination state changed between preview and apply."""


@dataclass(frozen=True)
class ApplyResult:
    status: Literal["no_op", "success", "partial_failure"]
    completed_ops: tuple[PlannedOperation, ...]
    remaining_ops: tuple[PlannedOperation, ...]
    error: str | None
    before_snapshot: dict[str, Any]
    actual_after_snapshot: dict[str, Any] | None


def apply_transfer_plan(
    client: FlagsmithClient,
    plan: TransferPlan,
    *,
    feature_meta: dict[str, Any],
    dest_env_id: int,
    dest_env_key: str,
    feature_id: int,
    confirmed: bool,
) -> ApplyResult:
    """Apply a TransferPlan after confirmation and stale-state re-verification."""
    if not confirmed:
        raise ConfirmationRequiredError("Explicit confirmation is required before applying changes.")

    # Re-read destination immediately before writing to detect stale preview
    fs_list, fseg_list = client.read_feature_states_and_segments(dest_env_id, feature_id)
    current_dest = normalize_feature_config(
        plan.feature, plan.dest_environment, feature_meta, fs_list, fseg_list
    )
    if current_dest.fingerprint != plan.dest_fingerprint:
        raise StalePreviewError(
            f"Destination '{plan.dest_environment}' changed since preview "
            f"(expected {plan.dest_fingerprint[:12]}, got {current_dest.fingerprint[:12]}). "
            "Re-run preview before applying."
        )

    if not plan.has_changes:
        return ApplyResult(
            status="no_op",
            completed_ops=(),
            remaining_ops=(),
            error=None,
            before_snapshot=plan.before_snapshot,
            actual_after_snapshot=current_dest.to_snapshot_dict(),
        )

    completed: list[PlannedOperation] = []
    ops = list(plan.operations)

    for idx, op in enumerate(ops):
        try:
            if op.op_type == "update_default":
                client.update_default_feature_state(
                    env_key=dest_env_key,
                    feature_state_id=op.metadata["feature_state_id"],
                    feature_id=feature_id,
                    enabled=op.after["enabled"],
                    value=op.after["value"],
                )
            elif op.op_type == "update_override":
                client.update_segment_override(
                    feature_state_id=op.metadata["feature_state_id"],
                    environment_id=dest_env_id,
                    feature_id=feature_id,
                    enabled=op.after["enabled"],
                    value=op.after["value"],
                )
            elif op.op_type == "create_override":
                client.create_segment_override(
                    env_key=dest_env_key,
                    feature_id=feature_id,
                    segment_id=op.metadata["segment_id"],
                    priority=op.after["priority"],
                    enabled=op.after["enabled"],
                    value=op.after["value"],
                )
            elif op.op_type == "update_priorities":
                client.update_segment_priorities(op.metadata["priorities"])
            completed.append(op)
        except Exception as exc:
            # Stop immediately on first failure and re-read actual destination state
            actual_after: dict[str, Any] | None = None
            try:
                post_fs, post_fseg = client.read_feature_states_and_segments(dest_env_id, feature_id)
                actual_after = normalize_feature_config(
                    plan.feature, plan.dest_environment, feature_meta, post_fs, post_fseg
                ).to_snapshot_dict()
            except Exception:
                actual_after = None

            return ApplyResult(
                status="partial_failure",
                completed_ops=tuple(completed),
                remaining_ops=tuple(ops[idx:]),
                error=str(exc),
                before_snapshot=plan.before_snapshot,
                actual_after_snapshot=actual_after,
            )

    # Re-read destination after all writes succeed
    post_fs, post_fseg = client.read_feature_states_and_segments(dest_env_id, feature_id)
    verified_after = normalize_feature_config(
        plan.feature, plan.dest_environment, feature_meta, post_fs, post_fseg
    ).to_snapshot_dict()

    return ApplyResult(
        status="success",
        completed_ops=tuple(completed),
        remaining_ops=(),
        error=None,
        before_snapshot=plan.before_snapshot,
        actual_after_snapshot=verified_after,
    )
