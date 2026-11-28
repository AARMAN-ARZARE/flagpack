#!/usr/bin/env python3
"""Seed the disposable FlagPack demo fixture on a local self-hosted Flagsmith instance."""

from __future__ import annotations

import getpass
import os
import secrets
import sys

import requests


def _req(method: str, base_url: str, path: str, body=None, token: str | None = None):
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Token {token}"
    resp = requests.request(method, f"{base_url}{path}", json=body, headers=headers, timeout=15)
    return resp.status_code, (resp.json() if resp.text else None)


def main() -> int:
    base_url = os.environ.get("FLAGSMITH_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    token = os.environ.get("FLAGSMITH_API_TOKEN", "").strip()

    if not token:
        email = os.environ.get("FLAGSMITH_DEMO_EMAIL") or input("Local Flagsmith email [demo@flagpack.local]: ").strip() or "demo@flagpack.local"
        password = os.environ.get("FLAGSMITH_DEMO_PASSWORD") or getpass.getpass("Local Flagsmith password (leave blank to generate on new install): ")
        generated = False
        if not password:
            password = secrets.token_urlsafe(16)
            generated = True

        code, data = _req("POST", base_url, "/api/v1/auth/login/", {"email": email, "password": password})
        if code != 200 or not isinstance(data, dict) or "key" not in data:
            reg_code, reg_data = _req(
                "POST",
                base_url,
                "/api/v1/auth/users/",
                {
                    "email": email,
                    "first_name": "FlagPack",
                    "last_name": "Demo",
                    "password": password,
                    "re_password": password,
                },
            )
            if reg_code not in (200, 201):
                print(f"Auth failed (login {code}, register {reg_code}).", file=sys.stderr)
                return 1
            if isinstance(reg_data, dict) and "key" in reg_data:
                token = reg_data["key"]
            else:
                _, data2 = _req("POST", base_url, "/api/v1/auth/login/", {"email": email, "password": password})
                token = data2["key"]
            if generated:
                print(f"Created local demo user '{email}' with generated password (save it locally if needed): {password}")
        else:
            token = data["key"]

    # Organization
    _, orgs = _req("GET", base_url, "/api/v1/organisations/", token=token)
    org_list = orgs.get("results", orgs) if isinstance(orgs, dict) else orgs
    org = next((o for o in org_list if o["name"] == "FlagPack Demo Org"), None)
    if not org:
        _, org = _req("POST", base_url, "/api/v1/organisations/", {"name": "FlagPack Demo Org"}, token=token)

    # Project
    _, projs = _req("GET", base_url, f"/api/v1/projects/?organisation={org['id']}", token=token)
    proj_list = projs.get("results", projs) if isinstance(projs, dict) else projs
    proj = next((p for p in proj_list if p["name"] == "flagpack-demo"), None)
    if not proj:
        _, proj = _req("POST", base_url, "/api/v1/projects/", {"name": "flagpack-demo", "organisation": org["id"]}, token=token)

    # Environments
    _, envs = _req("GET", base_url, f"/api/v1/environments/?project={proj['id']}", token=token)
    env_list = envs.get("results", envs) if isinstance(envs, dict) else envs
    dev_env = next((e for e in env_list if e["name"] == "Development"), None)
    if not dev_env:
        _, dev_env = _req("POST", base_url, "/api/v1/environments/", {"name": "Development", "project": proj["id"]}, token=token)
    qa_env = next((e for e in env_list if e["name"] == "QA"), None)
    if not qa_env:
        _, qa_env = _req("POST", base_url, "/api/v1/environments/", {"name": "QA", "project": proj["id"]}, token=token)

    # Shared segments
    _, segs = _req("GET", base_url, f"/api/v1/projects/{proj['id']}/segments/", token=token)
    seg_list = segs.get("results", segs) if isinstance(segs, dict) else segs

    def ensure_seg(name: str, prop: str, val: str):
        existing = next((s for s in seg_list if s["name"] == name), None)
        if existing:
            return existing
        _, created = _req(
            "POST",
            base_url,
            f"/api/v1/projects/{proj['id']}/segments/",
            {
                "name": name,
                "project": proj["id"],
                "rules": [{"type": "ALL", "rules": [{"type": "ANY", "conditions": [{"operator": "EQUAL", "property": prop, "value": val}]}]}],
            },
            token=token,
        )
        return created

    seg_premium = ensure_seg("premium", "plan", "premium")
    seg_staff = ensure_seg("staff", "role", "staff")

    # Feature
    _, feats = _req("GET", base_url, f"/api/v1/projects/{proj['id']}/features/", token=token)
    feat_list = feats.get("results", feats) if isinstance(feats, dict) else feats
    feat = next((f for f in feat_list if f["name"] == "premium_checkout"), None)
    if not feat:
        _, feat = _req(
            "POST",
            base_url,
            f"/api/v1/projects/{proj['id']}/features/",
            {"name": "premium_checkout", "type": "STANDARD", "default_enabled": False, "initial_value": "legacy"},
            token=token,
        )

    def seed_env(env, overrides_enabled: bool, overrides_val: str):
        _, fs = _req("GET", base_url, f"/api/v1/features/featurestates/?environment={env['id']}&feature={feat['id']}", token=token)
        _, fseg = _req("GET", base_url, f"/api/v1/features/feature-segments/?environment={env['id']}&feature={feat['id']}", token=token)
        fs_list = fs.get("results", fs)
        fseg_map = {s["id"]: s for s in fseg.get("results", fseg)}
        default_st = next(s for s in fs_list if not s.get("feature_segment"))
        _req("PUT", base_url, f"/api/v1/environments/{env['api_key']}/featurestates/{default_st['id']}/", {"feature": feat["id"], "enabled": False, "feature_state_value": "legacy"}, token=token)
        for seg, prio in [(seg_premium, 0), (seg_staff, 1)]:
            existing = next((s for s in fs_list if s.get("feature_segment") and fseg_map[s["feature_segment"]]["segment"] == seg["id"]), None)
            if existing:
                _req("PATCH", base_url, f"/api/v1/features/featurestates/{existing['id']}/", {"environment": env["id"], "feature": feat["id"], "enabled": overrides_enabled, "feature_state_value": {"type": "unicode", "string_value": overrides_val}}, token=token)
            else:
                _req("POST", base_url, f"/api/v1/environments/{env['api_key']}/features/{feat['id']}/create-segment-override/", {"feature": feat["id"], "enabled": overrides_enabled, "feature_state_value": {"type": "unicode", "string_value": overrides_val}, "feature_segment": {"segment": seg["id"], "priority": prio}}, token=token)

    seed_env(dev_env, True, "modern")
    seed_env(qa_env, False, "legacy")
    print("Seeded FlagPack demo fixture: FlagPack Demo Org / flagpack-demo / Development & QA / premium_checkout.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
