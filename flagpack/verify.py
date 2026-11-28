"""Live persona verification through Flagsmith Evaluation API."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from flagpack.client import FlagsmithClient
from flagpack.models import FlagStateConfig, PersonaExpectation, ScalarValue


def _strict_value_equal(actual: ScalarValue, expected: ScalarValue) -> bool:
    return type(actual) is type(expected) and actual == expected


@dataclass(frozen=True)
class PersonaResult:
    persona_id: str
    status: Literal["PASS", "FAIL", "MISSING_FLAG", "ERROR"]
    expected: FlagStateConfig
    actual: FlagStateConfig | None
    error: str | None = None


@dataclass(frozen=True)
class VerificationReport:
    environment: str
    feature: str
    results: tuple[PersonaResult, ...]

    @property
    def passed_count(self) -> int:
        return sum(1 for r in self.results if r.status == "PASS")

    @property
    def failed_count(self) -> int:
        return sum(1 for r in self.results if r.status == "FAIL")

    @property
    def missing_count(self) -> int:
        return sum(1 for r in self.results if r.status == "MISSING_FLAG")

    @property
    def error_count(self) -> int:
        return sum(1 for r in self.results if r.status == "ERROR")

    @property
    def all_passed(self) -> bool:
        return len(self.results) > 0 and self.passed_count == len(self.results)

    def to_dict(self) -> dict[str, Any]:
        return {
            "environment": self.environment,
            "feature": self.feature,
            "summary": {
                "total": len(self.results),
                "passed": self.passed_count,
                "failed": self.failed_count,
                "missing": self.missing_count,
                "errors": self.error_count,
            },
            "results": [
                {
                    "persona_id": r.persona_id,
                    "status": r.status,
                    "expected": {"enabled": r.expected.enabled, "value": r.expected.value},
                    "actual": (
                        {"enabled": r.actual.enabled, "value": r.actual.value}
                        if r.actual is not None
                        else None
                    ),
                    "error": r.error,
                }
                for r in self.results
            ],
        }


def verify_personas(
    client: FlagsmithClient,
    *,
    env_key: str,
    env_name: str,
    feature_name: str,
    personas: list[PersonaExpectation],
) -> VerificationReport:
    """Evaluate each persona via Flagsmith using transient=True and compare typed outputs."""
    outcomes: list[PersonaResult] = []
    for persona in personas:
        try:
            payload = client.evaluate_persona(
                env_key=env_key,
                identifier=persona.id,
                traits=persona.traits,
                transient=True,
            )
        except Exception as exc:
            outcomes.append(
                PersonaResult(
                    persona_id=persona.id,
                    status="ERROR",
                    expected=persona.expected,
                    actual=None,
                    error=str(exc),
                )
            )
            continue

        flags = payload.get("flags", []) if isinstance(payload, dict) else []
        match = next(
            (fl for fl in flags if (fl.get("feature") or {}).get("name") == feature_name),
            None,
        )
        if match is None:
            outcomes.append(
                PersonaResult(
                    persona_id=persona.id,
                    status="MISSING_FLAG",
                    expected=persona.expected,
                    actual=None,
                    error=f"Feature '{feature_name}' was not returned in evaluation response.",
                )
            )
            continue

        actual_cfg = FlagStateConfig(
            enabled=bool(match["enabled"]),
            value=match.get("feature_state_value"),
        )
        is_match = (
            actual_cfg.enabled is persona.expected.enabled
            and _strict_value_equal(actual_cfg.value, persona.expected.value)
        )
        outcomes.append(
            PersonaResult(
                persona_id=persona.id,
                status="PASS" if is_match else "FAIL",
                expected=persona.expected,
                actual=actual_cfg,
                error=None,
            )
        )

    return VerificationReport(
        environment=env_name,
        feature=feature_name,
        results=tuple(outcomes),
    )
