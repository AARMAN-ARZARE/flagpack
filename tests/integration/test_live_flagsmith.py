"""Live integration tests against disposable self-hosted Flagsmith (http://localhost:8000)."""

from __future__ import annotations

import os
import requests
import pytest

from flagpack.apply import StalePreviewError, apply_transfer_plan
from flagpack.client import FlagsmithClient
from flagpack.models import FlagStateConfig, PersonaExpectation, export_package_json, load_package_json
from flagpack.normalize import normalize_feature_config
from flagpack.pack import pack_feature
from flagpack.planner import build_transfer_plan
from flagpack.verify import verify_personas

BASE_URL = os.environ.get("FLAGSMITH_BASE_URL", "http://127.0.0.1:8000")


def _get_live_client() -> FlagsmithClient:
    token = os.environ.get("FLAGSMITH_API_TOKEN", "").strip()
    if token:
        return FlagsmithClient(BASE_URL, token)
    email = os.environ.get("FLAGSMITH_DEMO_EMAIL", "").strip()
    password = os.environ.get("FLAGSMITH_DEMO_PASSWORD", "").strip()
    if not email or not password:
        pytest.skip(
            "Set FLAGSMITH_API_TOKEN or (FLAGSMITH_DEMO_EMAIL and FLAGSMITH_DEMO_PASSWORD) to run live tests."
        )
    resp = requests.post(
        f"{BASE_URL}/api/v1/auth/login/",
        json={"email": email, "password": password},
        timeout=10,
    )
    resp.raise_for_status()
    return FlagsmithClient(BASE_URL, resp.json()["key"])


def _restore_qa_demo_state(client: FlagsmithClient, project_id: int, qa_env: dict, feature: dict) -> None:
    fs_list, fseg_list = client.read_feature_states_and_segments(qa_env["id"], feature["id"])
    norm = normalize_feature_config("premium_checkout", "QA", feature, fs_list, fseg_list)
    client.update_default_feature_state(
        qa_env["api_key"], norm.default_feature_state_id, feature["id"], False, "legacy"
    )
    for ovr in norm.overrides:
        client.update_segment_override(
            ovr.feature_state_id, qa_env["id"], feature["id"], False, "legacy"
        )


def test_live_end_to_end_workflow_and_idempotency(tmp_path):
    client = _get_live_client()
    project = client.get_project_by_name("flagpack-demo")
    dev_env = client.get_environment_by_name(project["id"], "Development")
    qa_env = client.get_environment_by_name(project["id"], "QA")
    feature = client.get_feature_by_name(project["id"], "premium_checkout")
    segments = client.get_project_segments(project["id"])

    personas = [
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

    try:
        _restore_qa_demo_state(client, project["id"], qa_env, feature)

        # 1. Verify source (3/3) and initial QA (1/3)
        dev_report = verify_personas(
            client, env_key=dev_env["api_key"], env_name="Development", feature_name="premium_checkout", personas=personas
        )
        assert dev_report.passed_count == 3

        qa_before = verify_personas(
            client, env_key=qa_env["api_key"], env_name="QA", feature_name="premium_checkout", personas=personas
        )
        assert qa_before.passed_count == 1
        assert qa_before.failed_count == 2

        # 2. Pack from Development and round-trip through JSON
        pkg = pack_feature(
            client,
            project_name="flagpack-demo",
            source_env_name="Development",
            feature_name="premium_checkout",
            personas=personas,
        )
        pkg_path = tmp_path / "premium_checkout.flagpack.json"
        export_package_json(pkg, pkg_path)
        reloaded = load_package_json(pkg_path)

        # 3. Preview against QA (must perform zero writes)
        fs_before, fseg_before = client.read_feature_states_and_segments(qa_env["id"], feature["id"])
        dest_norm = normalize_feature_config("premium_checkout", "QA", feature, fs_before, fseg_before)
        plan = build_transfer_plan(
            reloaded,
            dest_project="flagpack-demo",
            dest_environment="QA",
            dest_config=dest_norm,
            project_segments=segments,
        )
        assert plan.has_changes

        fs_check, fseg_check = client.read_feature_states_and_segments(qa_env["id"], feature["id"])
        dest_after_preview = normalize_feature_config("premium_checkout", "QA", feature, fs_check, fseg_check)
        assert dest_after_preview.fingerprint == dest_norm.fingerprint

        # 4. Apply to QA and re-verify (3/3)
        apply_res = apply_transfer_plan(
            client,
            plan,
            feature_meta=feature,
            dest_env_id=qa_env["id"],
            dest_env_key=qa_env["api_key"],
            feature_id=feature["id"],
            confirmed=True,
        )
        assert apply_res.status == "success"

        qa_after = verify_personas(
            client, env_key=qa_env["api_key"], env_name="QA", feature_name="premium_checkout", personas=personas
        )
        assert qa_after.all_passed

        # 5. Apply same package a second time -> no_op (idempotent)
        fs2, fseg2 = client.read_feature_states_and_segments(qa_env["id"], feature["id"])
        dest_norm2 = normalize_feature_config("premium_checkout", "QA", feature, fs2, fseg2)
        plan2 = build_transfer_plan(
            reloaded,
            dest_project="flagpack-demo",
            dest_environment="QA",
            dest_config=dest_norm2,
            project_segments=segments,
        )
        assert not plan2.has_changes
        apply_res2 = apply_transfer_plan(
            client,
            plan2,
            feature_meta=feature,
            dest_env_id=qa_env["id"],
            dest_env_key=qa_env["api_key"],
            feature_id=feature["id"],
            confirmed=True,
        )
        assert apply_res2.status == "no_op"

        # 6. Verify transient=True did not persist synthetic identities
        assert len(client.list_environment_identities(qa_env["api_key"])) == 0

        # 7. Test stale preview detection live
        plan_stale = build_transfer_plan(
            reloaded,
            dest_project="flagpack-demo",
            dest_environment="QA",
            dest_config=dest_norm2,
            project_segments=segments,
        )
        client.update_default_feature_state(
            qa_env["api_key"], dest_norm2.default_feature_state_id, feature["id"], True, "drift"
        )
        with pytest.raises(StalePreviewError):
            apply_transfer_plan(
                client,
                plan_stale,
                feature_meta=feature,
                dest_env_id=qa_env["id"],
                dest_env_key=qa_env["api_key"],
                feature_id=feature["id"],
                confirmed=True,
            )
    finally:
        # Always restore QA demo state and verify restoration
        _restore_qa_demo_state(client, project["id"], qa_env, feature)
        restored = verify_personas(
            client, env_key=qa_env["api_key"], env_name="QA", feature_name="premium_checkout", personas=personas
        )
        assert restored.passed_count == 1
        assert restored.failed_count == 2


def test_live_priority_conflict_and_missing_destination_override():
    """Verify priority ordering on overlapping segments and create_override when QA lacks overrides."""
    client = _get_live_client()
    project = client.get_project_by_name("flagpack-demo")
    dev_env = client.get_environment_by_name(project["id"], "Development")
    qa_env = client.get_environment_by_name(project["id"], "QA")
    segments = client.get_project_segments(project["id"])

    # Create or reuse a disposable feature without QA overrides
    feat_name = "priority_conflict_test"
    try:
        feat = client.get_feature_by_name(project["id"], feat_name)
    except Exception:
        _, feat, _ = client._request(
            "POST",
            f"/api/v1/projects/{project['id']}/features/",
            json_body={
                "name": feat_name,
                "type": "STANDARD",
                "default_enabled": False,
                "initial_value": "default-val",
            },
        )

    # Seed Development with conflicting priorities: premium (priority 0 -> "tier-a"), staff (priority 1 -> "tier-b")
    dev_fs, dev_fseg = client.read_feature_states_and_segments(dev_env["id"], feat["id"])
    dev_norm = normalize_feature_config(feat_name, "Development", feat, dev_fs, dev_fseg)
    dev_seg_names = {o.segment for o in dev_norm.overrides}
    if "premium" not in dev_seg_names:
        client.create_segment_override(dev_env["api_key"], feat["id"], segments["premium"], 0, True, "tier-a")
    if "staff" not in dev_seg_names:
        client.create_segment_override(dev_env["api_key"], feat["id"], segments["staff"], 1, True, "tier-b")

    # Persona matching BOTH segments (plan=premium AND role=staff) -> priority 0 ("tier-a") must win
    overlap_personas = [
        PersonaExpectation(
            id="flagpack-demo-overlap",
            traits={"plan": "premium", "role": "staff"},
            expected=FlagStateConfig(enabled=True, value="tier-a"),
        )
    ]

    pkg = pack_feature(
        client,
        project_name="flagpack-demo",
        source_env_name="Development",
        feature_name=feat_name,
        personas=overlap_personas,
    )
    assert [o.segment for o in pkg.overrides] == ["premium", "staff"]
    assert [o.priority for o in pkg.overrides] == [0, 1]

    # QA starts with NO overrides for priority_conflict_test (tests create_override)
    qa_fs, qa_fseg = client.read_feature_states_and_segments(qa_env["id"], feat["id"])
    qa_norm = normalize_feature_config(feat_name, "QA", feat, qa_fs, qa_fseg)
    plan = build_transfer_plan(
        pkg,
        dest_project="flagpack-demo",
        dest_environment="QA",
        dest_config=qa_norm,
        project_segments=segments,
    )
    apply_res = apply_transfer_plan(
        client,
        plan,
        feature_meta=feat,
        dest_env_id=qa_env["id"],
        dest_env_key=qa_env["api_key"],
        feature_id=feat["id"],
        confirmed=True,
    )
    assert apply_res.status in ("success", "no_op")

    qa_report = verify_personas(
        client,
        env_key=qa_env["api_key"],
        env_name="QA",
        feature_name=feat_name,
        personas=overlap_personas,
    )
    assert qa_report.all_passed

    # Clean up the temporary feature so the demo project stays tidy
    client._request("DELETE", f"/api/v1/projects/{project['id']}/features/{feat['id']}/")
