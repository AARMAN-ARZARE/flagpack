"""Flagsmith HTTP client using Gate 0 verified routes with URL allowlist and secret redaction."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

import requests

from flagpack.models import ScalarValue
from flagpack.normalize import to_flagsmith_value_payload

_SECRET_SUBSTRINGS = re.compile(r"(Token\s+\S+|Bearer\s+\S+|env\.[A-Za-z0-9._-]+|ser\.[A-Za-z0-9._-]+)", re.IGNORECASE)


def redact_text(text: str, extra_secrets: list[str] | None = None) -> str:
    redacted = _SECRET_SUBSTRINGS.sub("[REDACTED]", text)
    if extra_secrets:
        for s in extra_secrets:
            if s:
                redacted = redacted.replace(s, "[REDACTED]")
    return redacted


class FlagsmithClientError(RuntimeError):
    """Redacted client/API error."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def login_for_token(
    base_url: str,
    email: str,
    password: str,
    *,
    allowed_hosts: set[str] | None = None,
    timeout: float = 15.0,
) -> str:
    """Exchange local Flagsmith email/password for a management token without exposing secrets."""
    parsed = urlparse(base_url.rstrip("/"))
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"Invalid Flagsmith base_url: {base_url!r}")
    hosts = allowed_hosts or {"localhost", "127.0.0.1"}
    if parsed.hostname not in hosts:
        raise ValueError(f"Host '{parsed.hostname}' is not in local/test allowlist {sorted(hosts)}.")
    if not email or not password:
        raise ValueError("Email and password are required.")

    url = f"{base_url.rstrip('/')}/api/v1/auth/login/"
    try:
        resp = requests.post(
            url,
            json={"email": email, "password": password},
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise FlagsmithClientError(
            f"Could not reach Flagsmith at {base_url}: {redact_text(str(exc), [password])}"
        ) from exc

    if resp.status_code >= 400:
        raise FlagsmithClientError(
            f"Login failed (HTTP {resp.status_code}). Check your Flagsmith email and password.",
            status_code=resp.status_code,
        )
    data = resp.json()
    token = data.get("key")
    if not token:
        raise FlagsmithClientError("Login succeeded but no management token was returned.")
    return token


class FlagsmithClient:
    def __init__(
        self,
        base_url: str,
        api_token: str,
        allowed_hosts: set[str] | None = None,
        timeout: float = 15.0,
        session: requests.Session | None = None,
    ):
        parsed = urlparse(base_url.rstrip("/"))
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError(f"Invalid Flagsmith base_url: {base_url!r}")
        hosts = allowed_hosts or {"localhost", "127.0.0.1"}
        if parsed.hostname not in hosts:
            raise ValueError(
                f"Host '{parsed.hostname}' is not in local/test allowlist {sorted(hosts)}."
            )
        if not api_token:
            raise ValueError("Management api_token is required.")

        self.base_url = base_url.rstrip("/")
        self._api_token = api_token
        self.timeout = timeout
        self._session = session or requests.Session()

    def _secrets(self, env_key: str | None = None) -> list[str]:
        items = [self._api_token]
        if env_key:
            items.append(env_key)
        return items

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | list[Any] | None = None,
        env_key: str | None = None,
        use_auth: bool = True,
    ) -> tuple[int, Any, dict[str, str]]:
        url = f"{self.base_url}{path}"
        headers: dict[str, str] = {"Accept": "application/json", "Content-Type": "application/json"}
        if use_auth:
            headers["Authorization"] = f"Token {self._api_token}"
        if env_key:
            headers["X-Environment-Key"] = env_key

        try:
            resp = self._session.request(
                method=method,
                url=url,
                json=json_body,
                headers=headers,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise FlagsmithClientError(
                f"Request failed for {method} {path}: {redact_text(str(exc), self._secrets(env_key))}"
            ) from exc

        resp_headers = {k.lower(): v for k, v in resp.headers.items()}
        if resp.status_code >= 400:
            snippet = redact_text(resp.text[:300], self._secrets(env_key))
            raise FlagsmithClientError(
                f"HTTP {resp.status_code} on {method} {path}: {snippet}",
                status_code=resp.status_code,
            )
        if not resp.text:
            return resp.status_code, None, resp_headers
        try:
            return resp.status_code, resp.json(), resp_headers
        except ValueError:
            return resp.status_code, resp.text, resp_headers

    def health_check(self) -> dict[str, Any]:
        status, _, headers = self._request("GET", "/health", use_auth=False)
        return {"status_code": status, "flagsmith_version": headers.get("flagsmith-version")}

    def list_projects(self) -> list[dict[str, Any]]:
        _, data, _ = self._request("GET", "/api/v1/projects/")
        return data.get("results", data) if isinstance(data, dict) else data

    def get_project_by_name(self, project_name: str) -> dict[str, Any]:
        items = self.list_projects()
        matches = [p for p in items if p.get("name") == project_name]
        if len(matches) != 1:
            raise FlagsmithClientError(f"Expected 1 project named '{project_name}', found {len(matches)}.")
        return matches[0]

    def list_environments(self, project_id: int) -> list[dict[str, Any]]:
        _, data, _ = self._request("GET", f"/api/v1/environments/?project={project_id}")
        return data.get("results", data) if isinstance(data, dict) else data

    def get_environment_by_name(self, project_id: int, env_name: str) -> dict[str, Any]:
        items = self.list_environments(project_id)
        matches = [e for e in items if e.get("name") == env_name]
        if len(matches) != 1:
            raise FlagsmithClientError(f"Expected 1 environment named '{env_name}', found {len(matches)}.")
        return matches[0]

    def get_project_segments(self, project_id: int) -> dict[str, int]:
        _, data, _ = self._request("GET", f"/api/v1/projects/{project_id}/segments/")
        items = data.get("results", data) if isinstance(data, dict) else data
        mapping: dict[str, int] = {}
        ambiguous: set[str] = set()
        for seg in items:
            name = seg["name"]
            if name in mapping:
                ambiguous.add(name)
            mapping[name] = seg["id"]
        if ambiguous:
            raise FlagsmithClientError(f"Ambiguous duplicate segment names in project: {sorted(ambiguous)}")
        return mapping

    def list_features(self, project_id: int) -> list[dict[str, Any]]:
        _, data, _ = self._request("GET", f"/api/v1/projects/{project_id}/features/")
        return data.get("results", data) if isinstance(data, dict) else data

    def get_feature_by_name(self, project_id: int, feature_name: str) -> dict[str, Any]:
        items = self.list_features(project_id)
        matches = [f for f in items if f.get("name") == feature_name]
        if len(matches) != 1:
            raise FlagsmithClientError(f"Expected 1 feature named '{feature_name}', found {len(matches)}.")
        return matches[0]

    def read_feature_states_and_segments(
        self, env_id: int, feature_id: int
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        _, fs_data, _ = self._request(
            "GET", f"/api/v1/features/featurestates/?environment={env_id}&feature={feature_id}"
        )
        _, seg_data, _ = self._request(
            "GET", f"/api/v1/features/feature-segments/?environment={env_id}&feature={feature_id}"
        )
        fs_list = fs_data.get("results", fs_data) if isinstance(fs_data, dict) else fs_data
        seg_list = seg_data.get("results", seg_data) if isinstance(seg_data, dict) else seg_data
        return fs_list, seg_list

    def update_default_feature_state(
        self, env_key: str, feature_state_id: int, feature_id: int, enabled: bool, value: ScalarValue
    ) -> dict[str, Any]:
        _, data, _ = self._request(
            "PUT",
            f"/api/v1/environments/{env_key}/featurestates/{feature_state_id}/",
            json_body={"feature": feature_id, "enabled": enabled, "feature_state_value": value},
            env_key=env_key,
        )
        return data

    def update_segment_override(
        self,
        feature_state_id: int,
        environment_id: int,
        feature_id: int,
        enabled: bool,
        value: ScalarValue,
    ) -> dict[str, Any]:
        # Workaround for Flagsmith issue #9118: include "environment" so serializer.validate()
        # does not raise KeyError: 'environment'.
        _, data, _ = self._request(
            "PATCH",
            f"/api/v1/features/featurestates/{feature_state_id}/",
            json_body={
                "environment": environment_id,
                "feature": feature_id,
                "enabled": enabled,
                "feature_state_value": to_flagsmith_value_payload(value),
            },
        )
        return data

    def create_segment_override(
        self,
        env_key: str,
        feature_id: int,
        segment_id: int,
        priority: int,
        enabled: bool,
        value: ScalarValue,
    ) -> dict[str, Any]:
        _, data, _ = self._request(
            "POST",
            f"/api/v1/environments/{env_key}/features/{feature_id}/create-segment-override/",
            json_body={
                "feature": feature_id,
                "enabled": enabled,
                "feature_state_value": to_flagsmith_value_payload(value),
                "feature_segment": {"segment": segment_id, "priority": priority},
            },
            env_key=env_key,
        )
        return data

    def update_segment_priorities(self, priorities: list[dict[str, int]]) -> Any:
        _, data, _ = self._request(
            "POST",
            "/api/v1/features/feature-segments/update-priorities/",
            json_body=priorities,
        )
        return data

    def evaluate_persona(
        self, env_key: str, identifier: str, traits: dict[str, ScalarValue], transient: bool = True
    ) -> dict[str, Any]:
        trait_list = [{"trait_key": k, "trait_value": v} for k, v in traits.items()]
        _, data, _ = self._request(
            "POST",
            "/api/v1/identities/",
            json_body={"identifier": identifier, "traits": trait_list, "transient": transient},
            env_key=env_key,
            use_auth=False,
        )
        return data

    def list_environment_identities(self, env_key: str) -> list[dict[str, Any]]:
        _, data, _ = self._request("GET", f"/api/v1/environments/{env_key}/identities/", env_key=env_key)
        return data.get("results", data) if isinstance(data, dict) else data
