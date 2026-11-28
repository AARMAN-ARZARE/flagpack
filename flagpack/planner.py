"""Pure read-only diff planner and destination safety checks."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from flagpack.models import FlagPackPackage, FlagStateConfig, ScalarValue, SegmentOverride
from flagpack.normalize import NormalizedFeatureConfig, NormalizedOverride


class PlanningError(ValueError):
    """Raised when source/destination selection or overrides violate MVP safety rules."""


@dataclass(frozen=True)
class PlannedOperation:
    op_type: Literal["update_default", "create_override", "update_override", "update_priorities"]
    target: str
    before: dict[str, Any] | None
    after: dict[str, Any]
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DiffRow:
    scope: str
    action: Literal["unchanged", "update", "create"]
    before_enabled: bool | None
    before_value: ScalarValue
    before_priority: int | None
    after_enabled: bool
    after_value: ScalarValue
    after_priority: int | None


@dataclass(frozen=True)
class TransferPlan:
    feature: str
    source_project: str
    source_environment: str
    dest_environment: str
    dest_fingerprint: str
    before_snapshot: dict[str, Any]
    diff_rows: tuple[DiffRow, ...]
    operations: tuple[PlannedOperation, ...]

    @property
    def has_changes(self) -> bool:
        return len(self.operations) > 0


def _typed_equal(a: ScalarValue, b: ScalarValue) -> bool:
    return type(a) is type(b) and a == b


def build_transfer_plan(
    package: FlagPackPackage,
    *,
    dest_project: str,
    dest_environment: str,
    dest_config: NormalizedFeatureConfig,
    project_segments: dict[str, int],
    allowed_dest_envs: set[str] | None = None,
) -> TransferPlan:
    """Compare package against destination config without performing any writes."""
    allowlist = allowed_dest_envs if allowed_dest_envs is not None else {"QA"}

    if package.source.project != dest_project:
        raise PlanningError(
            f"Cross-project transfer is excluded: package source '{package.source.project}' != '{dest_project}'."
        )
    if package.source.environment == dest_environment:
        raise PlanningError(
            f"Source and destination environments cannot be identical ('{dest_environment}')."
        )
    if dest_environment not in allowlist:
        raise PlanningError(
            f"Destination environment '{dest_environment}' is not in disposable allowlist {sorted(allowlist)}."
        )
    if package.feature != dest_config.feature:
        raise PlanningError(
            f"Feature mismatch: package '{package.feature}' != destination '{dest_config.feature}'."
        )

    dest_by_segment: dict[str, NormalizedOverride] = {o.segment: o for o in dest_config.overrides}
    pkg_segments: set[str] = {o.segment for o in package.overrides}

    # Reject unexpected/extra overrides in destination rather than silently dropping them
    extra_dest = sorted(set(dest_by_segment.keys()) - pkg_segments)
    if extra_dest:
        raise PlanningError(
            f"Destination '{dest_environment}' has unexpected segment overrides not in package: {extra_dest}."
        )

    # Ensure every package segment exists in the project
    missing_segments = sorted(s for s in pkg_segments if s not in project_segments)
    if missing_segments:
        raise PlanningError(
            f"Segments not found in project '{dest_project}': {missing_segments}."
        )

    diff_rows: list[DiffRow] = []
    operations: list[PlannedOperation] = []

    # 1. Default state comparison
    def_unchanged = (
        dest_config.default.enabled == package.default.enabled
        and _typed_equal(dest_config.default.value, package.default.value)
    )
    diff_rows.append(
        DiffRow(
            scope="default",
            action="unchanged" if def_unchanged else "update",
            before_enabled=dest_config.default.enabled,
            before_value=dest_config.default.value,
            before_priority=None,
            after_enabled=package.default.enabled,
            after_value=package.default.value,
            after_priority=None,
        )
    )
    if not def_unchanged:
        operations.append(
            PlannedOperation(
                op_type="update_default",
                target="default",
                before={"enabled": dest_config.default.enabled, "value": dest_config.default.value},
                after={"enabled": package.default.enabled, "value": package.default.value},
                metadata={"feature_state_id": dest_config.default_feature_state_id},
            )
        )

    # 2. Segment overrides comparison (in package priority order)
    priority_updates: list[dict[str, int]] = []
    for ovr in sorted(package.overrides, key=lambda o: (o.priority, o.segment)):
        seg_id = project_segments[ovr.segment]
        existing = dest_by_segment.get(ovr.segment)
        if existing is None:
            diff_rows.append(
                DiffRow(
                    scope=f"segment:{ovr.segment}",
                    action="create",
                    before_enabled=None,
                    before_value=None,
                    before_priority=None,
                    after_enabled=ovr.enabled,
                    after_value=ovr.value,
                    after_priority=ovr.priority,
                )
            )
            operations.append(
                PlannedOperation(
                    op_type="create_override",
                    target=ovr.segment,
                    before=None,
                    after={"enabled": ovr.enabled, "value": ovr.value, "priority": ovr.priority},
                    metadata={"segment_id": seg_id},
                )
            )
        else:
            state_match = (
                existing.enabled == ovr.enabled
                and _typed_equal(existing.value, ovr.value)
                and existing.priority == ovr.priority
            )
            diff_rows.append(
                DiffRow(
                    scope=f"segment:{ovr.segment}",
                    action="unchanged" if state_match else "update",
                    before_enabled=existing.enabled,
                    before_value=existing.value,
                    before_priority=existing.priority,
                    after_enabled=ovr.enabled,
                    after_value=ovr.value,
                    after_priority=ovr.priority,
                )
            )
            if existing.enabled != ovr.enabled or not _typed_equal(existing.value, ovr.value):
                operations.append(
                    PlannedOperation(
                        op_type="update_override",
                        target=ovr.segment,
                        before={"enabled": existing.enabled, "value": existing.value},
                        after={"enabled": ovr.enabled, "value": ovr.value},
                        metadata={"feature_state_id": existing.feature_state_id, "segment_id": seg_id},
                    )
                )
            if existing.priority != ovr.priority:
                priority_updates.append({"id": existing.feature_segment_id, "priority": ovr.priority})

    if priority_updates:
        operations.append(
            PlannedOperation(
                op_type="update_priorities",
                target="override_priorities",
                before=None,
                after={"priorities": priority_updates},
                metadata={"priorities": priority_updates},
            )
        )

    return TransferPlan(
        feature=package.feature,
        source_project=package.source.project,
        source_environment=package.source.environment,
        dest_environment=dest_environment,
        dest_fingerprint=dest_config.fingerprint,
        before_snapshot=dest_config.to_snapshot_dict(),
        diff_rows=tuple(diff_rows),
        operations=tuple(operations),
    )
