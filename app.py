"""FlagPack — Move feature flags, not uncertainty.

Streamlit interface for the Pack -> Preview -> Apply -> Verify workflow.
"""

from __future__ import annotations

import html
import json
import os
from typing import Any

import streamlit as st

from flagpack.apply import ConfirmationRequiredError, StalePreviewError, apply_transfer_plan
from flagpack.client import FlagsmithClient, FlagsmithClientError, login_for_token, redact_text
from flagpack.models import FlagPackPackage, FlagStateConfig, PersonaExpectation, export_package_json, load_package_json
from flagpack.normalize import UnsupportedConfigurationError, normalize_feature_config
from flagpack.pack import pack_feature
from flagpack.planner import PlanningError, TransferPlan, build_transfer_plan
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
from flagpack.verify import VerificationReport, verify_personas

st.set_page_config(
    page_title="FlagPack — Move feature flags, not uncertainty",
    page_icon="⚑",
    layout="wide",
    initial_sidebar_state="expanded",
)

CUSTOM_CSS = """
<style>
  .block-container { padding-top: 3.2rem; padding-bottom: 2.5rem; max-width: 1180px; }
  .fp-header { display: flex; align-items: baseline; justify-content: space-between; border-bottom: 1px solid #1E293B; padding-bottom: 0.75rem; margin-bottom: 1.1rem; }
  .fp-title { font-size: 1.75rem; font-weight: 700; color: #F8FAFC; letter-spacing: -0.02em; margin: 0; }
  .fp-tagline { font-size: 0.95rem; color: #94A3B8; margin: 0.15rem 0 0 0; }
  .fp-stepper { display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.65rem; margin-bottom: 1.4rem; }
  .fp-step { background: #111827; border: 1px solid #1E293B; border-radius: 8px; padding: 0.55rem 0.8rem; font-size: 0.88rem; color: #94A3B8; }
  .fp-step-active { border-color: #14B8A6; color: #F8FAFC; background: #0F2329; font-weight: 600; }
  .fp-step-done { border-color: #10B981; color: #D1FAE5; background: #0B1F1A; }
  .fp-badge { display: inline-block; padding: 0.14rem 0.55rem; border-radius: 999px; font-size: 0.75rem; font-weight: 600; }
  .fp-badge-pass { background: #064E3B; color: #6EE7B7; border: 1px solid #10B981; }
  .fp-badge-fail { background: #450A0A; color: #FCA5A5; border: 1px solid #EF4444; }
  .fp-badge-muted { background: #1E293B; color: #CBD5E1; border: 1px solid #334155; }
  .fp-card { background: #111827; border: 1px solid #1E293B; border-radius: 8px; padding: 1rem 1.1rem; height: 100%; }
  .fp-card h4 { margin: 0 0 0.4rem 0; color: #14B8A6; font-size: 1rem; }
  .fp-card p { margin: 0; color: #CBD5E1; font-size: 0.88rem; line-height: 1.45; }
  .fp-diff-row { display: flex; justify-content: space-between; align-items: center; background: #111827; border: 1px solid #1E293B; border-radius: 8px; padding: 0.55rem 0.9rem; margin-bottom: 0.45rem; font-size: 0.88rem; }
  .fp-before { color: #FCA5A5; background: #3B0D11; padding: 0.12rem 0.45rem; border-radius: 4px; font-family: monospace; }
  .fp-after { color: #6EE7B7; background: #052E24; padding: 0.12rem 0.45rem; border-radius: 4px; font-family: monospace; }
  .fp-same { color: #CBD5E1; background: #1E293B; padding: 0.12rem 0.45rem; border-radius: 4px; font-family: monospace; }
  .fp-verify-hero { background: #0F172A; border: 1px solid #14B8A6; border-radius: 10px; padding: 1rem 1.2rem; margin-bottom: 1rem; }
</style>
"""
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


def _init_state() -> None:
    defaults: dict[str, Any] = {
        "client": None,
        "connection_key": None,
        "flagsmith_version": None,
        "base_url": os.environ.get("FLAGSMITH_BASE_URL", "http://127.0.0.1:8000"),
        "package": None,
        "personas": [],
        "personas_feature": None,
        "preview_key": None,
        "transfer_plan": None,
        "confirm_apply": False,
        "apply_in_progress": False,
        "apply_result": None,
        "qa_before_report": None,
        "qa_after_report": None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _allowed_dest_envs() -> set[str]:
    raw = os.environ.get("FLAGSMITH_ALLOWED_DEST_ENVS", "QA")
    return {x.strip() for x in raw.split(",") if x.strip()}


def _render_stepper() -> None:
    progress = compute_step_progress(st.session_state)
    labels = [("Pack", "1. Pack"), ("Preview", "2. Preview"), ("Apply", "3. Apply"), ("Verify", "4. Verify")]
    parts = ['<div class="fp-stepper">']
    for key, label in labels:
        status = progress[key]
        cls = "fp-step"
        prefix = "○ "
        if status == "active":
            cls += " fp-step-active"
            prefix = "● "
        elif status == "done":
            cls += " fp-step-done"
            prefix = "✓ "
        parts.append(f'<div class="{cls}">{prefix}{label}</div>')
    parts.append("</div>")
    st.markdown("".join(parts), unsafe_allow_html=True)


def _render_disconnected_landing() -> None:
    st.markdown(
        """
        <div class="fp-card" style="margin-bottom:1rem; border-color:#14B8A6;">
          <h4>Why FlagPack?</h4>
          <p>
            Copying a feature flag from <strong>Development</strong> to <strong>QA</strong> often means manually
            recreating targeting rules—and a green toggle alone does not tell you whether your intended users
            actually receive the right flag value. FlagPack connects to your self-hosted Flagsmith instance to
            package, preview, apply, and verify flag behavior in one repeatable workflow.
          </p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown(
            '<div class="fp-card"><h4>1. Pack</h4>'
            "<p>Export one feature's default state, ordered segment overrides, and synthetic test personas into a "
            "clean, secret-free <code>.flagpack.json</code> file.</p></div>",
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            '<div class="fp-card"><h4>2. Preview &amp; 3. Apply</h4>'
            "<p>Inspect a read-only diff against your disposable <strong>QA</strong> environment, confirm the exact "
            "changes, and apply with stale-state protection.</p></div>",
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            '<div class="fp-card"><h4>4. Verify</h4>'
            "<p>Ask Flagsmith's real evaluation API what each synthetic persona receives before and after transfer—"
            "distinguishing <code>PASS</code>, <code>FAIL</code>, and errors.</p></div>",
            unsafe_allow_html=True,
        )
    st.info("Use **Connect to Flagsmith** in the left sidebar to begin.")


def _render_sidebar_connection() -> None:
    with st.sidebar:
        st.subheader("Connect to Flagsmith")
        base_url = st.text_input(
            "Local Flagsmith URL",
            value=st.session_state["base_url"],
            help="Restricted to local allowlisted hosts (localhost, 127.0.0.1).",
        )
        auth_mode = st.radio(
            "Credential method",
            ["Management API Token", "Local Email & Password"],
            horizontal=False,
        )

        token_input = ""
        email_input = ""
        password_input = ""
        if auth_mode == "Management API Token":
            token_input = st.text_input(
                "Management API Token",
                value=os.environ.get("FLAGSMITH_API_TOKEN", ""),
                type="password",
                help="Kept only in memory for this session. Never written to packages or logs.",
            )
        else:
            email_input = st.text_input("Local Flagsmith Email", value="")
            password_input = st.text_input("Local Flagsmith Password", value="", type="password")

        if st.button("Connect to Flagsmith", type="primary", use_container_width=True):
            try:
                if auth_mode == "Local Email & Password":
                    resolved_token = login_for_token(base_url, email_input, password_input)
                    conn_key = compute_connection_key(base_url, auth_mode, email_input, password_input)
                else:
                    resolved_token = token_input.strip()
                    conn_key = compute_connection_key(base_url, auth_mode, "token", resolved_token)
                client = FlagsmithClient(base_url=base_url, api_token=resolved_token)
                health = client.health_check()
                client.list_projects()
                invalidate_on_connection_change(st.session_state, conn_key)
                st.session_state["client"] = client
                st.session_state["base_url"] = base_url.rstrip("/")
                st.session_state["flagsmith_version"] = health.get("flagsmith_version") or "unknown"
                st.success(f"Connected (Flagsmith {st.session_state['flagsmith_version']})")
            except Exception as exc:
                st.session_state["client"] = None
                st.session_state["flagsmith_version"] = None
                invalidate_on_connection_change(st.session_state, "disconnected")
                st.error(redact_text(str(exc), [token_input, password_input]))

        if st.session_state["client"] is not None:
            st.markdown(
                f'<span class="fp-badge fp-badge-pass">CONNECTED</span> '
                f'<span style="color:#94A3B8;font-size:0.85rem;">v{st.session_state["flagsmith_version"]}</span>',
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<span class="fp-badge fp-badge-muted">DISCONNECTED</span>',
                unsafe_allow_html=True,
            )

        st.divider()
        with st.expander("Demo Rehearsal Reset (QA Fixture Only)"):
            st.caption(
                "Restores only the disposable `flagpack-demo` / `QA` / `premium_checkout` fixture "
                "to `OFF / legacy` for rehearsals. Clears any previous preview, apply, and verify results."
            )
            confirm_reset = st.checkbox(
                "Confirm resetting disposable QA demo fixture",
                key="confirm_demo_reset",
            )
            if st.button(
                "Reset QA Demo Fixture",
                disabled=(st.session_state["client"] is None or not confirm_reset),
                use_container_width=True,
            ):
                client: FlagsmithClient = st.session_state["client"]
                try:
                    proj = client.get_project_by_name("flagpack-demo")
                    qa_env = client.get_environment_by_name(proj["id"], "QA")
                    feat = client.get_feature_by_name(proj["id"], "premium_checkout")
                    fs_list, fseg_list = client.read_feature_states_and_segments(qa_env["id"], feat["id"])
                    norm = normalize_feature_config("premium_checkout", "QA", feat, fs_list, fseg_list)
                    client.update_default_feature_state(
                        qa_env["api_key"], norm.default_feature_state_id, feat["id"], False, "legacy"
                    )
                    for ovr in norm.overrides:
                        client.update_segment_override(
                            ovr.feature_state_id, qa_env["id"], feat["id"], False, "legacy"
                        )
                    reset_destination_workflow_state(st.session_state)
                    st.session_state["reset_notice"] = "QA demo fixture restored to OFF / legacy. Preview and verification cleared."
                    st.rerun()
                except Exception as exc:
                    st.error(redact_text(str(exc)))

        if st.session_state.get("reset_notice"):
            st.success(st.session_state.pop("reset_notice"))


def _render_verification_table(report: VerificationReport, title: str) -> None:
    st.markdown(f"**{title}** — `{report.passed_count} / {len(report.results)} passing`")
    rows = []
    for r in report.results:
        rows.append(
            {
                "Persona": r.persona_id,
                "Status": r.status,
                "Expected Enabled": "ON" if r.expected.enabled else "OFF",
                "Observed Enabled": ("ON" if r.actual.enabled else "OFF") if r.actual else "—",
                "Expected Value": format_typed_value(r.expected.value),
                "Observed Value": format_typed_value(r.actual.value) if r.actual else "—",
                "Details": r.error or "",
            }
        )
    st.dataframe(rows, use_container_width=True, hide_index=True)


def main() -> None:
    _init_state()

    st.markdown(
        """
        <div class="fp-header">
          <div>
            <div class="fp-title">FlagPack</div>
            <div class="fp-tagline">Move feature flags, not uncertainty.</div>
          </div>
          <div style="color:#94A3B8;font-size:0.85rem;">Self-hosted Flagsmith • Disposable QA Workflow</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    _render_sidebar_connection()
    _render_stepper()

    client: FlagsmithClient | None = st.session_state["client"]
    if client is None:
        _render_disconnected_landing()
        return

    try:
        projects = client.list_projects()
    except FlagsmithClientError as exc:
        st.error(f"Could not load Flagsmith projects: {exc}")
        return

    if not projects:
        st.warning("No projects found in Flagsmith.")
        return

    project_names = [p["name"] for p in projects]

    # ------------------------------------------------------------------
    # STEP 1: PACK
    # ------------------------------------------------------------------
    st.subheader("1. Pack — Source Configuration & Persona Expectations")
    pack_mode = st.radio(
        "Package source",
        ["Read from Flagsmith Source Environment", "Upload Validated .flagpack.json"],
        horizontal=True,
    )

    selected_project = None
    envs: list[dict[str, Any]] = []

    if pack_mode == "Read from Flagsmith Source Environment":
        c1, c2, c3 = st.columns(3)
        with c1:
            proj_name = st.selectbox("Project", project_names, index=0)
            selected_project = next(p for p in projects if p["name"] == proj_name)
        try:
            envs = client.list_environments(selected_project["id"])
            features = client.list_features(selected_project["id"])
        except FlagsmithClientError as exc:
            st.error(f"Failed to load environments/features: {exc}")
            return

        env_names = [e["name"] for e in envs]
        feat_names = [f["name"] for f in features]
        with c2:
            src_env_name = st.selectbox("Source Environment", env_names, index=0)
        with c3:
            feat_name = st.selectbox("Feature", feat_names, index=0)

        if st.session_state["personas_feature"] != feat_name:
            st.session_state["personas"] = default_demo_personas(feat_name)
            st.session_state["personas_feature"] = feat_name

        with st.expander("Synthetic Personas & Expected Results", expanded=True):
            st.caption("Synthetic test users only (evaluated with transient traits; never saved in Flagsmith).")
            persona_rows = [
                {
                    "id": p.id,
                    "traits_json": json.dumps(p.traits),
                    "expected_enabled": p.expected.enabled,
                    "expected_value": "" if p.expected.value is None else str(p.expected.value),
                    "expected_value_is_null": p.expected.value is None,
                }
                for p in st.session_state["personas"]
            ]
            edited = st.data_editor(
                persona_rows,
                num_rows="dynamic",
                use_container_width=True,
                key=f"persona_editor_{feat_name}",
                column_config={
                    "id": st.column_config.TextColumn("Persona ID", required=True),
                    "traits_json": st.column_config.TextColumn("Traits (JSON)"),
                    "expected_enabled": st.column_config.CheckboxColumn("Expected Enabled"),
                    "expected_value": st.column_config.TextColumn("Expected Value"),
                    "expected_value_is_null": st.column_config.CheckboxColumn("Null Value?"),
                },
            )
            parsed_personas: list[PersonaExpectation] = []
            persona_parse_error: str | None = None
            for row in edited:
                if not row.get("id"):
                    continue
                try:
                    traits_obj = json.loads(row.get("traits_json") or "{}")
                    val = None if row.get("expected_value_is_null") else row.get("expected_value")
                    parsed_personas.append(
                        PersonaExpectation(
                            id=str(row["id"]),
                            traits=traits_obj,
                            expected=FlagStateConfig(
                                enabled=bool(row.get("expected_enabled")),
                                value=val,
                            ),
                        )
                    )
                except Exception as exc:
                    persona_parse_error = f"Invalid persona row '{row.get('id')}': {exc}"
                    break

        if persona_parse_error:
            st.error(persona_parse_error)
        elif st.button("Pack Source Feature", type="primary"):
            try:
                pkg = pack_feature(
                    client,
                    project_name=proj_name,
                    source_env_name=src_env_name,
                    feature_name=feat_name,
                    personas=parsed_personas,
                )
                st.session_state["package"] = pkg
                st.success(f"Packed '{pkg.feature}' from '{pkg.source.environment}'.")
            except (FlagsmithClientError, UnsupportedConfigurationError, ValueError) as exc:
                st.error(f"Could not pack feature: {exc}")
    else:
        uploaded = st.file_uploader("Upload .flagpack.json", type=["json"])
        if uploaded is not None:
            try:
                pkg = load_package_json(uploaded.getvalue().decode("utf-8"))
                st.session_state["package"] = pkg
                selected_project = next((p for p in projects if p["name"] == pkg.source.project), None)
                if selected_project:
                    envs = client.list_environments(selected_project["id"])
                st.success(f"Validated uploaded package for '{pkg.feature}'.")
            except Exception as exc:
                st.error(f"Package validation failed: {exc}")

    pkg: FlagPackPackage | None = st.session_state["package"]
    if pkg is None:
        return

    col_a, col_b = st.columns([1, 2])
    with col_a:
        st.markdown("**Default Configuration**")
        st.write(
            {
                "Enabled": "ON" if pkg.default.enabled else "OFF",
                "Remote Value": format_typed_value(pkg.default.value),
            }
        )
        pkg_json = export_package_json(pkg)
        st.download_button(
            label="Download .flagpack.json",
            data=pkg_json,
            file_name=f"{pkg.feature}.flagpack.json",
            mime="application/json",
            use_container_width=True,
        )
    with col_b:
        st.markdown("**Segment Overrides (Priority Order)**")
        if pkg.overrides:
            st.dataframe(
                [
                    {
                        "Priority": o.priority,
                        "Segment": o.segment,
                        "Enabled": "ON" if o.enabled else "OFF",
                        "Remote Value": format_typed_value(o.value),
                    }
                    for o in pkg.overrides
                ],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.caption("No segment overrides in package.")

    # ------------------------------------------------------------------
    # STEP 2: PREVIEW
    # ------------------------------------------------------------------
    st.divider()
    st.subheader("2. Preview — Read-Only Destination Diff")
    st.caption("Safe read-only check: previewing never modifies Flagsmith.")

    if selected_project is None:
        selected_project = client.get_project_by_name(pkg.source.project)
        envs = client.list_environments(selected_project["id"])

    allowed_dests = _allowed_dest_envs()
    eligible_envs = [e["name"] for e in envs if e["name"] != pkg.source.environment and e["name"] in allowed_dests]
    if not eligible_envs:
        st.warning(
            f"No eligible disposable destination environments found in '{pkg.source.project}' "
            f"(allowlist: {sorted(allowed_dests)})."
        )
        return

    dest_env_name = st.selectbox("Destination Environment (Allowlisted)", eligible_envs, index=0)
    dest_env = next(e for e in envs if e["name"] == dest_env_name)

    new_key = compute_preview_key(pkg, pkg.source.project, dest_env_name)
    if invalidate_preview_if_inputs_changed(st.session_state, new_key):
        st.info("Selection changed — previous preview and confirmation were cleared.")

    p_col1, p_col2 = st.columns(2)
    with p_col1:
        if st.button("Preview Destination Diff (Read-Only)", use_container_width=True):
            try:
                feat_meta = client.get_feature_by_name(selected_project["id"], pkg.feature)
                segments = client.get_project_segments(selected_project["id"])
                fs_list, fseg_list = client.read_feature_states_and_segments(dest_env["id"], feat_meta["id"])
                dest_norm = normalize_feature_config(pkg.feature, dest_env_name, feat_meta, fs_list, fseg_list)
                plan = build_transfer_plan(
                    pkg,
                    dest_project=pkg.source.project,
                    dest_environment=dest_env_name,
                    dest_config=dest_norm,
                    project_segments=segments,
                    allowed_dest_envs=allowed_dests,
                )
                st.session_state["transfer_plan"] = plan
                st.session_state["dest_feature_meta"] = feat_meta
            except (FlagsmithClientError, UnsupportedConfigurationError, PlanningError) as exc:
                st.session_state["transfer_plan"] = None
                st.error(f"Preview blocked: {exc}")

    with p_col2:
        if st.button("Verify Destination Before Transfer", use_container_width=True, disabled=not pkg.personas):
            report_before = verify_personas(
                client,
                env_key=dest_env["api_key"],
                env_name=dest_env_name,
                feature_name=pkg.feature,
                personas=pkg.personas,
            )
            st.session_state["qa_before_report"] = report_before

    if st.session_state["qa_before_report"] is not None:
        _render_verification_table(st.session_state["qa_before_report"], f"Pre-Transfer Verification ({dest_env_name})")

    plan: TransferPlan | None = st.session_state["transfer_plan"]
    if plan is None:
        return

    changed_count = sum(1 for r in plan.diff_rows if r.action == "update")
    created_count = sum(1 for r in plan.diff_rows if r.action == "create")
    unchanged_count = sum(1 for r in plan.diff_rows if r.action == "unchanged")
    st.markdown(
        f"**Planned Diff for `{plan.feature}` → `{plan.dest_environment}`** "
        f"(Fingerprint `{plan.dest_fingerprint[:12]}`) — "
        f"`{changed_count} updated`, `{created_count} new`, `{unchanged_count} unchanged`"
    )

    for r in plan.diff_rows:
        before_str = (
            f"{'ON' if r.before_enabled else 'OFF'} / {format_typed_value(r.before_value)}"
            if r.before_enabled is not None
            else "missing"
        )
        after_str = f"{'ON' if r.after_enabled else 'OFF'} / {format_typed_value(r.after_value)}"
        prio_str = f" (priority {r.after_priority})" if r.after_priority is not None else ""
        if r.action == "unchanged":
            badge = '<span class="fp-badge fp-badge-muted">UNCHANGED</span>'
            change_html = f'<span class="fp-same">{html.escape(after_str)}</span>'
        else:
            badge = (
                '<span class="fp-badge fp-badge-pass">CREATE</span>'
                if r.action == "create"
                else '<span class="fp-badge fp-badge-fail">UPDATE</span>'
            )
            change_html = (
                f'<span class="fp-before">{html.escape(before_str)}</span> → '
                f'<span class="fp-after">{html.escape(after_str)}</span>'
            )
        st.markdown(
            f'<div class="fp-diff-row"><span><strong>{html.escape(r.scope)}</strong>'
            f'{html.escape(prio_str)} {badge}</span><span>{change_html}</span></div>',
            unsafe_allow_html=True,
        )

    # ------------------------------------------------------------------
    # STEP 3: APPLY
    # ------------------------------------------------------------------
    st.divider()
    st.subheader("3. Apply — Confirmed Transfer to Disposable Destination")
    if not plan.has_changes:
        st.success("Destination already matches the package (no-op). No writes are needed.")
    else:
        st.warning(
            f"You are about to update **{plan.dest_environment}** in project **{plan.source_project}**. "
            "FlagPack checks that the destination has not changed since Preview before writing. "
            "If a write fails midway, FlagPack stops and shows the exact state rather than rolling back automatically."
        )
        confirmed = st.checkbox(
            f"I confirm applying {len(plan.operations)} planned change(s) to disposable destination '{plan.dest_environment}'.",
            key="confirm_apply",
        )
        already_applied = st.session_state["apply_result"] is not None
        if st.button(
            "Apply Changes to Destination",
            type="primary",
            disabled=(not confirmed or st.session_state["apply_in_progress"] or already_applied),
        ):
            st.session_state["apply_in_progress"] = True
            try:
                feat_meta = st.session_state["dest_feature_meta"]
                res = apply_transfer_plan(
                    client,
                    plan,
                    feature_meta=feat_meta,
                    dest_env_id=dest_env["id"],
                    dest_env_key=dest_env["api_key"],
                    feature_id=feat_meta["id"],
                    confirmed=True,
                )
                st.session_state["apply_result"] = res
            except (ConfirmationRequiredError, StalePreviewError, FlagsmithClientError) as exc:
                st.error(f"Apply aborted: {exc}")
            finally:
                st.session_state["apply_in_progress"] = False

    apply_res = st.session_state["apply_result"]
    if apply_res is not None:
        if apply_res.status == "success":
            st.success(f"Applied {len(apply_res.completed_ops)} change(s) and re-read '{plan.dest_environment}'.")
        elif apply_res.status == "no_op":
            st.info("No changes applied (destination already matched).")
        else:
            st.error(
                f"Partial failure: {len(apply_res.completed_ops)} change(s) succeeded, "
                f"{len(apply_res.remaining_ops)} remaining. Error: {apply_res.error}"
            )
            st.markdown("**Manual Recovery Details (Before Snapshot vs. Actual Re-Read State):**")
            rc1, rc2 = st.columns(2)
            with rc1:
                st.json(apply_res.before_snapshot)
            with rc2:
                st.json(apply_res.actual_after_snapshot or {"error": "Could not re-read destination state."})

    # ------------------------------------------------------------------
    # STEP 4: VERIFY
    # ------------------------------------------------------------------
    st.divider()
    st.subheader("4. Verify — Live Flagsmith Persona Evaluation")
    st.caption(
        "Checks only the synthetic personas listed above at this moment in time. "
        "Passing checks do not guarantee behavior for every possible user or application code path."
    )

    if st.button("Verify Destination Personas Now", type="primary", disabled=not pkg.personas):
        report_after = verify_personas(
            client,
            env_key=dest_env["api_key"],
            env_name=dest_env_name,
            feature_name=pkg.feature,
            personas=pkg.personas,
        )
        st.session_state["qa_after_report"] = report_after

    after_report: VerificationReport | None = st.session_state["qa_after_report"]
    before_report: VerificationReport | None = st.session_state["qa_before_report"]

    if after_report is not None:
        with st.container(border=True):
            if before_report is not None:
                resolved = max(0, after_report.passed_count - before_report.passed_count)
                c_b, c_a, c_r, c_e = st.columns(4)
                c_b.metric("Before Transfer", f"{before_report.passed_count} / {len(before_report.results)}")
                c_a.metric("After Transfer", f"{after_report.passed_count} / {len(after_report.results)}")
                c_r.metric("Resolved", resolved)
                c_e.metric("Errors / Missing", after_report.error_count + after_report.missing_count)
            else:
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Passing", f"{after_report.passed_count} / {len(after_report.results)}")
                m2.metric("Failed", after_report.failed_count)
                m3.metric("Missing Flag", after_report.missing_count)
                m4.metric("Errors", after_report.error_count)

        _render_verification_table(after_report, f"Post-Transfer Verification ({dest_env_name})")


if __name__ == "__main__":
    main()
