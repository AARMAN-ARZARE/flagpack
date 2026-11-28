"""High-level Pack helper: read source feature config and export validated FlagPackPackage."""

from __future__ import annotations

from datetime import datetime, timezone

from flagpack.client import FlagsmithClient
from flagpack.models import (
    FlagPackPackage,
    PersonaExpectation,
    SegmentOverride,
    SourceProvenance,
)
from flagpack.normalize import normalize_feature_config


def pack_feature(
    client: FlagsmithClient,
    *,
    project_name: str,
    source_env_name: str,
    feature_name: str,
    personas: list[PersonaExpectation],
) -> FlagPackPackage:
    """Read a supported feature configuration from Flagsmith and build a FlagPackPackage."""
    health = client.health_check()
    project = client.get_project_by_name(project_name)
    env = client.get_environment_by_name(project["id"], source_env_name)
    feature = client.get_feature_by_name(project["id"], feature_name)
    fs_list, fseg_list = client.read_feature_states_and_segments(env["id"], feature["id"])
    norm = normalize_feature_config(feature_name, source_env_name, feature, fs_list, fseg_list)

    return FlagPackPackage(
        schema_version=1,
        feature=feature_name,
        source=SourceProvenance(
            project=project_name,
            environment=source_env_name,
            flagsmith_version=health.get("flagsmith_version"),
            exported_at=datetime.now(timezone.utc).isoformat(),
        ),
        default=norm.default,
        overrides=[
            SegmentOverride(
                segment=o.segment,
                priority=o.priority,
                enabled=o.enabled,
                value=o.value,
            )
            for o in norm.overrides
        ],
        personas=personas,
    )
